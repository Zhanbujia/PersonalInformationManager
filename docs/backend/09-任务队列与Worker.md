# 09 · 任务队列与 Worker

> 这个系统没有 Redis、没有 Celery、没有 RabbitMQ。队列就是一张 PostgreSQL 表。
> 这篇解释为什么这样够用、并发怎么保证、Worker 崩了任务会不会丢。

---

## 一、为什么用数据库表做队列

`repo/infra.py` 开头：

> 队列用数据库轮询而不是 Redis：任务量很小（每天几十条），多一个中间件就多一个故障点。领取用 `for update skip locked`，保证多个 worker 不会抢到同一条。

具体算一笔账：

| 维度 | Redis/Celery | 数据库表 |
|---|---|---|
| 额外组件 | 1 个（+ 可能的 broker、result backend） | 0 |
| 持久化 | 需配置 AOF/RDB，仍有丢失窗口 | 天然持久（WAL） |
| 事务性 | 与业务事务**无法原子**（"写库成功但投递失败"） | **同一个事务**，要么都成要么都回滚 |
| 排查 | 要连两个地方看 | 一条 SQL 就能看全 |
| 延迟 | 毫秒级 | 秒级（轮询间隔） |
| 吞吐上限 | 十万级/秒 | 千级/秒（这个场景够用） |

**"同一事务"这一条是决定性的**：

```python
async with db.tx(auth.id) as conn:
    created, duplicate = await records_repo.create_item(conn, ...)   # 写记录
    await infra_repo.enqueue(conn, kind="ingest", payload={...})     # 投递任务
# 一起提交
```

如果队列在 Redis，这两步无法原子：可能记录写成功了、投递失败了 → 那条记录永远停在 `pending`，而且**没有任何告警**（用户只会觉得"怎么没分析"）。

用同一张库的表，这个问题从根上不存在。

**代价**：任务延迟 = 轮询间隔（默认 1 秒）。对"记一条笔记，几秒后看到摘要"这个场景，1 秒的额外延迟完全可以接受。

---

## 二、`jobs` 表

```sql
create table jobs (
    id           bigserial primary key,
    kind         text not null,
    payload      jsonb not null,
    run_at       timestamptz not null default now(),   -- 何时可以执行（支持延迟）
    locked_at    timestamptz,                           -- 何时被领走
    locked_by    text,                                  -- 谁领的
    attempts     int not null default 0,                -- 已尝试次数
    max_attempts int not null default 3,
    last_error   text,
    result       jsonb,                                 -- 产出（如 digestId）
    finished_at  timestamptz,                           -- 终结时间
    created_at   timestamptz not null default now()
);
create index jobs_ready on jobs (run_at) where locked_at is null;
```

### 2.1 字段语义

| 字段 | 谁写 | 含义 |
|---|---|---|
| `payload` | 投递方 | 任务参数，**含 `userId`**（Worker 的身份来源） |
| `run_at` | 投递方 / 重试 | 最早可执行时间。延迟任务靠它 |
| `locked_at` / `locked_by` | Worker 领取 | 租约标记 |
| `attempts` | Worker 领取时 +1 | "第几次尝试" |
| `last_error` | Worker 失败时 | 最近一次错误（截断到 2000 字） |
| `result` | Worker 成功时 | 产出，供轮询接口回读 |
| `finished_at` | Worker 成功 / 达到上限 | **非空 = 终结**，不会再被领取 |

**"终结"的判定是 `finished_at is not null`**，不是 `status` 字段（这张表没有 status）。这比加一个状态列更简单：只要看"结束时间有没有值"。

### 2.2 为什么 `id` 是 `bigserial` 而不是 uuid

因为要"按 id 排序取最早的任务"（`order by run_at asc, id asc`）。自增整数比 uuid 的排序和索引都便宜。这张表不含租户敏感信息，不需要 uuid 的不可猜测性。

### 2.3 部分索引 `jobs_ready`

```sql
create index jobs_ready on jobs (run_at) where locked_at is null;
```

只索引"未被锁定"的行。领取任务的查询是：

```sql
where (locked_at is null or locked_at < now() - lease) and finished_at is null and run_at <= now()
```

