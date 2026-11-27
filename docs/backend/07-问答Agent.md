# 07 · 问答 Agent

> 这是整个项目**唯一用 Agent 的地方**，也是复杂度最集中的地方。核心目标只有一个：**答案可溯源**。
> 模型可以说错话，但引用角标由程序校验；编造的角标会被降级成"（来源未核实）"。

---

## 一、为什么只有问答用 Agent

| 业务线 | 形态 | 理由 |
|---|---|---|
| 入库 | 固定四步流水线 | 成本、延迟、可复现（见 [06 入库流水线](./06-入库流水线.md)） |
| 阶段总结 | 一次模型调用 + 程序校验 | 没有"多轮决策"的需求 |
| **问答** | **Agent + 工具循环** | 真的需要"先查一下，看结果不够再换关键词查，还不行就看全文" |

一个真实的问题可能是："我去年底记过的那个关于检索的方案，后来在周报里提到过吗？"

它需要：先检索"检索方案" → 看到结果里有一篇提到"周报" → 再按时间搜"去年底" → 打开某条看全文。**这条路径无法预先写死**，必须让模型自己决定下一步。

---

## 二、`create_agent` 帮我们做了什么

```python
agent = create_agent(
    model=strong_llm,
    tools=tools,
    system_prompt=SystemMessage(content=ASK_SYSTEM),
    middleware=[budget_guard, context_trimmer, cache_marker, tool_cap,
                tool_guard, citation_check, persist_run],
    context_schema=AskContext,
    checkpointer=checkpointer,
    name="ask",
)
```

`graph.py` 的注释解释了为什么用框架而不是自己写循环：

> `create_agent` 帮我们做了一件很值的事：**保证六个拦截点的调用时机**。
> 自己写循环也能做，但"某次改动之后某个钩子不再执行"这类 bug 极难发现；
> 由框架保证时序，我们只写每个钩子里的业务判断，这是净收益。

**这是"用框架"和"被框架绑架"的分界线**：我们用的不是它的抽象，而是它的**时序保证**。

### 2.1 为什么 `system_prompt` 用 `SystemMessage` 而不是字符串

```python
system_prompt=SystemMessage(content=ASK_SYSTEM)
```

因为只有 `SystemMessage` 才能携带 **content block**，也才有可能被 `cache_marker` 打上缓存标记（Anthropic 系的 `cache_control`）。

### 2.2 中间件为什么直接放实例，不加括号

```python
middleware=[budget_guard, ...]     # ✅ 对
middleware=[budget_guard(), ...]   # ❌ 错
```

用 `@before_model` 这类装饰器写出来的，**已经是 `AgentMiddleware` 实例**，不是函数。加括号会报"对象不可调用"。

这个坑在 `budget.py` 里专门写了注释，因为单测里也踩过：

> 单独抽出来是为了能直接单测——装饰器返回的是 `AgentMiddleware` 对象，不能当函数调用，如果测试去调 `budget_guard(...)` 会得到一个"对象不可调用"的错误，然后你会以为是自己写错了。

所以每个中间件都有一个 `xxx_impl()` 纯函数，测试直接测它。

---

## 三、`AskContext`：为什么不用 LangGraph 的 state

```python
@dataclass
class AskContext:
    user_id: UUID
    db: Database | None = None
    embeddings: Any = None

    max_rounds: int = 5
    turn_tokens: int = 70_000
    max_tool_calls: int = 12
    failure_threshold: int = 3

    rounds: int = 0
    tool_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cached_tokens: int = 0

    session_id: UUID | None = None
    turn_id: str = ""
    query: str = ""
    answer_text: str = ""
    model_name: str = ""
    scope_collection_ids: list[UUID] | None = None

    tool_failures: dict[str, ToolFailure] = field(default_factory=dict)
    evidence: dict[int, dict] = field(default_factory=dict)   # 引用编号 → 片段
    citations: list[dict] = field(default_factory=list)
    truncated: bool = False
    truncate_reason: str = ""
    search_cache: dict[str, list[dict]] = field(default_factory=dict)
    fingerprint_ring: list[str] = field(default_factory=list)
```

`context.py` 头部解释：

> 所有"运行中累加的量"都放这里，而不是放进 LangGraph 的 state：
> - 放 state 里要改 `state_schema`，还要处理断点持久化，重启后计数残留会误判；
> - 放这里就是一个普通对象，一次请求一个，请求结束自动回收。

关键点：**`rounds`/`tokens` 这些计数是"本次请求"的，绝不能持久化**。如果进了 checkpoint，下次接着算，预算会在第二次对话时莫名其妙耗尽。

