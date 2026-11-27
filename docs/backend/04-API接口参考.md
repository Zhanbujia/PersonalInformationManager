# 04 · API 接口参考

> 全部接口都在 `/api` 前缀下。开发时可直接打开 `http://127.0.0.1:8000/api/docs`（Swagger）试调用。
> 本文按模块列出：路径、参数、返回、错误、以及**容易踩的细节**。

---

## 一、通用约定

### 1.1 鉴权

除了 `POST /api/auth/register`、`POST /api/auth/login`、`GET /api/health`，**所有接口都需要**：

```
Authorization: Bearer <accessToken>
```

token 由登录/注册返回，HS256 签名，默认有效期 168 小时。

身份只从 token 的 `sub` 取。请求体里的任何 `userId` 都会被忽略——这是刻意的，防止越权。

### 1.2 命名

| 位置 | 风格 | 例子 |
|---|---|---|
| 请求体 JSON | camelCase（也接受 snake_case，`populate_by_name=True`） | `{"bodyMd": "..."}` 或 `{"body_md": "..."}` |
| 返回 JSON | **一律 camelCase** | `analysisStatus`、`fileSize` |
| 数据库字段 | snake_case | `analysis_status` |

转换是显式的（`api/items.py` 的 `_to_item_out()` 或 Pydantic 的 `alias_generator`），不靠魔法。

### 1.3 时间

所有时间是 ISO 8601 带时区，例如：

```
"2026-10-22T10:30:00+08:00"
```

纯日期字段（`dueDate`、`periodStart`）是 `YYYY-MM-DD`。

### 1.4 错误结构

```json
{
  "code": "not_found",
  "message": "记录不存在或已删除",
  "detail": { "duplicateOf": "已有记录的id" }
}
```

| HTTP | code | 常见场景 |
|---|---|---|
| 400 | `invalid_input` | 参数不合法、文件类型不支持、分类层级过深 |
| 401 | `unauthenticated` | 没 token / 过期 / 格式不对 |
| 403 | `forbidden` | 有身份但无权限 |
| 404 | `not_found` | 记录/分类/会话/任务不存在（含"别人的资源"） |
| 409 | `duplicate_content` | 内容或文件重复（`detail.duplicateOf` 指向已有记录） |
| 422 | ——（FastAPI 默认） | 字段类型/必填校验失败 |
| 429 | `quota_exceeded` | 当日 token 额度用尽 |
| 503 | `model_unavailable` | 模型调用失败（SSE 里以 `error` 事件出现） |
| 504 | `budget_exhausted` | 预算/轮次耗尽 |

**前端只该认 `code`，不要解析 `message`**——文案可以随时改。

### 1.5 分页

列表接口统一返回：

```json
{ "items": [...], "total": 128, "limit": 30, "offset": 0 }
```

`total` 是**过滤后的总数**（不是本页条数），用于"加载更多"判断。

---

## 二、认证 `/api/auth`

### 2.1 注册

```http
POST /api/auth/register
Content-Type: application/json

{
  "email": "me@example.com",
  "password": "至少8位",
  "displayName": "可选，最多40字"
}
```

**201** 返回：

```json
{
  "accessToken": "eyJhbGciOi...",
  "tokenType": "bearer",
  "expiresIn": 604800,
  "user": { "id": "...", "email": "me@example.com", "displayName": "可选", "createdAt": "..." }
}
```

细节：

- `email` 有正则校验（`^[^@\s]+@[^@\s]+\.[^@\s]+$`），大小写不敏感唯一（`lower(email)` 索引）；
- `password` 最短 8 位（由 `MIN_PASSWORD_LENGTH` 控制，schema 里也写了 `min_length=8`，两处都要改才生效）；
- 重复邮箱会返回 400 `invalid_input`（"邮箱已被注册"），不是 409。

### 2.2 登录

```http
POST /api/auth/login

{ "email": "me@example.com", "password": "..." }
```

**200** 返回同注册结构。

失败统一返回 401 `unauthenticated`（"邮箱或密码不正确"）——**不区分"用户不存在"和"密码错"**，避免被用来枚举账号。

### 2.3 当前用户

```http
GET /api/auth/me
Authorization: Bearer <token>
```

**200**：

```json
{ "id": "...", "email": "...", "displayName": "...", "createdAt": "..." }
```

前端刷新页面时用它恢复登录态（`stores/auth.ts` 的 `bootstrap()`）。

---

## 三、记录 `/api/items`

### 3.1 新建记录

