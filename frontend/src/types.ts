export interface User {
  id: string
  email: string
  displayName?: string | null
  createdAt: string
}

export interface Span {
  quote: string
  start: number
  end: number
}

export interface Analysis {
  summary: string
  keyPoints: Span[]
  todosExtracted: Span[]
  confidence: number
  model: string
  version: number
  createdAt: string
}

export interface ItemLink {
  itemId: string
  title?: string | null
  relation: string
  score: number
  reason?: string | null
}

export interface Item {
  id: string
  kind: string
  title?: string | null
  bodyMd: string
  rawInput: string
  sourceChannel: string
  sourceUrl?: string | null
  tags: string[]
  capturedAt: string
  updatedAt: string
  analysisStatus: 'pending' | 'running' | 'done' | 'failed' | 'skipped'
  analysisVersion: number
  embeddingStatus: 'pending' | 'ready' | 'partial' | 'failed' | 'skipped'
  userPinned: boolean
  // 文件类记录才有值
  fileName?: string | null
  mimeType?: string | null
  fileSize?: number | null
  fileExt?: string | null
  parseError?: string | null
  collectionId?: string | null
  analysis?: Analysis | null
  links: ItemLink[]
}

/** 资料库：可嵌套的分类（树形） */
export interface Collection {
  id: string
  name: string
  parentId?: string | null
  depth: number
  /** 从根到本节点的名称数组，便于面包屑 */
  path: string[]
  fileCount: number
  hasChildren: boolean
  createdAt: string
}

/** 分类整合（知识综述） */
export interface CollectionSummary {
  exists: boolean
  contentMd: string
  model?: string | null
  createdAt?: string | null
  stale: boolean
  /** 触发整合后的额外字段 */
  coreThemes?: string[]
  srcHash?: string
  fileCount?: number
}

/** 资料库列表里的文件（轻量投影，正文只有 excerpt；全文走 /items/{id}） */
export interface LibraryFile {
  id: string
  title?: string | null
  fileName?: string | null
  mimeType?: string | null
  fileSize?: number | null
  fileExt?: string | null
  parseError?: string | null
  analysisStatus: Item['analysisStatus']
  analysisVersion: number
  /** 入库阶段：queued / extract / analyze / embed / link / done / failed / skipped */
  ingestStage?: IngestStage | null
  ingestProgress?: number | null
  collectionId?: string | null
  capturedAt: string
  updatedAt: string
  excerpt: string
}

export interface LibraryPage {
  items: LibraryFile[]
  total: number
  limit: number
  offset: number
}

/** 入库流水线阶段（与后端 STAGE_LABELS 一一对应） */
export type IngestStage =
  | 'queued'
  | 'extract'
  | 'normalize'
  | 'analyze'
  | 'embed'
  | 'link'
  | 'done'
  | 'failed'
  | 'skipped'

/** 单个文件的导入状态（GET /library/imports 的 items[]） */
export interface ImportTask {
  id: string
  title?: string | null
  fileName?: string | null
  fileExt?: string | null
  fileSize?: number | null
  status: 'queued' | 'running' | 'done' | 'failed' | 'skipped'
  stage: IngestStage
  stageLabel: string
  /** 第几步 / 共几步，以及这步的名字（进度是阶段级的，用它说明"卡在哪"） */
  stepIndex: number
  stepTotal: number
  stepLabel: string
  /** 0-100，阶段权重，不是时间比例 */
  progress: number
  /** 已处理的正文字符数 */
  chars: number
  /** 处理速度（字/秒），样本不足时为 null */
  charsPerSec: number | null
  /** 排队等待时长（毫秒） */
  waitMs: number
  /** 实际处理耗时（毫秒），未开始为 null */
  elapsedMs: number | null
  /** 排队时前面还有几个 */
  queueAhead: number
  attempts: number
  parseError?: string | null
  capturedAt: string
  startedAt?: string | null
  finishedAt?: string | null
  /** 参考剩余秒数（按历史平均速度估），无历史时为 null */
  etaSec?: number | null
}