大部分时间大部分行都是"未被锁定"的，部分索引的价值在于：**已完成/已锁定的任务不会占用索引空间**，队列积压时索引仍然很小。

（注意查询里有 `or locked_at < ...`，部分索引对后半段用不上，但前半段能覆盖大多数情况。想更彻底可以再加一个 `(locked_at)` 上的索引，当前数据量不需要。）

---

## 三、投递：`enqueue`

```python
async def enqueue(conn, *, kind, payload, max_attempts=3) -> int:
    cur = await conn.execute(
        "insert into jobs (kind, payload, max_attempts) values (%s, %s::jsonb, %s) returning id",
        (kind, json.dumps(payload, ensure_ascii=False), max_attempts),
    )
    return (await cur.fetchone())["id"]
```

三个细节：

**① 用 `system_tx()` 调用**（jobs 没有租户列，也不该按用户过滤）。

**② `payload` 里必须有 `userId`**：

```python
await infra_repo.enqueue(conn, kind="ingest", payload={"itemId": str(created["id"]), "userId": str(auth.id)})
```

Worker 靠它开事务。漏了会在 `_handle_ingest` 里 `KeyError: 'userId'`，任务重试 3 次后终结。

**③ `returning id` 需要 `select (id)` 权限**：应用角色只有这一列的读权限（见 [03 数据库与迁移](./03-数据库与迁移.md)）。

---

## 四、领取：`claim_job`

```python
async def claim_job(conn, worker_id, kinds, *, lease_seconds=900) -> dict | None:
    cur = await conn.execute("""
        update jobs
           set locked_at = now(), locked_by = %(worker)s, attempts = attempts + 1
         where id = (
             select id from jobs
              where (locked_at is null
                     or locked_at < now() - make_interval(secs => %(lease)s))
                and finished_at is null
                and run_at <= now()
                and kind = any(%(kinds)s)
              order by run_at asc, id asc
              limit 1
              for update skip locked
         )
        returning id, kind, payload, attempts, max_attempts
    """, {"worker": worker_id, "kinds": kinds, "lease": lease_seconds})
    return await cur.fetchone()
```

这是整个队列的核心。逐段看。

### 4.1 `for update skip locked`

**作用**：并发 worker 同时来领任务时，PostgreSQL 会给候选行加行锁；`skip locked` 让"已被人锁住的行"直接跳过，而不是等待。

```
Worker A: 开始事务，选中 id=1，加锁，UPDATE，提交
Worker B: 同时开始事务，选中 id=1 → 被 A 锁住 → skip locked → 改选 id=2
```

没有 `skip locked` 的话，B 会**阻塞等待** A 提交，然后发现 id=1 已经不满足条件（`locked_at` 非空），再重新选——白白浪费一次往返。

### 4.2 `update ... where id = (select ... for update skip locked)`

这是一个"子查询加锁 + 外层更新"的原子写法。

能不能拆成两步？

```python
# ❌ 不行
row = await conn.execute("select id from jobs where ... limit 1")
await conn.execute("update jobs set locked_at = now() where id = %s", (row["id"],))
```

两个 worker 可能同时 `select` 到同一行（都没有加锁），然后都去 `update`——第二个会覆盖第一个的 `locked_by`，**同一个任务被处理两次**。

`select ... for update` 加了行锁，但如果不用 `skip locked`，第二个会阻塞。而"子查询里的 `for update`"和外层 `update` 在同一个语句里，锁一直持有到语句结束，原子性有保证。

### 4.3 租约（lease）

```sql
(locked_at is null or locked_at < now() - make_interval(secs => %(lease)s))
```

`lease_seconds=900`（15 分钟）。含义：

> 如果一个任务被领走超过 15 分钟还没完成，说明领它的那个 Worker 大概率已经死了，允许别人重新领取。

这是"Worker 崩溃不漏任务"的机制。没有它，一条被 `locked_at` 标记的任务会永远卡住（因为领取条件是 `locked_at is null`）。

**15 分钟够吗**：一条 ingest 通常 3~10 秒，一份 digest 最多 90 秒。15 分钟是 100 倍余量。太长会导致"真的崩溃后要等很久才重试"，太短会导致"任务还在跑就被别人领走"（重复处理）。

