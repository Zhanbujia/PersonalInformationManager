import { defineStore } from 'pinia'
import * as client from '@/api/client'
import { http, ApiError, downloadFile } from '@/api/client'
import { getApiBase } from '@/api/endpoint'

// 中央 API 更新前也冻结服务器和凭证，避免批次跨会话继续发送。
const sessions = client as typeof client & {
  captureSession?: () => unknown
  isSessionCurrent?: (session: any) => boolean
  assertSession?: (session: any) => void
}
function capture() {
  return { central: sessions.captureSession?.(), token: client.getToken(), base: getApiBase() }
}
function current(s: ReturnType<typeof capture>) {
  return s.token === client.getToken() && s.base === getApiBase()
    && (!sessions.isSessionCurrent || sessions.isSessionCurrent(s.central))
}

export type UploadOutcome = 'ok' | 'dup' | 'failed' | 'cancelled' | 'not attempted' | 'uploading'
export interface UploadResult {
  file: File
  status: UploadOutcome
  message: string
  /** 单个文件已发送的字节数（上传中才有意义） */
  loaded?: number
}
export interface UploadBatch {
  ok: number
  dup: number
  failed: number
  cancelled: number
  notAttempted: number
  results: UploadResult[]
  collectionId: string | null
  /** 只上传不解析：批量重试时沿用同一意图 */
  skipAnalysis?: boolean
  refreshError?: string
  /** 本批总字节数（用于整体进度） */
  bytesTotal?: number
  /** 已经处理完的文件字节数（成功/重复/失败/取消都算处理完） */
  bytesDone?: number
  /** 当前正在传第几个（1 基） */
  currentIndex?: number
  currentCount?: number
  currentName?: string
  currentLoaded?: number
  currentTotal?: number
}
export type ImportFilter = 'active' | 'all' | 'failed'
type ImportPage = ImportBoard & { total: number; limit: number; offset: number }
const uploadSessions = new WeakMap<object, ReturnType<typeof capture>>()
/** 当前批次的上传控制器：只取消客户端还在发送的文件，已经到达服务器的无法撤回。 */
let uploadAbort: AbortController | null = null
const requests = new WeakMap<object, { files: number; imports: number; collections: number; filesPending: number; importsPending: number }>()
function versions(store: object) {
  if (!requests.has(store)) requests.set(store, { files: 0, imports: 0, collections: 0, filesPending: 0, importsPending: 0 })
  return requests.get(store)!
}
import type {
  Collection,
  CollectionSummary,
  ImportBoard,
  ImportSummary,
  ImportTask,
  Item,
  LibraryFile,
  LibraryPage,
} from '@/types'

interface LibraryState {
  collections: Collection[]
  uncategorized: number
  total: number
  files: LibraryFile[]
  fileTotal: number
  filePage: number
  filePageSize: number
  loading: boolean
  uploading: boolean
  /** null=全部文件；'uncategorized'=未分类；其它=文件夹 id */
  collectionFilter: string | null
  q: string
  ext: string
  view: 'grid' | 'list'
  /** 导入状态面板的数据（GET /library/imports） */
  importTasks: ImportTask[]
  importSummary: ImportSummary | null
  importsLoading: boolean
  importTotal: number
  importPage: number
  importPageSize: number
  importFilter: ImportFilter
  uploadBatch: UploadBatch | null
  /** 面板是否打开：上传完成会自动打开，顶栏按钮也能开关 */
  importPanelOpen: boolean
}

