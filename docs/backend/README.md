# 后端技术文档 · 总览

> 项目：拾穗 · 个人信息管家（Personal Information Manager）
> 技术栈：Python 3.12 · FastAPI · PostgreSQL 16 + pgvector · LangChain / LangGraph
> 本文是所有后端文档的**入口**：先读它建立全局观，再按需跳到具体模块。
>
> 配套文档：[本地启动指南](../guides/01-本地启动指南.md) · [数据库连接指南](../guides/02-数据库连接指南.md) · [前端技术文档](../frontend.md)

---

## 一、这个后端到底在做什么

一句话：**把用户随手丢进来的东西，变成可以被检索、被引用、被问的东西。**

它要解决的不是"存笔记"，而是三个连续的问题：

| 问题 | 传统笔记软件的答案 | 这个系统的答案 |
|---|---|---|
| 我记过什么？ | 按时间倒序列出来 | 自动抽标题/摘要/标签，还能按语义找回"我记得提过但想不起关键词"的内容 |
| 这些内容之间有什么关系？ | 靠手动加链接 | 向量相似度自动建关联，反向往返都可见 |
| 我问一个问题，能基于我自己的东西回答吗？ | 全文搜关键词 | 混合检索 + Agent 多轮查证 + **每个事实带可点开的原文角标** |

第三点是整个项目的技术核心，也是它和"套壳 ChatGPT"的根本区别：**答案必须可溯源**。模型可以说错话，但引用角标由程序校验，编造的角标会被降级成"（来源未核实）"。

---

## 二、技术栈与选型理由

| 层 | 选型 | 为什么是它（而不是更常见的替代品） |
|---|---|---|
| Web 框架 | FastAPI 0.115+ | 原生 async、Pydantic 校验、自动 OpenAPI；SSE 用 `StreamingResponse` 就够，不需要额外库 |
| 数据库 | PostgreSQL 16 | 一个库同时解决：关系数据、JSONB、全文检索（`tsvector`）、向量检索（pgvector）、行级安全（RLS） |
| 向量 | pgvector（HNSW 索引） | 不引入第二个数据库。数据量在个人场景下（万级切片）完全够用，且**向量和业务数据在同一个事务里**，不会出现"库里有记录、向量库没有"的不一致 |
| 数据访问 | **手写 SQL + psycopg3**（不用 ORM） | 关键原因是 RLS：任何自己开连接池、自己建表的封装都会绕过 `set_config('app.user_id')`，等于绕过安全边界 |
| Agent | LangChain 1.0 + LangGraph 1.0 | 只用它的 `create_agent` 和中间件机制，用框架保证**六个拦截点的执行时机**，而不是自己写循环 |
| 队列 | **PostgreSQL 表 + 轮询**（不用 Redis/Celery） | 任务量每天几十条，多一个中间件就多一个故障点；`for update skip locked` 已足够多进程并发 |
| 认证 | PyJWT + `hashlib.pbkdf2_hmac` | 不引入 passlib/bcrypt（需要编译），标准库够用且可控 |
| 中文分词 | jieba | PostgreSQL 没有中文词典，`simple` 解析器会把整句当一个词元，等于没索引 |
| 日志 | structlog + 标准 logging | 结构化字段 + 可读文本两不误 |

### 2.1 三个"刻意不做"的决定

1. **不做 Agent 化的入库**。入库是固定四步（规范化 → 分析 → 向量化 → 建关联），没有"模型决定下一步"。塞进 Agent 循环会让"记一句话"变成一次 2~4 秒的推理任务，且同一段话每次分类结果可能不同。
2. **不用 `langchain_postgres.PGVectorStore`**。它会自己建表、自己开连接池，连接不经过 `SET LOCAL app.user_id`，**绕开行级安全**。这是安全边界问题，不是性能问题。
3. **不做运行中的历史压缩**。摘要式压缩会改变消息前缀，prompt 缓存整段作废，省下的 token 抵不上重算成本。压缩放在**会话边界**（进 Agent 前只取最近 4 轮），运行中只做熔断。

---

## 三、目录结构：每个目录负责什么