**重复处理是安全的**（会浪费一次模型调用）：因为流水线是幂等的（`runs` 表 + `replace_chunks` 先删后插），跑两次结果一致。

### 4.4 `attempts` 在领取时 +1

不是失败时加。好处：任务一被领走就能看出"这是第几次尝试"，排查时不用推算。

### 4.5 `order by run_at asc, id asc`

先到先得。`run_at` 相同（同一批投递）时按 id，保证**确定性**（否则同一批任务的执行顺序随机，排查时无法复现）。

**当前没有优先级机制**。所有任务平等。如果将来要"让某个任务优先"，加一列 `priority` 并在 `order by` 里排在最前即可。

---

## 五、完成、失败、重试

```python
async def finish_job(conn, job_id, result=None):
    await conn.execute(
        "update jobs set finished_at = now(), locked_at = null, result = %s::jsonb where id = %s",
        (None if result is None else json.dumps(result, ensure_ascii=False, default=str), job_id),
    )

async def retry_job(conn, job_id, error, delay_sec=30):
    await conn.execute("""
        update jobs
           set locked_at = null, locked_by = null, last_error = %s,
               run_at = now() + make_interval(secs => %s),
               finished_at = case when attempts >= max_attempts then now() else null end
         where id = %s
    """, (error[:2000], delay_sec, job_id))
```

### 5.1 失败重试的关键：`finished_at` 的条件赋值

```sql
finished_at = case when attempts >= max_attempts then now() else null end
```

| 情况 | `finished_at` | 结果 |
|---|---|---|
| `attempts < max_attempts` | `null` | 任务留在队列里，等 `run_at` 到点重试 |
| `attempts >= max_attempts` | `now()` | 任务终结，不再重试 |

`last_error` 无论哪种情况都会写，所以"达到上限后为什么失败"是可查的。

### 5.2 退避策略

```python
# workers/worker.py
delay = min(30 * (2 ** max(0, job["attempts"] - 1)), 600)
```

| 第几次尝试 | 失败后等待 |
|---|---|
| 1 | 30 秒 |
| 2 | 60 秒 |
| 3 | 120 秒（但如果 `max_attempts=3`，第 3 次失败就终结了） |

上限 600 秒（10 分钟），避免退避时间无限增长。

**为什么需要退避**：如果失败原因是"模型网关限流"，立即重试会继续失败、继续消耗额度。退避给上游恢复的时间。

`retry_job` 的注释："失败重排。delay 按次数退避，避免一条坏任务高频空转。"

---

## 六、Worker 主循环

```python
class Worker:
    def __init__(self, kinds: list[str], name: str | None = None):
        self.kinds = kinds
        self.name = name or f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self.db = Database(settings.effective_worker_database_url,
                          min_size=1, max_size=settings.worker_concurrency + 2, name="worker")
        self.models = Models()
        self.embeddings = Embeddings()
        self._stopping = asyncio.Event()
        self._tasks: set[asyncio.Task[None]] = set()

    async def run(self):
        setup_logging(settings.env, settings.debug)
        await self.db.open()
        self._install_signal_handlers()
        logger.info("worker 启动 name=%s kinds=%s", self.name, self.kinds)

        try:
            while not self._stopping.is_set():
                self._tasks = {t for t in self._tasks if not t.done()}
                if len(self._tasks) >= settings.worker_concurrency:
                    await asyncio.wait(self._tasks, return_when=asyncio.FIRST_COMPLETED)
                    continue

                job = await self._claim()
                if job is None:
                    await asyncio.sleep(settings.worker_poll_interval)
                    continue
                task = asyncio.create_task(self._run_job(job))
                self._tasks.add(task)
        finally:
            if self._tasks:
                logger.info("等待 %s 个在途任务完成", len(self._tasks))
                await asyncio.gather(*self._tasks, return_exceptions=True)
            await self.db.close()
            logger.info("worker 退出 name=%s", self.name)
```

### 6.1 有界并发

```python
if len(self._tasks) >= settings.worker_concurrency:
    await asyncio.wait(self._tasks, return_when=asyncio.FIRST_COMPLETED)
    continue
```

在途任务数达到 `WORKER_CONCURRENCY`（默认 3）就不再领取，等有一个完成。

