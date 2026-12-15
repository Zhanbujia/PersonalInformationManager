/**
 * 笔记接口。
 *
 * 与 `items`（备忘录）完全分开：笔记不参与「问一句」，也不走入库流水线，
 * 所以这里的请求都是普通 JSON，没有任务轮询。
 */

import { http } from './client'

export interface Notebook {
  id: string
  name: string
  parentId: string | null
  sortOrder: number
  noteCount: number
  hasChildren: boolean
  createdAt: string
  updatedAt: string
}

export interface NoteSummary {
  id: string
  notebookId: string | null
  title: string
  excerpt: string
  wordCount: number
  tags: string[]
  pinned: boolean
  contentVersion: number
  createdAt: string
  updatedAt: string
}

export interface NoteDetail extends NoteSummary {
  bodyHtml: string
  bodyText: string
}

export interface NoteRevision {
  id: string
  title: string
  excerpt: string
  contentVersion: number
  createdAt: string
}

/** 某一版完整内容（预览与恢复用） */
export interface NoteRevisionDetail extends NoteRevision {
  noteId: string
  bodyHtml: string
  bodyText: string
}

/** 回收站条目：比普通摘要多一个删除时间 */
export interface TrashedNote extends NoteSummary {
  deletedAt: string
}

export interface TagCount {
  tag: string
  count: number
}

/**
 * 上传成功的插图。`path` 是 API 基址内的相对路径，**自带能力串**
 * （`?u=&k=`），前端拼上 `getApiBase()` 就能直接塞进 `<img src>`。
 */
export interface NoteImage {
  id: string
  path: string
  url: string
  fileName: string
  mimeType: string
  byteSize: number
}

export interface Page<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

/** 未分类笔记的筛选：`notebookId` 为空且 `uncategorized` 为真 */
export interface NoteQuery {
  notebookId?: string | null
  uncategorized?: boolean
  pinned?: boolean
  tag?: string
  q?: string
  sort?: 'updated' | 'created'
  limit?: number
  offset?: number
}

/** 左栏计数：一次请求取齐，避免四处 limit=1 的列表查询 */
export interface NoteStats {
  total: number
  pinned: number
  uncategorized: number
  trash: number
}

function query(params: Record<string, string | number | boolean | undefined | null>): string {
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue
    qs.set(k, String(v))
  }
  const s = qs.toString()
  return s ? `?${s}` : ''
}

export const notesApi = {
  listNotebooks: () =>
    http.get<{ notebooks: Notebook[]; total: number }>('/notebooks'),

  createNotebook: (name: string, parentId?: string | null) =>
    http.post<Notebook>('/notebooks', { name, parentId: parentId ?? null }),

  renameNotebook: (id: string, name: string) =>
    http.patch<Notebook>(`/notebooks/${id}`, { name }),

  /**
   * 同级重排：`ids` 是新的完整顺序（含被拖动的那一本）。
   *
   * 服务端只接受「同一个 parentId 下」的 id；有一条对不上就整体回滚，
   * 免得留下半新半旧的 sortOrder。
   */
  reorderNotebooks: (parentId: string | null, ids: string[]) =>
    http.patch<{ ok: boolean; updated: number }>('/notebooks/reorder', { parentId, ids }),

  deleteNotebook: (id: string) => http.del<{ ok: boolean }>(`/notebooks/${id}`),

  listNotes: (q: NoteQuery = {}) =>
    http.get<Page<NoteSummary>>(
      `/notes${query({
        notebookId: q.notebookId ?? undefined,
        uncategorized: q.uncategorized ? true : undefined,
        pinned: q.pinned ? true : undefined,
        tag: q.tag,
        q: q.q,
        sort: q.sort,
        limit: q.limit,
        offset: q.offset,
      })}`,
    ),

  stats: () => http.get<NoteStats>('/notes/stats'),

  listTags: () => http.get<{ items: TagCount[]; total: number }>('/notes/tags'),

  listTrash: (p: { limit?: number; offset?: number } = {}) =>
    http.get<Page<TrashedNote> & { retentionDays: number }>(
      `/notes/trash${query({ limit: p.limit, offset: p.offset })}`,
    ),

  restoreNote: (id: string) => http.post<NoteDetail>(`/notes/${id}/restore`),

  purgeNote: (id: string) => http.del<{ ok: boolean }>(`/notes/${id}/purge`),

  emptyTrash: () => http.del<{ ok: boolean; deleted: number }>('/notes/trash'),

  createNote: (payload: {
    title?: string
    bodyHtml?: string
    notebookId?: string | null
    tags?: string[]
  }) =>
    http.post<NoteDetail>('/notes', {
      title: payload.title ?? '',
      bodyHtml: payload.bodyHtml ?? '',
      notebookId: payload.notebookId ?? null,
      tags: payload.tags ?? [],
    }),

  getNote: (id: string) => http.get<NoteDetail>(`/notes/${id}`),

  updateNote: (
    id: string,
    patch: {
      title?: string
      bodyHtml?: string
      notebookId?: string | null
      pinned?: boolean
      tags?: string[]
      contentVersion?: number
    },
  ) => http.patch<NoteDetail>(`/notes/${id}`, patch),

  /** `purge` 用于「建了没写」的空笔记：不进回收站，直接销毁 */
  deleteNote: (id: string, opts: { purge?: boolean } = {}) =>
    http.del<{ ok: boolean }>(`/notes/${id}${opts.purge ? '?purge=true' : ''}`),

  listRevisions: (id: string) =>
    http.get<{ items: NoteRevision[]; total: number }>(`/notes/${id}/revisions`),

  /** 反向链接：正文里链到这一篇的其他笔记（链接写在正文里，不另存关联表） */
  backlinks: (id: string) =>
    http.get<{ items: NoteSummary[]; total: number }>(`/notes/${id}/backlinks`),

  getRevision: (noteId: string, revisionId: string) =>
    http.get<NoteRevisionDetail>(`/notes/${noteId}/revisions/${revisionId}`),

  restoreRevision: (noteId: string, revisionId: string) =>
    http.post<NoteDetail>(`/notes/${noteId}/revisions/${revisionId}/restore`),

  /**
   * 上传正文插图（粘贴/拖拽/选文件都走这里）。
   *
   * 服务端只收 PNG/JPG/GIF/WEBP，单张 ≤ 8MB；返回的 `path` 里带签名，
   * 所以正文里存的就是这个 URL，不需要再拿 token 换。
   */
  uploadImage: (file: File) => {
    const form = new FormData()
    form.append('file', file, file.name || 'image.png')
    return http.upload<NoteImage>('/notes/images', form)
  },
}