```http
POST /api/items

{
  "rawInput": "今天读到一个观点：……",
  "kind": "note",
  "sourceChannel": "web",
  "sourceUrl": null,
  "title": null
}
```

| 字段 | 必填 | 约束 | 说明 |
|---|---|---|---|
| `rawInput` | ✅ | 1~50000 字 | 用户原始输入，**永不修改** |
| `kind` | | `note`/`idea`/`link`/`file`/`todo`，默认 `note` | 模型分析后可能改写（除非 `userPinned`） |
| `sourceChannel` | | 默认 `web`，≤32 字 | 来源渠道 |
| `sourceUrl` | | ≤2048 字 | 不填时会从正文里自动提取第一个 URL |
| `title` | | ≤200 字 | 不填时由模型生成 |

**201**：

```json
{ "id": "uuid", "analysisStatus": "pending", "capturedAt": "2026-10-22T10:30:00+08:00" }
```

**409** 内容重复：

```json
{ "code": "duplicate_content", "message": "这条内容之前已经记过了", "detail": { "duplicateOf": "已有记录的uuid" } }
```

细节：

- 这个接口**立刻返回**，不等模型分析（分析在 Worker 里做）；
- 判重键是 `sha256(规范化后的正文)`，所以"只差行尾空格"也会被判重；
- 与任务投递在**同一个事务**里，不会出现"存了但永远不分析"。

### 3.2 上传文件

```http
POST /api/items/upload
Content-Type: multipart/form-data

file=<二进制>
title=可选标题
collectionId=可选分类id
```

**201** 返回同新建。

| 约束 | 值 |
|---|---|
| 大小上限 | `MAX_UPLOAD_MB`（默认 100） |
| 支持扩展名 | `.pdf .docx .xlsx .pptx .txt .md .markdown .csv .tsv .json .log .yaml .yml .html .htm .xml` |
| 判重 | **文件字节 sha256**（同一文件换个名字传也算重复） |
| 空文件 | 400 `invalid_input`（"文件是空的"） |

细节：

- 落盘文件名是 `{userId}/{uuid}.{ext}`，**不用原始文件名**（避免 `../`、重名、非法字符）；
- 任何失败都会删掉刚写的半成品文件，不留孤儿；
- 文件记录的 `kind` 固定为 `file`，模型不能改成 `note`/`idea`（它是"带可下载原文件"的身份标记）。

### 3.3 下载原文件

```http
GET /api/items/{item_id}/file
```

返回文件流，`Content-Disposition` 里带原始文件名。

| 情况 | 返回 |
|---|---|
| 记录不是文件类型 | 404 `not_found`（"该记录没有关联文件"） |
| 存储键异常（含 `../`） | 404（"文件路径异常"） |
| 磁盘上文件不在了 | 404（"文件已丢失"） |

前端不能用 `window.open` 直接开（带不上 `Authorization` 头），所以 `api/client.ts` 里是 fetch 成 blob 再触发下载。

### 3.4 列表

```http
GET /api/items?limit=30&offset=0&kind=note&tag=读书&q=观点&status=done
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `limit` | 30 | 1~100 |
| `offset` | 0 | ≥0 |
| `kind` | 无 | 按类型过滤 |
| `tag` | 无 | 按标签过滤（`tag = any(tags)`） |
| `q` | 无 | 关键词。走 `search_text` 全文索引 + `body_md ilike` 兜底 |
| `status` | 无 | 按 `analysis_status` 过滤 |

**200**：`Page<ItemOut>`

```json
{
  "items": [
    {
      "id": "...", "kind": "note", "title": "标题", "bodyMd": "...", "rawInput": "...",
      "sourceChannel": "web", "sourceUrl": null, "tags": ["读书","认知"],
      "capturedAt": "...", "updatedAt": "...",
      "analysisStatus": "done", "analysisVersion": 2, "embeddingStatus": "ready",
      "userPinned": false,
      "fileName": null, "mimeType": null, "fileSize": null, "fileExt": null,
      "parseError": null, "collectionId": null,
      "analysis": {
        "summary": "一句话摘要",
        "keyPoints": [{ "quote": "原文片段", "start": 12, "end": 30 }],
        "todosExtracted": [],
        "confidence": 0.86, "model": "deepseek-chat", "version": 2, "createdAt": "..."
      },
      "links": [{ "itemId": "...", "title": "...", "relation": "similar", "score": 0.81, "reason": null }]
    }
  ],
  "total": 128, "limit": 30, "offset": 0
}
```

⚠️ 列表接口的 `analysis` 和 `links` **不填充**（列表只返回主表字段，`_to_item_out` 里 `analysis` 为 `None`、`links` 为 `[]`）。要看摘要和关联请调详情接口。

> 这是刻意的性能取舍：列表 30 条如果每条都 join 分析表和关联表，响应会慢 3~5 倍。

### 3.5 详情

```http
GET /api/items/{item_id}
```

返回单个 `ItemOut`，这里的 `analysis` 和 `links` 是填充好的。

**关键行为**：如果正文改过但还没重新分析，`analysis` 返回 `null`——因为 `latest_analysis` 会按 `source_hash = body_hash` 过滤，旧摘要不会冒充最新结果。

用户会看到"分析结果待更新"，而不是一段和正文对不上的旧摘要。

### 3.6 修改

```http
PATCH /api/items/{item_id}