`evidence` 是最重要的字段：它是"引用编号 → 真实片段"的映射表，整个引用可验证性的基础。

---

## 四、七个中间件

执行顺序就是列表顺序。用一个请求的生命周期串起来：

```
请求开始
  │
  │  ┌─── 每一轮 ───────────────────────────────────────────┐
  │  │                                                      │
  ├──┼─► ① budget_guard（before_model）  预算够吗？           │
  │  │      不够 → jump_to end + 收尾话术                     │
  ├──┼─► ② context_trimmer（before_model）上下文水位超了吗？    │
  │  │      超了 → jump_to end                                │
  ├──┼─► ③ cache_marker（wrap_model_call）打缓存标记            │
  ├──┼─► ④ tool_cap（wrap_model_call）工具调用到上限了吗？       │
  │  │      到了 → 摘掉工具（tool_choice="none"）              │
  │  │                                                      │
  │  │      ── 模型输出 ──                                   │
  │  │                                                      │
  ├──┼─► ⑤ tool_guard（wrap_tool_call）工具授权 + 失败计数      │
  │  │      （只在实际调工具时触发）                            │
  ├──┼─► ⑥ citation_check（after_model）引用校验 + 用量累计     │
  │  │                                                      │
  │  └──────────────────────────────────────────────────────┘
  │
  └─► ⑦ persist_run（after_agent）落消息 + runs + usage_ledger
```

### 4.1 ① `budget_guard`：三个终止条件

```python
@before_model(can_jump_to=["end"])
async def budget_guard(state, runtime):
    return await budget_guard_impl(state, runtime)

async def budget_guard_impl(state, runtime):
    ctx = runtime.context

    if ctx.rounds >= ctx.max_rounds:
        ctx.truncated, ctx.truncate_reason = True, "max_rounds"
        return {"jump_to": "end", "messages": [_closing("（这轮已经查了比较多轮，先把目前找到的线索给你……）")]}

    if ctx.tokens_in + ctx.tokens_out >= ctx.turn_tokens:
        ctx.truncated, ctx.truncate_reason = True, "turn_tokens"
        return {"jump_to": "end", "messages": [_closing("（这轮已达用量上限，先给出目前找到的内容。）")]}

    if len(ctx.fingerprint_ring) >= 2 and ctx.fingerprint_ring[-1] == ctx.fingerprint_ring[-2]:
        ctx.truncated, ctx.truncate_reason = True, "loop_detected"
        return {"jump_to": "end", "messages": [_closing("（检测到重复检索，说明这条路走不通了……）")]}
```

三个条件防的是三件不同的事：

| 条件 | 防什么 |
|---|---|
| 轮次上限 | 模型一直"再查一次" |
| token 上限 | 某一轮检索结果异常大，把整轮预算吃光 |
| 打转检测 | 同一工具同样参数反复调用（模型有时会陷进去） |

**结论是"提前结束"，不是"报错"**：把已经找到的线索交给用户，比抛一个 504 更有用。

**一个刻意的缺失**：这里**不**在 `tool_calls` 达上限时 `jump_to end`。注释解释：

> tool_cap 会在下一次模型调用前把工具摘掉，让模型基于已有信息给出真正的回答；如果这里先 jump，用户看到的会是一句"工具调用已达上限"的兜底文案，体验很差。

也就是说：工具用完了不是"中断"，而是"让它只能用现有信息作答"。

### 4.2 ② `context_trimmer`：水位熔断

```python
@before_model(can_jump_to=["end"])
async def context_trimmer(state, runtime):
    ctx = runtime.context
    payload = [{"content": m.content if isinstance(m.content, str) else str(m.content)} for m in state["messages"]]
    estimated = count_messages_tokens(payload)
    watermark = settings.compact_trigger_tokens     # 20000 * 0.75 = 15150

    if estimated <= watermark:
        return None
    ctx.truncated, ctx.truncate_reason = True, "context_watermark"
    return {"jump_to": "end", "messages": [AIMessage(content="（这轮检索到的材料太多，先把最相关的部分整理给你……）")]}
```

**这一层是兜底，不是主力。** 真正的压缩发生在**进入 Agent 之前**：

```python
history_rows = await qa_repo.recent_history(conn, session_id, settings.keep_recent_turns)  # 最近 4 轮
```

`trimmer.py` 的注释把这个决策讲得很透：