```
backend/
├── app/
│   ├── main.py               # 应用装配：连接池、自检、CORS、8 个路由、异常处理
│   ├── config.py             # 全局配置（所有可调参数，全部来自环境变量）
│   ├── errors.py             # 统一错误模型：HTTP 状态 + 稳定 code + 可读 message
│   │
│   ├── api/                  # 接口层：只做参数校验、编排、格式转换
│   │   ├── deps.py           #   依赖：身份、连接池、模型
│   │   ├── auth.py           #   注册 / 登录 / 当前用户
│   │   ├── items.py          #   记录增删改查、上传、下载、状态、重新分析
│   │   ├── library.py        #   资料库：分类树、文件列表、整合综述
│   │   ├── ask.py            #   问答（SSE 流式）+ 附件 + 会话
│   │   ├── search.py         #   全局检索
│   │   ├── todos.py          #   待办
│   │   ├── digests.py        #   阶段总结
│   │   └── stats.py          #   首页概览 + 用量
│   │
│   ├── repo/                 # 数据访问层：只写 SQL，不含业务判断
│   │   ├── records.py        #   记录、分析、切片、关联
│   │   ├── library.py        #   分类树、文件列表、综述缓存
│   │   ├── qa.py             #   会话与消息
│   │   ├── todos.py          #   待办
│   │   ├── digests.py        #   总结与证据
│   │   ├── users.py          #   用户（走两个 security definer 函数）
│   │   ├── overview.py       #   首页聚合
│   │   ├── chat_attachments.py
│   │   └── infra.py          #   任务队列、执行记录、token 账本
│   │
│   ├── infra/                # 基础设施：可替换的外部依赖适配
│   │   ├── db.py             #   连接池 + 租户事务（set_config app.user_id）
│   │   ├── llm.py            #   模型工厂：两档 chat + embeddings
│   │   ├── retrieval.py      #   混合检索（向量 + 全文 + RRF 融合）
│   │   ├── textproc.py       #   规范化、分词、切片、哈希（纯函数，可完整单测）
│   │   ├── fileparse.py      #   PDF/Word/Excel/PPT/文本 → 纯文本
│   │   ├── filestore.py      #   本地磁盘存储（uuid 命名、防穿越、边写边算哈希）
│   │   ├── security.py       #   密码哈希 + JWT
│   │   ├── sse.py            #   SSE 编码
│   │   └── winloop.py        #   Windows 事件循环适配（Selector）
│   │
│   ├── agents/               # 三条业务线
│   │   ├── ingest/           #   入库：pipeline / extract / embed / link / prompt / schema
│   │   ├── ask/              #   问答：graph / context / prompt / tools / middleware
│   │   ├── digest/           #   阶段总结：generate / verify
│   │   └── consolidate.py    #   分类整合（知识综述）
│   │
│   └── schemas/models.py     # Pydantic 出入参模型
│
├── workers/                  # 后台任务进程
│   ├── worker.py             #   通用 Worker 循环（领取、执行、重试、优雅退出）
│   ├── ingest_worker.py      #   只处理 ingest
│   └── digest_worker.py      #   只处理 digest
│
├── alembic/                  # 迁移
│   ├── env.py                #   从 settings 读连接串（优先 MIGRATION_DATABASE_URL）
│   └── versions/             #   0001 ~ 0008
├── migrations/001_init.sql   # 0001 迁移实际执行的建表 SQL（476 行，含 RLS 策略）
├── scripts/verify_db.py      # 数据库健康自检（结构/RLS/权限/行为四类核对）
├── tests/                    # unit（不需要数据库）+ integration（需要真实库）
├── run_api.py                # 开发入口（带热重载 + Windows loop 适配）
├── run_api_service.py        # 常驻入口（无热重载 + 日志落文件 + 校准 cwd）
├── start_api.cmd             # 双击启动
├── stop_api.cmd              # 双击停止
└── Makefile                  # 常用命令集合
```

### 3.1 分层的硬规矩