{ "title": "新标题" }                    // 只改标题
{ "tags": ["a","b"] }                    // 只改标签
{ "kind": "idea" }                       // 只改类型
{ "bodyMd": "改过的正文" }                // 改正文（会触发重新分析）
```

**200** 返回更新后的 `ItemOut`。

四种字段的行为差异：

| 字段 | 副作用 |
|---|---|
| `title` | 置 `userPinned=true`，模型不再覆盖标题 |
| `kind` | 置 `userPinned=true`，模型不再覆盖类型 |
| `tags` | 置 `userPinned=true`，模型不再覆盖标签 |
| `bodyMd` | 更新 `body_hash`/`content_hash`/`search_text`，**清除旧出链，投递新的 ingest 任务**，`analysis_status` 回 `pending` |

**`bodyMd` 是最重的一个**：它会重建摘要、检索切片和关联。前端在保存前应明确提示用户（`Library.vue` 里的文案是"保存并重新分析"）。

注意：如果传入的 `bodyMd` 与当前正文**完全相同**，不会触发重新分析（避免无意义的模型调用）。

### 3.7 删除（软删除）

```http
DELETE /api/items/{item_id}
```

**204** 无返回体。

删除是软删除：`deleted_at` 置为当前时间。所有查询带 `deleted_at is null`，所以用户视角就是删了。

**没有恢复接口**——需要手工改库：

```sql
update items set deleted_at = null where id = '...';
```

### 3.8 分析状态

```http
GET /api/items/{item_id}/status
```

**200**：

```json
{ "id": "...", "analysisStatus": "done", "analysisVersion": 2, "errorCode": null }
```

前端用它做增量轮询：只查"还在 pending/running"的那几条，避免整页刷新闪烁（`stores/items.ts` 的 `pollPending()`）。

### 3.9 重新分析

```http
POST /api/items/{item_id}/reanalyze
```

**202**：

```json
{ "id": "...", "analysisStatus": "pending", "analysisVersion": 2, "errorCode": null }
```

用于"分析失败"后重试，或改了 `CHUNK_SIZE` 后让老记录按新参数重切。

它做两件事：把 `analysis_status` 置 `pending`，投递一个 `ingest` 任务。

---

## 四、资料库 `/api/library`

资料库只认 `kind='file'` 的记录。分类是树（最多 4 层）。

### 4.1 分类树

```http
GET /api/library/collections
```

**200**：

```json
{
  "collections": [
    {
      "id": "...", "name": "Agent", "parentId": null, "depth": 0,
      "path": ["Agent"], "fileCount": 3, "hasChildren": true,
      "createdAt": "..."
    },
    {
      "id": "...", "name": "概念与全景", "parentId": "上一层的id", "depth": 1,
      "path": ["Agent", "概念与全景"], "fileCount": 8, "hasChildren": false,
      "createdAt": "..."
    }
  ],
  "uncategorized": 4,
  "total": 15
}
```

细节：

- 返回的是**扁平列表**（前端自行组装树），`depth` 和 `path` 已算好；
- `fileCount` 只算**本层直接文件**，不含子孙；
- `uncategorized` 是"没有分类的文件数"；
- `total` = 各分类 `fileCount` 之和 + `uncategorized`。

排序是 `depth asc, name asc`，所以父节点一定出现在子节点之前。

### 4.2 新建分类

```http
POST /api/library/collections

{ "name": "前端", "parentId": null }
```

**201**：

```json
{ "id": "...", "name": "前端", "parentId": null, "fileCount": 0, "createdAt": "..." }
```

| 情况 | 返回 |
|---|---|
| 同父下重名 | 409 `duplicate_content`（"同分类下已存在同名文件夹"） |
| 父分类不存在 | 400（"父分类不存在"） |
| 超过 4 层 | 400（"分类层级过深，最多 4 层"） |

重名判断是**大小写不敏感**的（唯一索引建在 `lower(name)` 上）。

### 4.3 重命名

```http
PATCH /api/library/collections/{id}