**为什么不用 `asyncio.Semaphore`**：早期版本用的是 semaphore，但主循环里 `create_task` 之后立刻继续循环，semaphore 在任务内部 `async with` 才拿——结果是"可以先领 10 个任务，其中 7 个在等信号量"。表现为：`jobs` 表里一堆任务显示"已被领走"，但实际没在跑，而且它们的锁会一直占着（直到租约过期）。

改成"主循环里控制"后，领多少个就是跑多少个。

### 6.2 优雅退出

```python
def _install_signal_handlers(self):
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, self._stopping.set)
        except NotImplementedError:
            pass    # Windows 不支持，靠 KeyboardInterrupt
```

收到 Ctrl+C / SIGTERM 后：

1. `_stopping` 置位，主循环退出，不再领新任务；
2. `finally` 里 `await asyncio.gather(*self._tasks)` 等**在途任务跑完**；
3. 关连接池。

**不 `cancel()` 在途任务**：跑到一半的任务被 cancel 会留下"记录状态是 running、分析没写完"的脏状态。等它跑完（最多几十秒）更安全。

Windows 上 `add_signal_handler` 抛 `NotImplementedError`，所以 Ctrl+C 会触发 `KeyboardInterrupt`——`asyncio.run` 会把它转成 `CancelledError`，`finally` 仍会执行。

### 6.3 轮询间隔

```python
if job is None:
    await asyncio.sleep(settings.worker_poll_interval)   # 默认 1.0 秒
```

没有任务时每秒查一次。这对数据库的压力可以忽略（一条走索引的 update）。

**为什么不用 LISTEN/NOTIFY**：`NOTIFY` 能做到"投递即唤醒"，但需要长连接 + 监听循环，而且"通知丢了就永远收不到"（PG 的 NOTIFY 不持久化）。轮询虽然粗糙，但**永远不会漏任务**。1 秒延迟换可靠性，划算。

### 6.4 连接池大小

```python
max_size=settings.worker_concurrency + 2
```

并发 3 → 池上限 5。多出的 2 条用于"领任务"和"写结果"这些短操作，不和在途任务抢连接。

---

## 七、任务执行与异常处理

```python
async def _run_job(self, job: dict) -> None:
    job_id, payload, kind = job["id"], job["payload"] or {}, job["kind"]
    try:
        result = None
        if kind == "ingest":
            result = await self._handle_ingest(payload)
        elif kind == "digest":
            result = await self._handle_digest(payload)
        else:
            logger.warning("未知任务类型 %s，直接标记完成", kind)

        async with self.db.system_tx() as conn:
            await infra_repo.finish_job(conn, job_id, result=result)
    except Exception as exc:
        logger.exception("任务失败 job=%s kind=%s", job_id, kind)
        delay = min(30 * (2 ** max(0, job["attempts"] - 1)), 600)
        async with self.db.system_tx() as conn:
            await infra_repo.retry_job(conn, job_id, f"{type(exc).__name__}: {exc}", delay)
```

三层保护：

| 层 | 作用 |
|---|---|
| `try/except Exception` | **任何**失败都要落库，不能吞掉 |
| `logger.exception` | 带完整堆栈，便于排查 |
| `retry_job` | 重排或终结，不会让任务悬空 |

**"未知任务类型"标记完成而不是失败**：如果是老版本投递的任务、现在 Worker 不认识了，重试也没用。直接标完成避免反复空转（会打一条 warning 日志）。

### 7.1 两个 handler

```python
async def _handle_ingest(self, payload: dict) -> dict:
    user_id = UUID(payload["userId"])       # ← 必须从 payload 取
    item_id = UUID(payload["itemId"])
    ctx = IngestContext(db=self.db, extractor=Extractor(self.models.extract_llm), embeddings=self.embeddings)
    stats = await run_ingest(ctx, user_id=user_id, item_id=item_id)
    return {"itemId": str(item_id), "userId": str(user_id), **stats}

async def _handle_digest(self, payload: dict) -> dict:
    user_id = UUID(payload["userId"])
    ctx = DigestContext(db=self.db, strong_llm=self.models.strong)
    digest_id = await generate_digest(ctx, user_id=user_id, kind=payload["kind"],
                                     period_start=date.fromisoformat(payload["periodStart"]),
                                     period_end=date.fromisoformat(payload["periodEnd"]))
    return {"digestId": str(digest_id), "userId": str(user_id)}
```