| 层 | 可以做 | 绝对不要做 |
|---|---|---|
| `api/` | 校验参数、开事务、调 repo/agent、组装返回 | 写 SQL、算业务规则（如"正文变了要不要重分析"应该显式表达而非散落） |
| `repo/` | 写 SQL、返回 dict | 调模型、抛业务异常（除少数校验）、决定事务边界 |
| `infra/` | 封装外部依赖（DB/LLM/文件/分词） | 知道"记录""待办"这类业务概念 |
| `agents/` | 编排多步流程、调模型、调 repo | 直接处理 HTTP |

这条纪律的直接好处：`infra/textproc.py` 是纯函数，可以完整单测；`repo/` 换实现不影响业务判断；`api/` 变薄后一眼能看出"这个接口做了什么"。

---

## 四、一次请求的完整链路

### 4.1 保存一条笔记（POST /api/items）

```
浏览器
  │ POST /api/items  { rawInput: "...", kind: "note" }
  ▼
main.py 的 AppError handler / CORS
  ▼
api/deps.current_user          解析 Bearer token → UUID（只信 sub，不信请求体）
  ▼
api/items.create_item
  ├─ textproc.normalize        统一换行、去行尾空白、压缩空行
  ├─ textproc.content_hash     sha256 → 去重键
  ├─ textproc.segment          jieba 分词 → search_text
  └─ db.tx(user_id)            ┌─ 一个事务里做两件事：
       ├─ repo.records.create_item   插入 items（on conflict 判重）
       └─ repo.infra.enqueue         插入 jobs（kind=ingest）
                                   └─ 提交
  ▼
返回 201 { id, analysisStatus: "pending", capturedAt }
  │
  │  （浏览器拿到 id，立刻显示在列表里）
  ▼
后台 Worker（轮询 jobs 表）
  ├─ claim_job（for update skip locked，带 15 分钟租约）
  ├─ run_ingest：抽文件文本 → 规范化 → 调模型分析 → 切片向量 → 建关联
  └─ finish_job（写 result）或 retry_job（指数退避）
```

**为什么"投递任务"和"写库"在同一个事务里**：如果分开，可能出现"记录存了但任务没投递"，那条记录就永远停在 pending，而且没人会知道。放同一事务后，要么都成功，要么都回滚。

**为什么接口立刻返回**：用户按下回车就该看到东西进列表。等模型分析完（2~10 秒）再返回，体验上就是"点了没反应"。

### 4.2 问一个问题（POST /api/ask，SSE）

```
浏览器 fetch(POST /api/ask)  ← 不能用 EventSource：需要 POST + Authorization
  ▼
api/ask.ask
  ├─ 会话：有 sessionId 就用，没有就建一个
  ├─ 额度：查 usage_ledger 今日用量，超了返回 429
  ├─ 历史：取最近 4 轮（user/assistant，不含 tool）
  ├─ 附件：文档取 extracted_text 拼进消息；图片转 base64 走多模态
  ├─ 知识范围：选了分类就展开成"自身 + 全部子孙"
  ├─ 落库用户消息
  └─ 构建 AskContext（一次请求一个，累加 rounds/tokens/citations）
  ▼
agents/ask/graph.build_ask_agent
  create_agent(model=strong, tools=5个, middleware=7个)
  ▼
astream(stream_mode=["messages","updates"])
  ├─ 中间件 ①before_model  budget_guard     轮次/token/打转检测
  ├─ 中间件 ②before_model  context_trimmer  上下文水位熔断
  ├─ 中间件 ③wrap_model    cache_marker     prompt 缓存标记（可关）
  ├─ 中间件 ④wrap_model    tool_cap         工具调用硬上限（到顶就摘工具）
  ├─ 中间件 ⑤wrap_tool     tool_guard       授权 + 连续失败 3 次停用 + 打转指纹
  ├─ 中间件 ⑥after_model   citation_check   引用校验 + 用量累计
  └─ 中间件 ⑦after_agent   persist_run      落消息 + runs + usage_ledger
  ▼
SSE 事件流（每帧 event: xxx \n data: {...} \n\n）
  meta   {turnId, sessionId}
  status {stage: retrieving | reading | answering}
  token  {t: "你"}          ← 逐字推，前端立刻渲染
  ...
  citation {n, chunkId, itemId, title, quote}
  done   {citations, tokens, truncated, rounds}
```