{ "name": "新名字" }
```

**200**：`{ "id", "name", "createdAt" }`

重名检查在这里是**全库级**（`where lower(name)=lower(%s) and id<>%s`，没有按父分类限定），比数据库的唯一约束更严格。

> 这是一个已知的小不一致：不同分支下理论上可以有同名分类，但重命名接口会拒绝。建新分类时是允许的。若要统一，把这条 SQL 加上 `and coalesce(parent_id, 零值) = ...` 即可。

### 4.4 删除分类

```http
DELETE /api/library/collections/{id}
```

**204** 无返回体。

| 情况 | 返回 |
|---|---|
| 不存在 | 404 `not_found` |
| 有子分类 | 400 `invalid_input`（"该分类下还有子分类，请先处理子分类再删除"） |
| 正常删除 | 204。该分类下的文件被挪回"未分类"（`collection_id = null`） |

**不会删文件**，只解除归属。这是刻意的：删文件夹是"整理动作"，删文件应该单独确认。

### 4.5 文件列表

```http
GET /api/library/files?collectionId=<uuid>&q=pdf&ext=pdf&limit=60&offset=0
GET /api/library/files?uncategorized=true
```

| 参数 | 说明 |
|---|---|
| `collectionId` | 只看某分类（**不含子孙**） |
| `uncategorized` | `true` 时只看未分类（优先级高于 `collectionId`） |
| `q` | 匹配标题/文件名/正文，`ilike` 模糊 |
| `ext` | 按扩展名过滤，`.pdf` 和 `pdf` 都行 |
| `limit` / `offset` | 默认 60，上限 200 |

**200**：`{ "items": [...], "total", "limit", "offset" }`，每项是**轻量投影**：

```json
{
  "id": "...", "title": "...", "fileName": "...", "mimeType": "application/pdf",
  "fileSize": 123456, "fileExt": ".pdf", "parseError": null,
  "analysisStatus": "done", "analysisVersion": 2, "collectionId": "...",
  "capturedAt": "...", "updatedAt": "...",
  "excerpt": "正文前 240 字……"
}
```

`excerpt` 只有 240 字——列表不拉全文，看全文请调 `GET /api/items/{id}`。

### 4.6 读取整合综述

```http
GET /api/library/collections/{id}/summary
```

**200**（有缓存）：

```json
{
  "exists": true,
  "contentMd": "## 核心主题\n\n...",
  "model": "deepseek-chat",
  "createdAt": "...",
  "stale": false
}
```

**200**（无缓存）：

```json
{ "exists": false, "contentMd": "", "stale": false }
```

`stale=true` 表示"底层文件已变动，这份综述可能过时"。判断依据是 `src_hash` 与当前文件集合指纹不一致（指纹包含文件 id、`body_hash`、`analysis_version`）。

### 4.7 生成 / 刷新整合综述

```http
POST /api/library/collections/{id}/consolidate
```

**同步接口**（会调一次强档模型，通常 10~40 秒）。**200**：

```json
{
  "contentMd": "## 核心主题\n\n...",
  "coreThemes": ["主题一", "主题二"],
  "model": "deepseek-chat",
  "srcHash": "...",
  "fileCount": 8,
  "stale": false,
  "createdAt": "..."
}
```

行为：

- 范围是**该分类 + 全部子孙分类**下的文件；
- 每个文件取 400 字摘录 + 已有摘要，最多 300 份；
- 分类下没有文件时**不调模型**，直接返回一段"先传几份资料再来整合"的占位内容；
- 结果覆盖式保存（同一分类只有一份综述）；
- 记录用量到 `usage_ledger`（`path='consolidate'`）。

⚠️ 同步接口意味着 HTTP 连接要挂几十秒。前端应显示 loading 并允许用户离开（请求不会中止，但结果会落库）。

### 4.8 移动文件

```http
PATCH /api/library/files/{item_id}

{ "collectionId": "目标分类id" }   // 移到某分类
{ "collectionId": null }           // 挪回未分类
```

**200**：`{ "ok": true }`

| 情况 | 返回 |
|---|---|
| 目标分类不存在 | 400（"文件夹不存在"） |
| 记录不存在/不是文件 | 404（"文件不存在"） |

---

## 五、检索 `/api/search`

```http
GET /api/search?q=注意力机制&k=8&kind=note
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `q` | 必填 | 1~300 字 |
| `k` | 8 | 1~30 |
| `kind` | 无 | 按类型过滤 |