> 这里做的是一个**有意的克制**：运行中**不重写历史**，只在水位超标时收尾。
> 为什么不重写：摘要式压缩（把前几轮压成一段话）会让消息序列发生变化，而 prompt 缓存是按前缀字节匹配的——一改历史，整段前缀作废。一次压缩赔掉的重算成本，往往比省下来的 token 还多。
> 结论：**压缩在会话边界做（入参裁剪），运行中只做熔断。**

### 4.3 ③ `cache_marker`：prompt 缓存标记

受 `PROMPT_CACHE_ENABLED` 控制（默认关闭）。只在供应商要求**显式标记**时才打开（如 Anthropic 系）。OpenAI 兼容网关多按前缀自动命中，打开反而可能因为不认识 `cache_control` 被拒。

配套纪律在 `prompt.py`：

> **这个字符串必须保持字节级稳定**：不含时间、不含用户名、不含条数。
> 一旦掺入变量，每次请求的前缀都不同，prompt 缓存命中率归零，而且这件事不会报错——只会在账单上体现。

所以"你之前聊过 N 轮"这种提示被放到了**用户消息侧**：

```python
def history_hint(turns: int) -> str:
    """会话历史提示放在**用户消息侧**，不进系统指令。
    放系统指令里会破坏前缀稳定性，这是最容易犯又最难发现的错误。"""
    return f"（这是一段连续对话，你之前已经和用户聊过 {turns} 轮。回答时不要重复已经说过的内容。）"
```

### 4.4 ④ `tool_cap`：物理上禁止再调工具

```python
@wrap_model_call
async def tool_cap(request, handler):
    ctx = request.runtime.context
    if ctx.tool_calls >= ctx.max_tool_calls:
        ctx.truncated = True
        ctx.truncate_reason = ctx.truncate_reason or "tool_cap"
        try:
            request = request.override(model=request.model.bind(tool_choice="none"))
        except Exception:
            try:
                request = request.override(model=request.model.bind_tools([]))
            except Exception:
                logger.warning("tool_cap: 去工具失败，退回原模型", exc_info=True)
    return await handler(request)
```

为什么需要这一层（`tool_cap.py` 的注释）：

> 有些模型（尤其 DeepSeek 这类会并行/反复调工具的）一轮里能打出好几个 `tool_calls`，导致 langgraph 的 step 数（model 节点 + tool 节点）远比"轮数"涨得快——`recursion_limit` 会先于 `max_tool_calls` 触顶。

所以要"物理"上让模型没有能力调工具，而不是靠它自觉。

**`bind(tool_choice="none")` 而不是 `bind_tools([])`**：

> 比 `bind_tools([])` 可靠：多数实现里把工具换成空列表并不会真正撤销已绑定的工具，模型照样能继续调。

而且它**保留工具 schema**（前缀不变），只是禁止调用。这是"注册 ≠ 披露 ≠ 授权"三层分离的体现。

### 4.5 ⑤ `tool_guard`：授权 + 失败计数 + 打转指纹

```python
@wrap_tool_call
async def tool_guard(request, handler):
    ctx = request.runtime.context
    name = request.tool_call.get("name", "")

    # ① 授权层：已停用的工具直接拒绝
    if ctx.is_disabled(name):
        return ToolMessage(content=f"工具 {name} 本次会话已停用（连续失败 {f.count} 次……）",
                           tool_call_id=call_id, status="error")

    # ② 打转指纹
    ctx.fingerprint_ring.append(_fingerprint(name, tool_call.get("args", {})))
    if len(ctx.fingerprint_ring) > 8:
        ctx.fingerprint_ring = ctx.fingerprint_ring[-8:]

    try:
        result = await handler(request)
    except Exception as exc:
        count = ctx.note_tool_failure(name, f"{type(exc).__name__}: {exc}")
        return ToolMessage(content=f"工具 {name} 执行失败（第 {count} 次）：...", status="error")

    # 成功就清零 —— "连续"失败才算数，不是累计
    if isinstance(result, ToolMessage) and result.status == "error":
        ctx.note_tool_failure(name, str(result.content))
    else:
        ctx.reset_tool_failures(name)
    return result
```

**为什么"失败 3 次就停用"要在这里做，而不是把工具从清单里删掉**（`tool_guard.py` 的注释）：

> 工具清单住在稳定前缀里。把某个工具从清单里删掉，前缀就变了，整段 prompt 缓存作废；而如果保留 schema 只在尾部说"别用了"，模型很可能还是去调。
> 正确的做法是**让前缀一动不动**：工具照常披露（模型仍看得到它），但真正调用时在执行层被拒绝，并回一条明确的错误让它换策略。