`result` 里都带 `userId`，因为轮询接口要靠它判断"这是不是你的任务"（`api/digests.py` 的 `job_status`）。

---

## 八、三个启动入口

| 入口 | 处理的任务 | 适用 |
|---|---|---|
| `python -m workers.worker` | `ingest` + `digest` | 单机简单场景 |
| `python -m workers.ingest_worker` | 只有 `ingest` | 想让"记一条"不被总结拖慢 |
| `python -m workers.digest_worker` | 只有 `digest` | 同上 |

```python
# workers/ingest_worker.py 全文
from workers.worker import main
if __name__ == "__main__":
    main(["ingest"])
```

**为什么要拆**（`ingest_worker.py` 的注释）：

> 记录是高频路径，总结是低频重活，把两类任务放在同一个进程池里，会让"偶尔生成一次月总结"拖慢"记一条"。

一个 digest 任务要调强档模型 + 多表统计，可能占满一个并发槽 60~90 秒。如果和 ingest 共用 3 个槽，那段时间 ingest 的吞吐降到 2/3。

compose 里就是拆开的：

```yaml
worker-ingest:  command: ["python", "-m", "workers.ingest_worker"]
worker-digest:  command: ["python", "-m", "workers.digest_worker"]
```

两个容器可以独立扩容、独立限流。

---

## 九、幂等：`runs` 表

队列保证"至少执行一次"，不保证"只执行一次"。所以每一步都要幂等。

```python
# infra/repo.py
async def start_run(conn, *, user_id, kind, idem_key, step=None, input_hash=None) -> dict | None:
    existing = select ... where kind = %s and idem_key = %s
    if existing and existing["status"] == "succeeded":
        return None                              # ← 已成功，调用方应复用
    if existing:
        return await update(... status='running', attempt = attempt + 1 ...)
    return await insert(...)
```

调用方的模式：

```python
run = await infra_repo.start_run(conn, ..., idem_key=...)
if run is None:
    # 已经成功过了
    stats["steps"]["analyze"] = "reused"
else:
    # 真的执行
    ...
    await infra_repo.finish_run(conn, run_id=run["id"], status="succeeded", ...)
```

**什么情况下会"重复执行"**：

| 场景 | 结果 |
|---|---|
| Worker 跑到一半被杀，租约过期后被重领 | `start_run` 返回非 None（上次是 running）→ 重新执行 |
| 用户点两次"重新分析" | 第一次成功后再点：`idem_key` 相同但正文没变 → 命中 `succeeded` → 复用 |
| 改了正文后重新分析 | `idem_key` 里的 `text_hash` 变了 → 新 key → 真的重跑 |

**幂等键必须包含 `item_id`**（这是修过的 bug）：

```python
def _idem(user_id, item_id, step, key):
    return f"ingest:{user_id}:{item_id}:{step}:{key}:{INGEST_VERSION}"
```

早期只有 `user_id:step:hash`，导致"同一个人把同一段话记两次"，第二条被判"已执行"→ 直接 failed。

---

## 十、监控与排查

### 10.1 看积压

```sql
-- 积压概览
select kind,
       count(*) filter (where finished_at is null and locked_at is null) as 待领取,
       count(*) filter (where finished_at is null and locked_at is not null) as 处理中,
       count(*) filter (where finished_at is not null) as 已完成,
       count(*) filter (where last_error is not null and finished_at is not null) as 已失败终结
from jobs
where created_at >= current_date - 1
group by kind;
```

**判断 Worker 是否健康**：

| 现象 | 含义 |
|---|---|
| `待领取` 持续增长 | Worker 没起，或起的 Worker 处理不过来 |
| `处理中` 有但不动 | Worker 卡死（可能在等模型响应） |
| `处理中` 超过 15 分钟 | 会被别的 Worker 重领（租约机制） |
| `已失败终结` 增长 | 有系统性问题（密钥/额度/网络） |

### 10.2 看具体失败

```sql
select id, kind, attempts, max_attempts, left(last_error, 300) as err,
       created_at, finished_at
from jobs
where last_error is not null
order by id desc limit 20;
```