**200**：

```json
{
  "hits": [
    {
      "chunkId": "...", "itemId": "...", "title": "标题",
      "text": "命中的切片原文",
      "vecScore": 0.82, "kwScore": 0.41, "rrfScore": 0.032,
      "capturedAt": "..."
    }
  ],
  "tookMs": 37,
  "degraded": false
}
```

`degraded=true` 表示"查询向量化失败，本次是纯关键词检索"。

**和 `/items?q=` 的区别**（这是最容易混的一对）：

| | `/items?q=` | `/search?q=` |
|---|---|---|
| 搜什么 | 整篇（`items.search_text`） | 切片（`chunks.search_text` + 向量） |
| 返回什么 | 记录列表 | 命中片段（带上下文） |
| 用在哪 | 列表页筛选 | "我记得说过类似的话"这种模糊定位 |
| 有语义吗 | ❌ 纯全文 | ✅ 向量 + 全文 RRF 融合 |

---

## 六、问答 `/api/ask` 与 `/api/sessions`

### 6.1 上传问答附件

```http
POST /api/ask/attachments
Content-Type: multipart/form-data

file=<二进制>
```

**200**：

```json
{
  "id": "...", "fileName": "报告.pdf", "mimeType": "application/pdf",
  "fileSize": 234567, "kind": "doc", "status": "ready",
  "error": null, "textLength": 12345
}
```

| `kind` | 判定 | 处理 |
|---|---|---|
| `doc` | 除图片外的支持类型 | **上传时同步抽文本**存 `extracted_text` |
| `image` | `.png .jpg .jpeg .webp .gif` | 不抽文本，提问时转 base64 走多模态 |

`status` 为 `failed` 时 `error` 有原因（如"未提取到文字（可能是扫描件或空文件）"）。失败的附件仍可提交，但内容不会进入 prompt。

### 6.2 取附件原文件

```http
GET /api/ask/attachments/{attachment_id}
```

返回文件流（图片预览 / 文档下载）。

### 6.3 提问（SSE 流式）

```http
POST /api/ask
Content-Type: application/json
Accept: text/event-stream

{
  "query": "我之前记过的关于注意力机制的内容有哪些？",
  "sessionId": "可选，不传则新建会话",
  "clientTurnId": "可选，幂等用",
  "attachmentIds": ["可选，附件id"],
  "collectionIds": ["可选，限定检索的分类id"]
}
```

| 字段 | 说明 |
|---|---|
| `query` | 1~2000 字。为空但有附件时自动变成"请结合附件回答。" |
| `sessionId` | 传了就续接该会话的历史（最近 4 轮） |
| `clientTurnId` | 同一次提问重试时传同一个值，`runs` 幂等键用它 |
| `attachmentIds` | 文档正文拼进 prompt；图片以 base64 随消息发送 |
| `collectionIds` | 后端会展开为"自身 + 全部子孙"，检索只在这个范围内 |

**响应是 `text/event-stream`**，不是 JSON。事件序列：

```
event: meta
data: {"turnId":"...","sessionId":"..."}

event: status
data: {"stage":"retrieving"}

event: status
data: {"stage":"reading"}          ← 开始调工具时

event: status
data: {"stage":"answering"}        ← 第一个 token 前

event: token
data: {"t":"你"}

event: token
data: {"t":"之前"}

...

event: citation
data: {"n":1,"chunkId":"...","itemId":"...","title":"...","quote":"...","verified":true}

event: done
data: {"citations":[...],"tokens":{"in":3200,"out":180},"truncated":false,"rounds":2}
```

| 事件 | 时机 | 前端怎么用 |
|---|---|---|
| `meta` | 立刻 | 记录 `sessionId`（新会话时后续请求要带上）、清空待发送附件 |
| `status` | 阶段变化 | 显示"正在检索/正在阅读/正在回答" |
| `token` | 每个增量 | **追加**到消息内容（这是"逐字出现"的来源） |
| `citation` | 答案结束后逐条 | 渲染角标；可提前展示 |
| `done` | 最后 | **用 `citations` 覆盖**之前累积的（防止重复），记录 token 用量 |
| `error` | 出错时 | `{"code":"model_unavailable","message":"...","recoverable":true}` |

细节：