**返回 `ToolMessage(status="error")` 而不是抛异常**：抛异常会让整个 Agent 崩掉，而模型的正常反应应该是"换个办法"。

**指纹要稳定**：

```python
def _fingerprint(name, args):
    try:
        body = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        body = str(args)
    return f"{name}:{body}"
```

`sort_keys=True` 是必须的：`{"a":1,"b":2}` 和 `{"b":2,"a":1}` 内容一样但序列化不同，不排序会让打转检测失效。

### 4.6 ⑥ `citation_check`：引用校验 + 用量累计

```python
@after_model
async def citation_check(state, runtime):
    ctx = runtime.context
    ctx.rounds += 1

    last = 最近一条 AIMessage
    if last is None: return None

    usage = last.usage_metadata or {}
    ctx.tokens_in  += usage.get("input_tokens", 0)
    ctx.tokens_out += usage.get("output_tokens", 0)
    ctx.cached_tokens += usage.get("input_token_details", {}).get("cache_read", 0)

    if last.tool_calls:          # 有工具调用 → 不是最终答案
        return None

    text = last.content
    if text:
        ctx.answer_text = text
        verify_and_render(text, ctx)
    return None
```

**`rounds` 在这里 +1**，而不是在 `before_model` 里。因为"一轮"的定义是"一次模型调用完成"。

**引用校验的核心**：

```python
CITATION_RE = re.compile(r"\[(\d{1,2})\]")
UNVERIFIED = "（来源未核实）"

def verify_and_render(text, ctx) -> tuple[str, list[dict]]:
    valid = []

    def repl(m):
        n = int(m.group(1))
        ev = ctx.evidence.get(n)
        if not ev: return UNVERIFIED                       # 编号不存在
        if not ev.get("chunkId") or not ev.get("itemId"): return UNVERIFIED
        if all(c["n"] != n for c in valid): valid.append({"n": n, **ev})
        return m.group(0)

    rendered = CITATION_RE.sub(repl, text or "")

    # 按出现顺序重编号成 1..n
    renumber = {c["n"]: i + 1 for i, c in enumerate(valid)}
    if renumber:
        rendered = CITATION_RE.sub(lambda m: f"[{renumber[int(m.group(1))]}]"
                                   if int(m.group(1)) in renumber else UNVERIFIED, rendered)
    for c in valid:
        c["n"] = renumber[c["n"]]

    dangling = [n for n in extract_citation_numbers(text) if n not in ctx.evidence]
    if dangling:
        logger.warning("引用校验：%s 个角标无法溯源 %s", len(dangling), dangling)

    ctx.citations = valid
    return rendered, valid
```

三个设计点：

**① 降级而不是删除**

> 降级而不是删除：删掉角标会让读者以为那句话是凭空来的，留下"来源未核实"至少诚实。

**② 重新编号的理由**

> 按**出现顺序**编成 1..n，避免正文里出现 [3] 却没有 [1][2] 这种断裂。
> 注意不能先按原编号排序再重编——那两步会互相抵消，等于没做。

这个"互相抵消"的坑很隐蔽：如果先排序再重编，`[3]` 还是映射到 3，等于没改。

**③ 每条都是"真片段"**

`ctx.evidence` 只由工具写入（`_register_evidence`），模型无法伪造。所以"角标存在"⟺"真的有一次检索返回过这个片段"。

### 4.7 ⑦ `persist_run`：落账

```python
@after_agent
async def persist_run(state, runtime):
    ctx = runtime.context
    if ctx.db is None or ctx.session_id is None: return None

    text = ctx.answer_text or (从最终消息里取)
    latency_ms = ...

    try:
        async with ctx.db.tx(ctx.user_id) as conn:
            msg_id = await qa_repo.add_message(conn, session_id=..., role="assistant",
                                              content=text, citations=ctx.citations,
                                              tokens_in=..., tokens_out=..., cached_tokens=...)
            await qa_repo.touch_session(conn, ctx.session_id)

            run = await infra_repo.start_run(conn, user_id=ctx.user_id, kind="qa",
                                            idem_key=f"qa:{ctx.user_id}:{ctx.turn_id}")
            if run is not None:
                await infra_repo.finish_run(conn, run_id=run["id"], status="succeeded",
                                           output_ref={"messageId": str(msg_id), "citations": len(ctx.citations)},
                                           tokens_in=..., latency_ms=latency_ms)
            if ctx.tokens_in or ctx.tokens_out:
                await infra_repo.record_usage(conn, user_id=ctx.user_id, path="qa",
                                             model=ctx.model_name or "unknown", ...)
    except Exception:
        logger.exception("问答落账失败 session=%s", ctx.session_id)   # ← 不抛出
    return None
```