export interface ImportSummary {
  total: number
  queued: number
  running: number
  done: number
  failed: number
  skipped: number
  active: number
  /** 整体进度（按文件平均的阶段权重） */
  progress: number
  avgCharsPerSec: number | null
  avgLatencyMs: number | null
  oldestWaitSec: number
  /** 有排队但长时间无人处理：多半是 worker 没启动 */
  workerStalled: boolean
}

export interface ImportBoard {
  items: ImportTask[]
  summary: ImportSummary
}

export interface Paged<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface Citation {
  n: number
  chunkId?: string
  itemId?: string
  title?: string | null
  quote?: string | null
  verified?: boolean
}

export interface ChatAttachment {
  id: string
  fileName: string
  mimeType?: string | null
  fileSize?: number | null
  kind: 'doc' | 'image'
  status: 'ready' | 'failed'
  error?: string | null
}

export interface ChatSession {
  id: string
  title: string
  createdAt: string
  updatedAt: string
  messageCount: number
}

/** 问答中生成并保存到资料库的文件（说明文档 / 思维导图等） */
export interface ChatArtifact {
  itemId: string
  kind: string
  kindLabel: string
  title: string
  fileName: string
  fileExt: string
  fileSize: number
  collectionId?: string | null
  collectionName?: string | null
  sourceIds?: string[]
  sourceTitles?: string[]
  preview?: string
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  citations: Citation[]
  attachments?: ChatAttachment[]
  artifacts?: ChatArtifact[]
  streaming?: boolean
  status?: 'streaming' | 'completed' | 'stopped' | 'interrupted' | 'failed'
  error?: string
  /** 仅用于恢复输入，不自动重放可能产生副作用的请求。 */
  request?: { query: string; attachments: ChatAttachment[]; collectionIds: string[] }
  mayHaveSideEffects?: boolean
  stage?: string
  tokens?: { in: number; out: number }
  /** 本次问答限定的知识分类 id 列表（null=不限） */
  scope?: string[] | null
}

export interface Todo {
  id: string
  text: string
  status: 'open' | 'done' | 'dropped'
  dueDate?: string | null
  priority: number
  sourceItemId?: string | null
  createdAt: string
  doneAt?: string | null
}

export interface TodoGroup {
  bucket: string
  label: string
  todos: Todo[]
}

export interface ActionItem {
  text: string
  reason: string
  evidenceItemIds: string[]
}

export interface DigestActionState {
  index: number
  todoId: string
  adoptedAt?: string | null
  /** null 表示关联待办已被删除 */
  todoStatus?: Todo['status'] | null
  todoText?: string | null
}

export interface DigestEvidence {
  itemId: string
  title: string
  kind?: string | null
  quote?: string | null
  missing?: boolean
}

export interface Digest {
  id: string
  kind: string
  periodStart: string
  periodEnd: string
  contentMd: string
  stats: Record<string, any>
  actionItems: ActionItem[]
  adoptedActions?: DigestActionState[]
  evidence?: DigestEvidence[]
  stale: boolean
  model?: string | null
  createdAt: string
}

/** 首页一屏数据（GET /overview，纯聚合读） */
export interface Overview {
  recordsTotal: number
  recordsWeek: number
  /** 文字记录数（排除文件），用于笔记页徽记与首页统计 */
  notesTotal: number
  notesWeek: number
  filesTotal: number
  filesPending: number
  todosOpen: number
  todosDue: number
  recent: {
    id: string
    kind: string
    title?: string | null
    analysisStatus: Item['analysisStatus']
    capturedAt: string
  }[]
  latestDigest: {
    id: string
    kind: string
    periodStart: string
    periodEnd: string
    excerpt: string
    createdAt: string
  } | null
}

export interface UsageRow {
  day: string
  path: string
  model: string
  tokensIn: number
  tokensOut: number
  cachedTokens: number
  calls: number
}

export interface UsageSummary {
  month: string
  totalIn: number
  totalOut: number
  totalCached: number
  quota: number
  byPath: UsageRow[]
}