- **不能用 `EventSource`**：它只能 GET、不能带 header、不能带 body。必须用 `fetch` + `ReadableStream` 手动解析（`api/sse.ts`）；
- 帧之间用**空行**分隔；`data:` 里是 JSON（换行已被转义）；
- 响应头带 `X-Accel-Buffering: no`，让 nginx 不缓冲；
- 客户端断开（关页面）会中止本轮，本轮只读（除非模型调了 `create_todo`），无副作用；
- `truncated=true` 表示因预算/轮次/打转被提前收尾，`done` 里没有说明原因，详情在日志。

**额度不足**时不是 SSE，而是普通的 **429**：

```json
{ "code": "quota_exceeded", "message": "今天的问答额度已用完，明天再来" }
```

所以前端要先判断 `res.ok`，再判断 `content-type`。

### 6.4 会话列表

```http
GET /api/sessions
```

**200**：

```json
{
  "sessions": [
    { "id": "...", "title": "关于注意力机制", "createdAt": "...", "updatedAt": "...", "messageCount": 6 }
  ]
}
```

按 `updated_at desc` 排序，最多 50 条。

### 6.5 重命名会话

```http
PATCH /api/sessions/{id}

{ "title": "新标题" }
```

**200**：`{ "id", "title" }`。空标题返回 400。

### 6.6 删除会话

```http
DELETE /api/sessions/{id}
```

**204**。级联删除该会话的所有消息（`on delete cascade`）。

### 6.7 会话消息

```http
GET /api/sessions/{id}/messages
```

**200**：

```json
{
  "session": { "id": "...", "title": "...", "createdAt": "...", "updatedAt": "..." },
  "messages": [
    {
      "id": "...", "role": "user", "content": "问题",
      "citations": [], "attachments": [], "model": null, "createdAt": "..."
    },
    {
      "id": "...", "role": "assistant", "content": "答案……",
      "citations": [{ "n": 1, "chunkId": "...", "itemId": "...", "title": "...", "quote": "..." }],
      "attachments": [], "model": "deepseek-chat", "createdAt": "..."
    }
  ]
}
```

按时间升序，最多 100 条。`citations` 和 `attachments` 是**当时快照**，即使原记录后来被删，历史消息仍能显示。

---

## 七、待办 `/api/todos`

### 7.1 列表

```http
GET /api/todos?status=open&due_before=2026-10-31
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `status` | `open` | `open` / `done` / `dropped`；传空字符串表示全部 |
| `due_before` | 无 | 只看该日期（含）之前到期的 |

**200**：`TodoOut[]`

```json
[
  { "id": "...", "text": "改完第三章", "status": "open", "dueDate": "2026-10-25",
    "priority": 2, "sourceItemId": "...", "createdAt": "...", "doneAt": null }
]
```

### 7.2 新建

```http
POST /api/todos

{
  "text": "改完第三章",
  "dueDate": "2026-10-25",
  "priority": 2,
  "sourceItemId": "可选，来自哪条记录",
  "clientId": "前端生成的uuid"
}
```

**201** 返回 `TodoOut`。

`clientId` 是**幂等键**：同一个 `clientId` 重复提交只会有一条（`unique(user_id, client_id)`）。这不是靠前端防抖，而是数据库约束。

### 7.3 修改

```http
PATCH /api/todos/{id}

{ "status": "done" }
{ "text": "改后的内容", "dueDate": "2026-11-01", "priority": 1 }
```

**200** 返回 `TodoOut`。状态改成 `done` 时自动写 `done_at`。

### 7.4 分组

```http
GET /api/todos/grouped
```

**200**：

```json
[
  { "bucket": "today",   "label": "今天",     "todos": [...] },
  { "bucket": "week",    "label": "本周",     "todos": [...] },
  { "bucket": "later",   "label": "以后",     "todos": [...] },
  { "bucket": "someday", "label": "没有期限", "todos": [...] }
]
```

分组边界由 SQL 的 `current_date` 决定。数据库时区设为 `Asia/Shanghai`，所以就是北京时间。

**固定返回四个 bucket**（没有待办时 `todos` 是空数组），前端不用判断缺失。

---

## 八、阶段总结 `/api/digests`

### 8.1 创建（异步）

```http
POST /api/digests