三样东西：

| 落什么 | 表 | 缺了会怎样 |
|---|---|---|
| 消息（含引用快照） | `qa_messages` | 重新打开会话看不到历史 |
| 执行记录 | `runs` | 无法判断"这次是否重复扣费"，无法统计延迟 |
| 用量账本 | `usage_ledger` | 额度控制失效 |

**异常被吞掉是刻意的**：

> 落账失败不该让已经生成的答案变空。

答案已经通过 SSE 推给用户了，此时抛异常没有意义（用户已经看到了），只会让日志更乱。

---

## 五、五个工具

`tools/registry.py` 的设计原则：

> 1. **只有 5 个**。工具越多，模型选错的概率越高，而且每个工具的说明都要占上下文。
> 2. **凭证与会话隔离由服务端保证**。工具的闭包里带着 `user_id` 和连接池，模型无法传、也无法改。
> 3. **返回给模型的是"带编号的片段"**，编号就是引用角标的来源。

| 工具 | 参数 | 用途 |
|---|---|---|
| `search_records` | `query`, `k=8`, `kind?`, `collection_ids?` | 混合检索（核心工具） |
| `get_record` | `item_id` | 取全文 + 已有摘要 |
| `search_by_time` | `start`, `end`, `kind?` | 按时间范围列记录 |
| `list_todos` | `status="open"`, `due_before?` | 查待办 |
| `create_todo` | `text`, `due_date?`, `source_item_id?` | **唯一有副作用的工具** |

### 5.1 `search_records` 的三个细节

```python
@tool
async def search_records(query: str, k: int = 8, kind: str | None = None,
                          collection_ids: list | None = None) -> str:
    ctx.tool_calls += 1
    k = max(1, min(int(k or 8), 15))          # ① 硬限幅
    effective_scope = collection_ids or ctx.scope_collection_ids   # ② 范围优先级
    cache_key = f"search:{query}:{k}:{kind}:{effective_scope}"
    if cache_key in ctx.search_cache:          # ③ 同轮去重
        return json.dumps(ctx.search_cache[cache_key], ensure_ascii=False)

    vec = await _embed_query(ctx, query)       # ④ 拿不到向量就降级
    async with db.tx(ctx.user_id) as conn:
        rows, took_ms = await retrieval.hybrid_search(conn, query_text=query, query_vec=vec, k=k,
                                                     kind=kind, collection_ids=effective_scope)

    items = []
    for r in rows:
        n = _register_evidence(ctx, r["chunk_id"], r["item_id"], r.get("title"), r["text"])
        items.append({"n": n, "title": ..., "text": _truncate(r["text"]), "capturedAt": ...})
    payload = {"hits": items, "tookMs": took_ms, "count": len(items)}
    ctx.search_cache[cache_key] = payload
    return json.dumps(payload, ensure_ascii=False)
```

**① `k` 硬限幅到 15**：模型可能传 `k=100`，那会挤爆上下文。

**② 范围优先级**：模型显式传的 `collection_ids` > 用户在界面上选的"知识范围" > 全库。用户在 UI 上选了"只看 Agent 分类"，模型不该能越界。

**③ `search_cache`**：同一次问答里同样的检索只做一次。这比"让模型别重复查"更可靠。

**④ 向量失败降级**：`_embed_query` 捕获异常返回 `None`，`hybrid_search` 自动走纯关键词。

### 5.2 `_register_evidence`：引用编号的唯一来源

```python
def _register_evidence(ctx, chunk_id, item_id, title, quote) -> int:
    """给片段分配一个引用编号。同一个 chunk 复用同一个编号。"""
    for n, ev in ctx.evidence.items():
        if str(ev["chunkId"]) == str(chunk_id):
            return n
    n = ctx.next_citation_no()
    ctx.evidence[n] = {"chunkId": str(chunk_id), "itemId": str(item_id),
                       "title": title, "quote": _truncate(quote, 240)}
    return n
```

**只有这个函数能往 `ctx.evidence` 里写**。模型只能"引用已有编号"，不能"创建编号"。这是引用可验证的根本保证。

`quote` 截断到 240 字：引用气泡里显示的是摘要片段，不是整段正文（点开能看全文）。

### 5.3 `create_todo`：唯一的写操作