export const useLibraryStore = defineStore('library', {
  state: (): LibraryState => ({
    collections: [],
    uncategorized: 0,
    total: 0,
    files: [],
    fileTotal: 0,
    filePage: 1,
    filePageSize: 20,
    loading: false,
    uploading: false,
    collectionFilter: null,
    q: '',
    ext: '',
    view: 'grid',
    importTasks: [],
    importSummary: null,
    importsLoading: false,
    importTotal: 0,
    importPage: 1,
    importPageSize: 10,
    importFilter: 'active',
    uploadBatch: null,
    importPanelOpen: false,
  }),

  actions: {
    async fetchCollections() {
      const session = capture()
      const seq = ++versions(this).collections
      const r = await http.get<{
        collections: Collection[]
        uncategorized: number
        total: number
      }>('/library/collections')
      if (!current(session) || seq !== versions(this).collections) return
      this.collections = r.collections
      this.uncategorized = r.uncategorized
      this.total = r.total
    },

    invalidateFiles() {
      ++versions(this).files
      this.loading = false
    },

    async fetchFiles(reset = true, silent = false): Promise<void> {
      if (silent && versions(this).filesPending) return
      const session = capture()
      const seq = ++versions(this).files
      versions(this).filesPending = seq
      const key = () => JSON.stringify([this.collectionFilter, this.q, this.ext, this.filePage, this.filePageSize])
      const snapshot = key()
      const valid = () => current(session) && seq === versions(this).files && key() === snapshot
      if (!silent) this.loading = true
      try {
        const pageNo = reset ? this.filePage : this.filePage + 1
        const p = new URLSearchParams()
        if (this.collectionFilter === 'uncategorized') p.set('uncategorized', 'true')
        else if (this.collectionFilter) p.set('collectionId', this.collectionFilter)
        if (this.q.trim()) p.set('q', this.q.trim())
        if (this.ext) p.set('ext', this.ext)
        p.set('limit', String(this.filePageSize))
        p.set('offset', String(Math.max(0, pageNo - 1) * this.filePageSize))
        const page = await http.get<LibraryPage>(`/library/files?${p.toString()}`)
        if (!valid()) return
        const maxPage = Math.max(1, Math.ceil(page.total / Math.max(1, this.filePageSize)))
        if (pageNo > maxPage) {
          this.filePage = maxPage
          this.loading = false
          versions(this).filesPending = 0
          return this.fetchFiles(true, silent)
        }
        this.files = page.items
        this.fileTotal = page.total
        this.filePage = pageNo
      } catch (e) {
        if (valid()) throw e
      } finally {
        if (seq === versions(this).files) this.loading = false
        if (seq === versions(this).filesPending) versions(this).filesPending = 0
      }
    },

    async fetchFilePage(page = 1, size?: number) {
      this.filePage = Math.max(1, page)
      if (size != null) this.filePageSize = Math.max(1, size)
      await this.fetchFiles(true)
    },

    async refresh() {
      await Promise.all([this.fetchCollections(), this.fetchFiles(true)])
    },

    /** 拉取「导入状态」：每个文件的阶段、进度、速度 + 整体汇总 */
    async fetchImports(silent = false): Promise<ImportPage | undefined> {
      if (silent && versions(this).importsPending) return
      const session = capture()
      const seq = ++versions(this).imports
      versions(this).importsPending = seq
      const key = () => JSON.stringify([this.importFilter, this.importPage, this.importPageSize])
      const snapshot = key()
      const valid = () => current(session) && seq === versions(this).imports && key() === snapshot
      if (!silent) this.importsLoading = true
      try {
        const p = new URLSearchParams({ status: this.importFilter,
          limit: String(this.importPageSize), offset: String((this.importPage - 1) * this.importPageSize) })
        const r = await http.get<ImportPage>(`/library/imports?${p}`)
        if (!valid()) return
        const max = Math.max(1, Math.ceil(r.total / this.importPageSize))
        if (this.importPage > max) {
          this.importPage = max
          this.importsLoading = false
          versions(this).importsPending = 0
          return this.fetchImports(silent)
        }
        this.importTasks = r.items
        this.importSummary = r.summary
        this.importTotal = r.total
        return r
      } catch (e) {
        if (valid()) throw e
      } finally {
        if (seq === versions(this).imports) this.importsLoading = false
        if (seq === versions(this).importsPending) versions(this).importsPending = 0
      }
    },

    async getFile(id: string): Promise<Item> {
      return http.get<Item>(`/items/${id}`)
    },

    async createCollection(name: string, parentId: string | null = null) {
      const c = await http.post<Collection>('/library/collections', { name, parentId })
      await this.fetchCollections()
      return c
    },

    /** 触发某分类（含子孙）的整合综述生成 */
    async consolidate(id: string): Promise<CollectionSummary> {
      const s = await http.post<CollectionSummary>(
        `/library/collections/${id}/consolidate`,
        {},
      )
      return s
    },

    /** 读取某分类的整合综述缓存（含是否过期） */
    async fetchSummary(id: string): Promise<CollectionSummary> {
      return http.get<CollectionSummary>(`/library/collections/${id}/summary`)
    },

    async renameCollection(id: string, name: string) {
      await http.patch(`/library/collections/${id}`, { name })
      await this.fetchCollections()
    },

    async deleteCollection(id: string) {
      await http.del(`/library/collections/${id}`)
      if (this.collectionFilter === id) this.collectionFilter = null
      await this.refresh()
    },

    async moveFile(id: string, collectionId: string | null) {
      await http.patch(`/library/files/${id}`, { collectionId })
      await this.refresh()
    },

    /** 批量移动/删除：服务端一次事务处理，返回逐项结果供界面汇总。 */
    async batchFiles(
      ids: string[],
      action: 'move' | 'delete',
      collectionId: string | null = null,
    ): Promise<{ updated: string[]; failed: string[] }> {
      const session = capture()
      sessions.assertSession?.(session.central)
      const result = await http.post<{ updated: string[]; failed: string[] }>(
        '/library/files/batch',
        { ids, action, collectionId: action === 'move' ? collectionId : null },
      )
      if (!current(session)) return result
      await this.refresh()
      return result
    },

    /** 取消排队中的后台解析（只对尚未开始的文件有效）。 */
    async cancelIngest(id: string): Promise<void> {
      await http.post(`/library/files/${encodeURIComponent(id)}/cancel-ingest`)
      await this.fetchImports(true)
    },

    async renameFile(id: string, title: string) {
      await http.patch(`/items/${id}`, { title })
      await this.fetchFiles(true)
    },

    async updateParsedText(id: string, bodyMd: string): Promise<Item> {
      const updated = await http.patch<Item>(`/items/${id}`, { bodyMd })
      await this.fetchFiles(true)
      return updated
    },

    async reanalyze(id: string) {
      await http.post(`/items/${id}/reanalyze`)
      await this.fetchFiles(true)
    },

    async uploadFiles(
      files: File[],
      collectionId: string | null,
      options: { skipAnalysis?: boolean } = {},
    ): Promise<UploadBatch> {
      if (this.uploading) throw new Error('已有上传批次进行中，请稍后重试')
      const session = capture()
      const skipAnalysis = !!options.skipAnalysis
      const batch: UploadBatch = { ok: 0, dup: 0, failed: 0, cancelled: 0, notAttempted: files.length,
        collectionId, skipAnalysis,
        bytesTotal: files.reduce((n, f) => n + (f.size || 0), 0),
        bytesDone: 0,
        currentIndex: 0,
        currentCount: files.length,
        results: files.map(file => ({ file, status: 'not attempted', message: '等待上传' })) }
      const controller = new AbortController()
      uploadAbort = controller
      this.uploading = true
      uploadSessions.set(this, session)
      this.uploadBatch = batch
      try {
        for (let index = 0; index < batch.results.length; index++) {
          const result = batch.results[index]
          if (!current(session) || controller.signal.aborted) break
          batch.currentIndex = index + 1
          batch.currentName = result.file.name
          batch.currentLoaded = 0
          batch.currentTotal = result.file.size || 0
          result.status = 'uploading'
          result.message = '正在上传'
          result.loaded = 0
          if (this.uploadBatch) this.uploadBatch = { ...batch, results: batch.results.map(r => ({ ...r })) }
          try {
            sessions.assertSession?.(session.central)
            const form = new FormData()
            form.append('file', result.file)
            if (collectionId && collectionId !== 'uncategorized') form.append('collectionId', collectionId)
            if (skipAnalysis) form.append('skipAnalysis', 'true')
            await http.upload<{ id: string }>('/items/upload', form, controller.signal, ({ loaded }) => {
              if (!current(session) || !this.uploadBatch) return
              // 直接改响应式对象，省掉每个进度事件都复制整批结果
              batch.currentLoaded = loaded
              result.loaded = loaded
              this.uploadBatch.currentLoaded = loaded
              this.uploadBatch.results[index].loaded = loaded
            })
            result.status = 'ok'
            result.message = skipAnalysis ? '已上传，未解析' : '已上传，等待后台解析'
            batch.ok++
          } catch (e) {
            if (controller.signal.aborted) {
              result.status = 'cancelled'
              result.message = '已取消，未发送'
              batch.cancelled++
            } else if (e instanceof ApiError && e.code === 'duplicate_content') {
              result.status = 'dup'
              result.message = '内容已存在，已跳过'
              batch.dup++
            } else {
              result.status = 'failed'
              result.message = (e as Error).message || '上传失败'
              batch.failed++
            }
          }
          batch.notAttempted--
          // 处理完的文件整体计入已完成字节，进度不会因为失败而倒退
          batch.bytesDone = (batch.bytesDone || 0) + (result.file.size || 0)
          batch.currentLoaded = 0
          result.loaded = undefined
          if (current(session)) this.uploadBatch = { ...batch, results: batch.results.map(r => ({ ...r })) }
          if (!current(session)) break
        }
        if (batch.notAttempted) {
          const aborted = controller.signal.aborted
          for (const r of batch.results) {
            if (r.status !== 'not attempted') continue
            if (aborted) {
              r.status = 'cancelled'
              r.message = '已取消，未发送'
              batch.cancelled++
              batch.notAttempted--
            } else {
              r.message = '会话已变化，未发送'
            }
          }
        }
        if (current(session)) {
          const refreshed = await Promise.allSettled([this.refresh(), this.fetchImports(true)])
          if (refreshed.some(r => r.status === 'rejected')) batch.refreshError = '上传结果已记录，但列表刷新失败，请手动刷新'
          if (current(session)) this.uploadBatch = { ...batch }
        }
        return batch
      } finally {
        this.uploading = false
        if (uploadAbort === controller) uploadAbort = null
        if (!current(session)) this.uploadBatch = null
      }
    },

    /** 取消本批还没发送的文件；已发出的上传无法撤回，可能仍会入库。 */
    cancelUploads(): boolean {
      if (!this.uploading || !uploadAbort) return false
      uploadAbort.abort()
      return true
    },

    clearUploadBatch(): void {
      if (this.uploading) return
      this.uploadBatch = null
    },

    async retryFailedUploads(): Promise<UploadBatch | undefined> {
      const batch = this.uploadBatch
      const session = uploadSessions.get(this)
      if (!batch || !session) return
      if (!current(session)) {
        this.uploadBatch = null
        throw new Error('会话已变化，请在当前账号下重新选择文件')
      }
      const files = batch.results.filter(r => r.status === 'failed').map(r => r.file)
      if (!files.length) return
      return this.uploadFiles(files, batch.collectionId, { skipAnalysis: batch.skipAnalysis })
    },

    async removeFile(id: string) {
      await http.del(`/items/${id}`)
      await this.refresh()
    },

    async download(id: string, filename: string) {
      await downloadFile(`/items/${id}/file`, filename)
    },
  },
})