{ "kind": "weekly", "periodStart": "2026-10-14", "periodEnd": "2026-10-20" }
```

| 字段 | 说明 |
|---|---|
| `kind` | `weekly` / `monthly` / `adhoc` / `todo_review` |
| `periodStart` / `periodEnd` | 不传则按 kind 自动算（`default_period`） |

`kind=todo_review` 会被拒绝（400）：待办整理用 `GET /todos/grouped`，不需要生成总结。

**202**：

```json
{ "jobId": 123, "digestId": null, "estimatedSeconds": 45 }
```

### 8.2 轮询任务

```http
GET /api/digests/jobs/{job_id}
```

**200**：

```json
{ "jobId": 123, "kind": "digest", "status": "running", "digestId": null, "error": null }
```

`status` 三态：`running` / `done` / `failed`。

| 情况 | 返回 |
|---|---|
| 任务不存在 | 404 |
| **不是自己的任务** | 404（不区分"不存在"和"无权限"） |

这个接口用的是 `worker_db` 连接池（`pim_worker` 角色），因为 `jobs` 表对应用角色不开放读权限。它只暴露 `status` / `digestId` / `error`，**不返回 `payload`**（那里面有别人的任务参数）。

⚠️ 已知限制：`result` 为空时（任务还没跑完）无法判断归属，此时任何已登录用户都能看到 `status`。因为 `digestId` 为 null 时不泄漏内容，风险有限；彻底修复需要给 `jobs` 加 `user_id` 列。

### 8.3 读取

```http
GET /api/digests/{digest_id}
```

**200**：`DigestOut`

```json
{
  "id": "...", "kind": "weekly",
  "periodStart": "2026-10-14", "periodEnd": "2026-10-20",
  "contentMd": "## 这周你做了什么\n\n...",
  "stats": { "records": 23, "files": 4, "todosDone": 7, "topTags": ["Agent","检索"] },
  "actionItems": [
    { "text": "把 Agent 那篇读完", "reason": "你这周三次提到它但都没推进", "evidenceItemIds": ["..."] }
  ],
  "stale": false, "model": "deepseek-chat", "createdAt": "..."
}
```

`stale=true` 表示"引用的记录后来更新过，结论可能过时"。

### 8.4 列表

```http
GET /api/digests?limit=20
```

**200**：`DigestOut[]`（每条都带完整正文，所以 limit 上限 100）。

> 实现细节：列表是先查 id 再逐条 `get_digest`，N+1 次查询。当前数据量（几十份）没问题，量大了要改成批量查。

### 8.5 默认时间范围预览

```http
GET /api/digests/range/preview?kind=weekly
```

**200**：`{ "periodStart": "2026-10-14", "periodEnd": "2026-10-20" }`

给前端算默认范围用，避免前后端各写一套日期逻辑（容易不一致）。

---

## 九、概览与用量

### 9.1 首页一屏数据

```http
GET /api/overview
```

**200**：

```json
{
  "recordsTotal": 128, "recordsWeek": 12,
  "filesTotal": 34, "filesPending": 2,
  "todosOpen": 9, "todosDue": 3,
  "recent": [
    { "id": "...", "kind": "file", "title": "Agent 设计.pdf", "analysisStatus": "done", "capturedAt": "..." }
  ],
  "latestDigest": {
    "id": "...", "kind": "weekly", "periodStart": "...", "periodEnd": "...",
    "excerpt": "前 200 字……", "createdAt": "..."
  }
}
```

纯聚合读，**不触发任何模型调用**。`latestDigest` 没有时为 `null`。

### 9.2 用量

```http
GET /api/stats/usage?month=2026-10
```

**200**：

```json
{
  "month": "2026-10",
  "totalIn": 1234567, "totalOut": 234567, "totalCached": 89012,
  "quota": 300000,
  "byPath": [
    { "day": "2026-10-22", "path": "qa", "model": "deepseek-chat",
      "tokensIn": 3200, "tokensOut": 180, "cachedTokens": 0, "calls": 3 }
  ]
}
```

`quota` 是**每日**额度（`DAILY_TOKEN_QUOTA`），而 `totalIn/totalOut` 是**整月**累计——两者口径不同，前端展示时要说清楚，别让用户以为"月度额度 30 万"。

### 9.3 健康检查

```http
GET /api/health
```

**200**：

```json
{ "status": "ok", "db": true, "version": "0.1.0" }
```

`db=false` 时 `status` 是 `degraded`，但仍返回 200——健康检查的语义是"服务是否活着"，不是"依赖是否都健康"。

---

## 十、接口总表

| 方法 | 路径 | 说明 | 需鉴权 |
|---|---|---|---|
| POST | `/api/auth/register` | 注册 | ❌ |
| POST | `/api/auth/login` | 登录 | ❌ |
| GET | `/api/auth/me` | 当前用户 | ✅ |
| POST | `/api/items` | 新建记录 | ✅ |
| POST | `/api/items/upload` | 上传文件 | ✅ |
| GET | `/api/items` | 记录列表 | ✅ |
| GET | `/api/items/{id}` | 记录详情 | ✅ |
| PATCH | `/api/items/{id}` | 修改记录 | ✅ |
| DELETE | `/api/items/{id}` | 软删除 | ✅ |
| GET | `/api/items/{id}/status` | 分析状态 | ✅ |
| POST | `/api/items/{id}/reanalyze` | 重新分析 | ✅ |
| GET | `/api/items/{id}/file` | 下载原文件 | ✅ |
| GET | `/api/library/collections` | 分类树 | ✅ |
| POST | `/api/library/collections` | 新建分类 | ✅ |
| PATCH | `/api/library/collections/{id}` | 重命名分类 | ✅ |
| DELETE | `/api/library/collections/{id}` | 删除分类 | ✅ |
| GET | `/api/library/files` | 文件列表 | ✅ |
| PATCH | `/api/library/files/{id}` | 移动文件 | ✅ |
| GET | `/api/library/collections/{id}/summary` | 读整合综述 | ✅ |
| POST | `/api/library/collections/{id}/consolidate` | 生成整合综述 | ✅ |
| GET | `/api/search` | 片段检索 | ✅ |
| POST | `/api/ask/attachments` | 上传问答附件 | ✅ |
| GET | `/api/ask/attachments/{id}` | 取附件文件 | ✅ |
| POST | `/api/ask` | 提问（SSE） | ✅ |
| GET | `/api/sessions` | 会话列表 | ✅ |
| PATCH | `/api/sessions/{id}` | 重命名会话 | ✅ |
| DELETE | `/api/sessions/{id}` | 删除会话 | ✅ |
| GET | `/api/sessions/{id}/messages` | 会话消息 | ✅ |
| GET | `/api/todos` | 待办列表 | ✅ |
| POST | `/api/todos` | 新建待办 | ✅ |
| PATCH | `/api/todos/{id}` | 修改待办 | ✅ |
| GET | `/api/todos/grouped` | 待办分组 | ✅ |
| POST | `/api/digests` | 创建总结（异步） | ✅ |
| GET | `/api/digests` | 总结列表 | ✅ |
| GET | `/api/digests/{id}` | 总结详情 | ✅ |
| GET | `/api/digests/jobs/{job_id}` | 任务进度 | ✅ |
| GET | `/api/digests/range/preview` | 默认时间范围 | ✅ |
| GET | `/api/overview` | 首页聚合 | ✅ |
| GET | `/api/stats/usage` | 用量 | ✅ |
| GET | `/api/health` | 健康检查 | ❌ |

---

## 十一、调用示例

### 11.1 curl

```bash
# 登录拿 token
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"me@example.com","password":"12345678"}' | jq -r .accessToken)