**为什么首字节要快**：`meta` 和 `status: retrieving` 立刻发出，用户马上看到"正在检索"，而不是白屏等 3 秒。

### 4.3 生成一份阶段总结（POST /api/digests）

```
api/digests.create_digest
  ├─ 校验时间范围
  ├─ 投递 jobs（kind=digest）→ 返回 202 + jobId
  └─ 前端轮询 GET /api/digests/jobs/{id} 看进度
  ▼
Worker（digest）
  ├─ repo.digests.collect_stats    先把所有数字算出来（不靠模型）
  ├─ 调强档模型生成正文（只让它写文字，不让它算数）
  ├─ agents/digest/verify.py       校验正文里的数字与 stats 是否一致
  └─ 落 digests + digest_evidence（绑定每条记录的分析版本）
```

**为什么数字不让模型算**：模型算错数的概率不低，而且错得很像对的。正确做法是程序统计出真实数字，再让模型基于这些数字写文字，最后校验"正文里出现的数字是否都在 stats 里"。

---

## 五、十条关键设计决策（含理由）

| # | 决策 | 理由 | 代价 |
|---|---|---|---|
| 1 | 业务表全部 `enable + force` RLS | 数据隔离不依赖应用层 `where`，漏写条件也不泄漏 | 每次开事务都要 `set_config`；无权限时静默 0 行，难排查 |
| 2 | 三个数据库角色分离 | 超级用户/owner 绕过 RLS，且不报错 | 配置项变多，漏配 `WORKER_DATABASE_URL` 会在冷门接口炸 |
| 3 | 检索 SQL 刻意不写 `where user_id` | 由 RLS 兜底，多一道锁 | 依赖 RLS 正确配置；单测难以覆盖真实行为 |
| 4 | 入库固定四步、不用 Agent | 成本低、延迟可预测、结果可复现 | 灵活性差，新需求要改代码 |
| 5 | 只有问答用 Agent | 只有"多轮查证"真的需要循环 | 问答链路复杂度集中在一个地方 |
| 6 | 引用由程序校验，不信任模型 | 可信度是产品的全部价值 | 需要工具返回带编号片段的设计配合 |
| 7 | 用 `runs` 表做幂等 | 重试不重复烧钱、不重复分析 | 每个流程都要设计幂等键 |
| 8 | 队列用数据库表 | 少一个中间件、少一套运维 | 轮询有 1 秒级延迟（`WORKER_POLL_INTERVAL`） |
| 9 | 中文必须提前分词 | PG 无中文词典，不分词等于没索引 | 写入多一步 CPU；分词结果与原文不同，需另存 `search_text` |
| 10 | 正文版本（`body_hash`）与文件字节哈希（`content_hash`）分离 | 一个管"分析是否过期"，一个管"文件是否重复" | 两个哈希字段容易混用 |

---

## 六、模块文档索引

按"我想改什么"来找文档，比按目录找更快。

| 我想…… | 读这篇 |
|---|---|
| 搞懂应用怎么装配、启动时做了什么检查 | [01 架构与请求生命周期](./01-架构与请求生命周期.md) |
| 加一个配置项、改端口、看日志、理解 Windows 事件循环 | [02 配置与运行](./02-配置与运行.md) |
| 加表、改表、理解 RLS 与触发器、写迁移 | [03 数据库与迁移](./03-数据库与迁移.md) |
| 查某个接口的参数/返回/错误码 | [04 API 接口参考](./04-API接口参考.md) |
| 改 SQL、理解 repo 分层、处理"静默 0 行" | [05 数据访问层](./05-数据访问层.md) |
| 改入库流程、调分析提示词、改切片策略 | [06 入库流水线](./06-入库流水线.md) |
| 改问答行为、加工具、调预算、改引用规则 | [07 问答 Agent](./07-问答Agent.md) |
| 调检索效果、理解 RRF、处理中文召回 | [08 检索与向量](./08-检索与向量.md) |
| 加任务类型、改并发、理解重试与租约 | [09 任务队列与 Worker](./09-任务队列与Worker.md) |
| 改文件解析、加新格式、处理上传安全 | [10 文件处理](./10-文件处理.md) |
| 改阶段总结、改分类整合 | [11 总结与分类整合](./11-总结与分类整合.md) |
| 理解鉴权、多租户、错误码、密钥管理 | [12 安全与多租户](./12-安全与多租户.md) |
| 跑测试、做数据库自检、上线前检查 | [13 测试与运维自检](./13-测试与运维自检.md) |