```python
@tool
async def create_todo(text: str, due_date: str | None = None, source_item_id: str | None = None) -> str:
    """帮用户新建一条待办。只有在用户明确要求"记一条待办"时才调用。"""
```

两个保护：

- 提示词里明确"只有用户明确要求时才调用"（`ASK_SYSTEM`）；
- `client_id=f"agent-{uuid.uuid4()}"` 前缀，和前端生成的区分开，便于排查。

即便如此，它仍然是"模型可以产生副作用"的唯一入口。如果将来要做"只读模式"，把这一项从工具列表里去掉即可。

---

## 六、引用的三层校验

这是整个系统可信度的实现。三层，每层都能独立拦下编造。

```
第一层：工具侧
  每次检索返回的片段 → _register_evidence 分配编号
  → ctx.evidence = {1: {chunkId, itemId, title, quote}, 2: {...}}
  模型拿到的 JSON 里带 "n": 1, "n": 2 ...
  ↑ 模型只能看到"存在哪些编号"

第二层：after_model（citation_check）
  模型输出的正文里出现 [1] [5] [9]
  → [5] 不在 evidence 里 → 降级成"（来源未核实）"
  → [9] 也不在 → 同样降级
  → [1] 在 → 保留，加入 ctx.citations
  → 按出现顺序重编号成 [1] [2] ...
  ↑ 拦住"编号不存在"

第三层：API 最终核对（_final_citation_check）
  ctx.citations 里的 chunkId 拿去数据库查一遍
  → select id from chunks where id = any(%s::uuid[])
  → 只保留真的还存在的
  ↑ 拦住"片段已被删除/不属于当前用户"
```

第二层和第三层的区别：

| 层 | 检查什么 | 能发现 |
|---|---|---|
| 第二层 | 编号是否在本次 `evidence` 里 | 模型编了个不存在的编号 |
| 第三层 | chunk 是否真的在数据库里 | 检索后被删了、或（理论上）越权拿到的 |

第三层的 SQL 走 `db.tx(user_id)`，所以 RLS 会再过滤一次——不可能出现"别人的 chunk 被引用"。

**最终返回给前端的 `citation` 事件**：

```json
{ "n": 1, "chunkId": "...", "itemId": "...", "title": "...", "quote": "...", "verified": true }
```

`verified: true` 表示"三层都过了"。前端应只对 `verified` 的角标做可点击跳转。

---

## 七、SSE 事件流

```python
async def event_stream():
    yield sse("meta", {"turnId": turn_id, "sessionId": str(session_id)})
    yield sse("status", {"stage": "retrieving"})

    emitted_answer = False
    try:
        async for mode, chunk in agent.astream(
            {"messages": messages},
            config=config,
            stream_mode=["messages", "updates"],
            context=ctx,
        ):
            if mode == "messages":
                token, meta = chunk
                if meta.get("langgraph_node") == "tools":
                    continue                       # ① 工具输出不是答案
                if not isinstance(token, (AIMessageChunk, AIMessage)):
                    continue                       # ② 兼容非流式模型
                text = token.content
                if isinstance(text, list):
                    text = "".join(b.get("text", "") for b in text if isinstance(b, dict))
                if not text: continue

                if not emitted_answer:
                    emitted_answer = True
                    yield sse("status", {"stage": "answering"})
                yield sse("token", {"t": text})

            else:  # updates
                if isinstance(chunk, dict) and "tools" in chunk:
                    yield sse("status", {"stage": "reading"})

    except GraphRecursionError:
        ...兜底...
    except Exception:
        yield sse("error", {"code": "model_unavailable", "message": "回答失败了，请稍后重试", "recoverable": True})
        return

    citations = await _final_citation_check(db, auth.id, ctx.citations)
    for c in citations:
        yield sse("citation", c)

    yield sse("done", {"citations": citations, "tokens": {"in": ctx.tokens_in, "out": ctx.tokens_out},
                       "truncated": ctx.truncated, "rounds": ctx.rounds})
```

### 7.1 `stream_mode=["messages", "updates"]` 两种模式的作用

| 模式 | 拿到什么 | 用在哪 |
|---|---|---|
| `messages` | 模型逐 token 输出（含工具节点的输出） | 推 `token` 事件 |
| `updates` | 每个节点的状态更新 | 判断"工具开始执行" → 推 `status: reading` |

**① 过滤 `langgraph_node == "tools"`**：工具返回的 JSON 也会以消息形式出现在流里，直接推给用户会看到一堆 JSON。