# 记一条
curl -X POST http://127.0.0.1:8000/api/items \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"rawInput":"测试一条记录","kind":"note"}'

# 看状态
curl http://127.0.0.1:8000/api/items/<id>/status -H "Authorization: Bearer $TOKEN"

# 检索
curl "http://127.0.0.1:8000/api/search?q=测试&k=5" -H "Authorization: Bearer $TOKEN"

# 流式问答（-N 关闭 curl 的缓冲）
curl -N -X POST http://127.0.0.1:8000/api/ask \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"我刚记了什么？"}'
```

### 11.2 前端（fetch + SSE）

```ts
// 普通请求
const res = await fetch('/api/items?limit=30', {
  headers: { Authorization: `Bearer ${token}` },
})
const page = await res.json()

// 流式问答：不能用 EventSource
const res = await fetch('/api/ask', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
  body: JSON.stringify({ query }),
  signal,   // AbortController，用于"停止生成"
})
const reader = res.body!.getReader()
// 然后按 '\n\n' 切帧，逐帧解析 event: / data:
```

完整的解析实现见 `frontend/src/api/sse.ts`（89 行，含"半帧缓存"处理）。

---

## 十二、这篇文档对应的代码位置

| 模块 | 文件 |
|---|---|
| 认证 | `app/api/auth.py` |
| 记录 | `app/api/items.py` |
| 资料库 | `app/api/library.py` |
| 检索 | `app/api/search.py` |
| 问答 | `app/api/ask.py` |
| 待办 | `app/api/todos.py` |
| 总结 | `app/api/digests.py` |
| 概览与用量 | `app/api/stats.py` |
| 出入参模型 | `app/schemas/models.py` |
| 错误定义 | `app/errors.py` |

上一篇：[03 数据库与迁移](./03-数据库与迁移.md) · 下一篇：[05 数据访问层](./05-数据访问层.md)
