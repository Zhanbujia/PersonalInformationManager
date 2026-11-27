import { defineStore } from 'pinia'
import { http, ApiError, downloadFile } from '@/api/client'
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
    importPanelOpen: false,
  }),

  actions: {
    async fetchCollections() {
      const r = await http.get<{
        collections: Collection[]
        uncategorized: number
        total: number
      }>('/library/collections')
      this.collections = r.collections
      this.uncategorized = r.uncategorized
      this.total = r.total
    },

    async fetchFiles(reset = true): Promise<void> {
      this.loading = true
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
        this.files = page.items
        this.fileTotal = page.total
        this.filePage = pageNo
        const maxPage = Math.max(1, Math.ceil(page.total / Math.max(1, this.filePageSize)))
        if (this.filePage > maxPage) {
          this.filePage = maxPage
          return this.fetchFiles(true)
        }
      } finally {
        this.loading = false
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
    async fetchImports() {
      this.importsLoading = true
      try {
        const r = await http.get<ImportBoard>('/library/imports?limit=60')
        this.importTasks = r.items
        this.importSummary = r.summary
        return r
      } finally {
        this.importsLoading = false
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

    /** 顺序上传多个文件；重复文件跳过并计数。`collectionId` 为 null/未分类时不带。 */
    async uploadFiles(files: File[], collectionId: string | null) {
      this.uploading = true
      let ok = 0
      let dup = 0
      try {
        for (const f of files) {
          const form = new FormData()
          form.append('file', f)
          if (collectionId && collectionId !== 'uncategorized') {
            form.append('collectionId', collectionId)
          }
          try {
            await http.upload<{ id: string }>('/items/upload', form)
            ok++
          } catch (e) {
            if (e instanceof ApiError && e.code === 'duplicate_content') {
              dup++
              continue
            }
            throw e
          }
        }
      } finally {
        this.uploading = false
      }
      await this.refresh()
      return { ok, dup }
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