**② 兼容 `AIMessage`**：有些模型（含本地 mock）不支持流式，会一次产出完整的 `AIMessage`。类型检查同时接受两种，代码就通用了。

### 7.2 `GraphRecursionError` 的兜底

```python
except GraphRecursionError:
    logger.warning("问答触发递归上限，返回降级答案 turn=%s", turn_id)
    ctx.answer_text = FALLBACK_ANSWER
    yield sse("status", {"stage": "answering"})
    yield sse("token", {"t": FALLBACK_ANSWER})
    await _persist_assistant(ctx, FALLBACK_ANSWER)
```

`FALLBACK_ANSWER`：

> "我查了几轮，暂时没有找到足够的线索。你可以换个问法，或者先把相关内容记下来/传上来再问我。"

为什么要手动落库：`after_agent` 不会执行（异常路径），如果不手动写，这次对话在历史里就"消失"了——用户会看到一条问句没有回答。

### 7.3 为什么 `meta` 和 `status` 要最先发

```python
yield sse("meta", {"turnId": turn_id, "sessionId": str(session_id)})
yield sse("status", {"stage": "retrieving"})
```

这两个事件在**任何模型调用之前**发出。所以浏览器立刻收到首字节，用户看到"正在检索"而不是白屏。

目标写在 `api/ask.py` 头部：

> **流式**。首字节目标 1.5 秒，先告诉用户"正在检索"，再逐字给答案。`status` 事件是真实进度（检索确实要几百毫秒），不是假动画。

### 7.4 `recursion_limit` 的位置坑

```python
def agent_runtime_config(ctx, thread_id=None) -> dict:
    return {
        "recursion_limit": settings.recursion_limit,     # ← 根层
        "configurable": {"thread_id": thread_id or ...},
    }
```

**必须放在 `config` 根层**，放进 `configurable` 会**静默失效**——然后一个打转的 Agent 会跑上千步才被框架默认值拦住。

`recursion_limit` 数的是"超级步"（一次模型调用或一次工具调用算一步），不是"轮"。默认 32 大约够 5 轮 + 若干工具调用。

---

## 八、预算与成本

| 参数 | 默认 | 说明 |
|---|---|---|
| `MAX_ROUNDS` | 4 | 最多几轮模型调用 |
| `TURN_TOKENS` | 70000 | 单轮 token 上限（输入+输出） |
| `MAX_TOOL_CALLS` | 3 | 单轮最多几次工具调用 |
| `RECURSION_LIMIT` | 32 | LangGraph 超级步上限 |

**三个数字的关系**（要一起理解）：

```
一次问答最多 4 轮模型调用
每轮最多 3 次工具调用（合计最多 12 次，但 tool_cap 是针对累计的）
总 token 不超过 70000
超级步不超过 32
```

`AskContext.max_tool_calls` 默认值写的是 12，但 `from_user()` 会用 `settings.max_tool_calls`（默认 3）覆盖。

实际开销：一次问答通常 1~3 轮，输入 3000~8000 token（含检索片段），输出 200~800 token。

---

## 九、可中断性

```python
# 前端
const controller = new AbortController()
for await (const ev of streamAsk(payload, controller.signal)) { ... }
// 用户点"停止" → controller.abort()
```

中断后发生什么：

| 层面 | 行为 |
|---|---|
| HTTP | fetch 中止，连接关闭 |
| FastAPI | `StreamingResponse` 的生成器被取消 |
| LangGraph | `astream` 被取消（`CancelledError`） |
| 数据库 | 已经写入的用户消息保留（`add_message` 在流开始前就执行了） |
| `after_agent` | **不执行**（取消路径），所以助手消息不落库 |

所以"中断"的结果是：对话历史里有一条用户提问，没有回答。这是符合直觉的（用户主动放弃）。

**本轮只读**：除了用户明确要求建待办（`create_todo`），问答不产生任何写操作。所以"中断"不会有副作用残留。

---

## 十、上下文组装