---

## 七、三种常见改动的标准动作

### 7.1 加一个接口

```python
# 1) app/api/xxx.py 里加路由
@router.get("/things/{thing_id}")
async def get_thing(
    thing_id: UUID,
    auth: AuthUser = Depends(current_user),   # 必带，身份只从这里来
    db: Database = Depends(get_db),
) -> dict:
    async with db.tx(auth.id) as conn:        # 必带，事务里注入 app.user_id
        row = await thing_repo.get(conn, thing_id)
    if not row:
        raise NotFound("不存在")
    return _to_out(row)
```

三条不能省：`current_user` 依赖、`db.tx(auth.id)`、找不到时抛 `NotFound`（别返回 `None` 让前端猜）。

### 7.2 加一张表

1. 新建 `alembic/versions/0009_xxx.py`，写 `upgrade()`/`downgrade()`；
2. 建表 → `enable` + `force` RLS → 写策略（有 `user_id` 直接比，没有就 `exists` 回溯父表）；
3. **单独 `grant` 给 `pim_app` 和 `pim_worker`**（`grant on all tables` 不会自动覆盖新表）；
4. 跑 `alembic upgrade head` + `scripts.verify_db`。

### 7.3 加一个问答工具

1. 在 `app/agents/ask/tools/registry.py` 里用 `@tool` 装饰器写函数；
2. 函数内部必须用 `db.tx(ctx.user_id)`（身份从闭包拿，不能让模型传）；
3. 返回**带编号的片段**：调 `_register_evidence(ctx, chunk_id, item_id, title, quote)` 拿编号，并在返回 JSON 里带上 `n`；
4. 把工具加进 `return [...]` 和 `TOOL_NAMES`；
5. 在 `app/agents/ask/prompt.py` 里说明什么场景用它（系统提示词改了就改变了前缀，注意缓存）。

---

## 八、已知边界与未完成项

诚实地列在这里，避免后来者以为是"漏看"：

| 项 | 现状 | 影响 |
|---|---|---|
| 扫描件 PDF | 不支持（无 OCR） | `parse_error` 会明确提示"可能是扫描件" |
| 图片进资料库 | 不支持（只支持问答附件走多模态） | 上传时会明确拒绝，不会静默失败 |
| embedding 未配置 | 自动降级为本地确定性向量（非语义） | 检索以关键词为主；语义召回质量下降 |
| 向量模型升级 | 无批量重建入口 | 换模型需手工重跑（`reanalyze` 逐条） |
| 回收站 | 只有软删除，无恢复界面/接口 | 误删要手工改 `deleted_at` 或走脚本 |
| 前端包体积 | 主 JS 约 1.08 MB（未分包） | 首屏在慢网下偏慢 |
| 独立模型评审 | 曾因网络故障未执行 | 架构决策缺一次外部校验 |
| 分布式追踪 | 只有 structlog 结构化日志 | 跨进程排查要靠 `job id` / `session id` 串 |

---

## 九、读代码的顺序建议

如果你要在 30 分钟内建立完整认知，按这个顺序读：

1. `app/config.py` —— 所有可调参数在这里，等于一份"功能清单"；
2. `app/main.py` —— 启动做了哪四件事、注册了哪些路由；
3. `app/infra/db.py` —— 理解 `tx(user_id)` 与 `system_tx()` 的区别（这是全库的地基）；
4. `app/api/items.py` —— 最短的一条完整链路（校验 → 事务 → repo → 投递任务）；
5. `app/agents/ingest/pipeline.py` —— 后台到底做了什么；
6. `app/infra/retrieval.py` —— 检索为什么是这么写的；
7. `app/agents/ask/graph.py` + 七个中间件 —— 唯一用 Agent 的地方；
8. `app/repo/records.py` —— 看真实 SQL 长什么样。

读完这 8 个文件，剩下的都是它们的组合。