### 10.3 看任务产出

```sql
select id, kind, result
from jobs
where result is not null
order by id desc limit 10;
```

ingest 的 `result` 长这样：

```json
{
  "itemId": "...", "userId": "...",
  "steps": {
    "extract": "ok:12345",
    "normalize": "ok",
    "analyze": "ok",
    "embed": "ok:26",
    "link": "ok:3"
  },
  "analysis": { "kind": "note", "title": "...", "keyPoints": 4, "todos": 1 },
  "analysis_status": "done",
  "latency_ms": 8420
}
```

**这是排查 ingest 问题最有用的东西**：一眼能看出哪一步失败、耗时多少。

### 10.4 手工重投一个任务

```sql
-- 把某条记录重投（不需要跑 SQL，界面上点"重新分析"等价）
-- 如果要重跑一个失败的任务：
update jobs set finished_at = null, locked_at = null, locked_by = null,
                attempts = 0, last_error = null, run_at = now()
where id = 123;
```

这比"重新分析"更彻底（后者会新建一个任务，前者复用原任务）。

### 10.5 清空已完成任务（可选维护）

```sql
-- 只保留最近 7 天的任务记录
delete from jobs where finished_at is not null and finished_at < now() - interval '7 days';
```

失败的任务（`last_error` 非空）建议保留更久，便于复盘。

---

## 十一、已知边界

| 边界 | 现状 | 影响 |
|---|---|---|
| 无优先级 | 所有任务平等，FIFO | 大量 ingest 积压时，一个 digest 要排队 |
| 无延迟任务 API | `run_at` 支持，但没有接口设置 | 想做"5 分钟后再处理"要写 SQL |
| `payload` 无 schema 校验 | 投递方自己保证字段 | 漏字段会在 handler 里 `KeyError`，重试 3 次后终结 |
| 无任务取消 | 只能等它跑完 | 用户删了记录，ingest 仍会跑（但收尾会检测到已删除） |
| 无分布式锁外的协调 | 靠 `skip locked` | 跨任务依赖（A 完成后才跑 B）需要自己实现 |
| 重复处理会浪费调用 | 幂等保证结果一致，但模型调用会重复 | 租约过期重领时可能多花一次钱 |
| 没有死信队列 | 超过 `max_attempts` 就终结 | 需要人工看 `last_error` 再决定是否重投 |

---

## 十二、改这个模块的注意事项

| 想做什么 | 要动哪 | 注意 |
|---|---|---|
| 加一种任务类型 | `workers/worker.py` 的 `_run_job` 加分支 + 写 handler | `result` 里带 `userId`（轮询接口要用） |
| 调整并发 | `WORKER_CONCURRENCY` | 同时改连接池上限（`+2` 的逻辑在 `__init__` 里） |
| 调整重试上限 | `JOB_MAX_ATTEMPTS` 或 `enqueue(max_attempts=...)` | 投递时指定的优先 |
| 调整租约 | `claim_job(lease_seconds=...)` | 不要小于"最长单任务耗时" |
| 加优先级 | 加 `priority` 列 + 改 `order by priority desc, run_at asc, id asc` | 记得给新列加索引 |
| 换队列实现 | 只改 `repo/infra.py` 的五个函数 | 调用方不用动（这是分层的收益） |

---

## 十三、这篇文档对应的代码位置

| 主题 | 文件 | 行数 |
|---|---|---|
| Worker 主循环 | `workers/worker.py` | 147 |
| 入库 Worker 入口 | `workers/ingest_worker.py` | 12 |
| 总结 Worker 入口 | `workers/digest_worker.py` | 12 |
| 队列操作 | `app/repo/infra.py` 的 `enqueue`/`claim_job`/`finish_job`/`retry_job` | 262（含 runs / usage） |
| 幂等 | `app/repo/infra.py` 的 `start_run`/`finish_run` | 同上 |
| 表定义 | `migrations/001_init.sql` 的 `jobs`、`runs` | —— |
| 任务投递点 | `app/api/items.py`、`app/api/digests.py` | —— |

上一篇：[08 检索与向量](./08-检索与向量.md) · 下一篇：[10 文件处理](./10-文件处理.md)