```python
async def _compose_user_content(query, turns, attachments, store) -> str | list:
    text = query if turns == 0 else f"{history_hint(turns)}\n\n{query}"

    # 文档附件：拼进文本
    blocks = []
    budget = settings.chat_attach_max_chars      # 20000
    for a in docs:
        if a["status"] != "ready":
            blocks.append(f"【附件：{a['file_name']}】（解析失败：{a.get('error') or '未知原因'}）")
            continue
        body = a["extracted_text"]
        if len(body) > budget:
            body = body[:budget] + "\n……（附件内容过长，已截断）……"
        blocks.append(f"【附件：{a['file_name']}】\n{body}")
        budget -= len(body)
        if budget <= 0: break
    if blocks:
        text += "\n\n以下是用户随问题上传的附件内容，请结合这些内容回答：\n\n" + "\n\n".join(blocks)

    # 图片：转 content blocks
    if not images:
        return text
    content = [{"type": "text", "text": text}]
    for a in images[: settings.chat_attach_max_images]:     # 最多 4 张
        data = await asyncio.to_thread(path.read_bytes)
        if len(data) > MAX_IMAGE_BYTES:                      # 6 MB
            content.append({"type": "text", "text": f"\n（图片 {a['file_name']} 过大，未随请求发送）"})
            continue
        b64 = base64.b64encode(data).decode()
        content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
    return content
```

三个预算控制：

| 控制 | 值 | 防什么 |
|---|---|---|
| 文档总字符 | 20000 | 一份长文档吃掉整个上下文 |
| 图片张数 | 4 | base64 让请求体膨胀 |
| 单张图片 | 6 MB | 单张就超限 |

注意"解析失败的附件"也会把**失败原因**写进 prompt：

```
【附件：xxx.pdf】（解析失败：PDF 未提取到文字（可能是扫描件，需要 OCR））
```

这样模型能诚实地告诉用户"这个附件我没读到内容"，而不是装作没看见。

---

## 十一、多个会话的隔离

```python
config = agent_runtime_config(ctx, thread_id=f"{auth.id}:{session_id}")
```

`thread_id` 用 `用户id:会话id`，保证：

- 不同用户的会话绝不混；
- 同一用户的不同会话互不影响。

`checkpointer` 当前传的是 `None`（`build_ask_agent(models.strong, ctx, db)` 没传）。所以**没有跨请求的对话状态持久化**——历史是每次从 `qa_messages` 读最近 4 轮重新组装的。

这是有意的简化：多轮上下文由数据库提供，不依赖 LangGraph 的 checkpoint。好处是"重启服务不丢对话"，坏处是"不能在流程中间断点续跑"（问答也不需要）。

---

## 十二、改这个模块的注意事项

| 想改什么 | 要动哪 | 风险 |
|---|---|---|
| 改系统提示词 | `agents/ask/prompt.py` 的 `ASK_SYSTEM` | 前缀变了 → 缓存失效（成本上升）；**不要掺变量** |
| 加一个工具 | `tools/registry.py` + `prompt.py` 的"工具使用"段 | 工具越多模型选错概率越高 |
| 调预算 | `MAX_ROUNDS` / `TURN_TOKENS` / `MAX_TOOL_CALLS` | 太小会提前收尾，太大会烧钱 |
| 改引用规则 | `middleware/citation.py` | 改错会让角标失效或误伤 |
| 改中间件顺序 | `graph.py` 的 `middleware=[...]` | 顺序即执行顺序；`persist_run` 必须最后 |
| 加中间件 | 同上 | 用装饰器写，直接放实例，不要加括号 |
| 改检索范围逻辑 | `tools/registry.py` 的 `effective_scope` | 越界会让用户选的"知识范围"失效 |

**最容易改错的**：在 `ASK_SYSTEM` 里加一句"当前时间是 {now}"。看起来无害，实际上让每次请求的前缀都不同，prompt 缓存命中率归零。**任何动态内容都要放用户消息侧**（`history_hint` 就是这么处理的）。

---

## 十三、这篇文档对应的代码位置

| 主题 | 文件 | 行数 |
|---|---|---|
| Agent 装配 | `app/agents/ask/graph.py` | 77 |
| 运行时上下文 | `app/agents/ask/context.py` | 94 |
| 系统指令 | `app/agents/ask/prompt.py` | 53 |
| 工具集 | `app/agents/ask/tools/registry.py` | 283 |
| 预算守卫 | `middleware/budget.py` | 76 |
| 上下文水位 | `middleware/trimmer.py` | 63 |
| 缓存标记 | `middleware/cache_marker.py` | 60 |
| 工具硬上限 | `middleware/tool_cap.py` | 85 |
| 工具授权 | `middleware/tool_guard.py` | 85 |
| 引用校验 | `middleware/citation.py` | 107 |
| 落账 | `middleware/persist.py` | 95 |
| SSE 与接口 | `app/api/ask.py` | 565 |
| SSE 编码 | `app/infra/sse.py` | 24 |

上一篇：[06 入库流水线](./06-入库流水线.md) · 下一篇：[08 检索与向量](./08-检索与向量.md)
