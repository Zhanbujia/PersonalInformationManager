import { defineStore } from 'pinia'
import * as client from '@/api/client'
import { http, ApiError } from '@/api/client'
import { getApiBase } from '@/api/endpoint'
import type { Item, Paged } from '@/types'

export type VersionedItem = Item & { contentVersion?: number }
const sessions = client as typeof client & {
  captureSession?: () => unknown
  isSessionCurrent?: (session: any) => boolean
  assertSession?: (session: any) => void
}
export function captureItemsSession() {
  return { central: sessions.captureSession?.(), token: client.getToken(), base: getApiBase() }
}
export function isItemsSessionCurrent(s: ReturnType<typeof captureItemsSession>) {
  return s.token === client.getToken() && s.base === getApiBase()
    && (!sessions.isSessionCurrent || sessions.isSessionCurrent(s.central))
}
function assertCurrent(s: ReturnType<typeof captureItemsSession>) {
  sessions.assertSession?.(s.central)
  if (!isItemsSessionCurrent(s)) throw new ApiError(0, 'session_changed', '会话已变化，请在当前账号重新打开记录')
}

export const useItemsStore = defineStore('items', {
  state: () => ({
    list: [] as VersionedItem[], total: 0, loading: false,
    filters: {} as { kind?: string; tag?: string; q?: string; excludeKind?: string },
    lastDuplicate: null as string | null, refreshError: '', request: 0, polling: false,
  }),
  actions: {
    async fetch(reset = true, limit = 30, offset = 0) {
      const session = captureItemsSession()
      const request = ++this.request
      const filters = JSON.stringify(this.filters)
      this.loading = true
      try {
        const params = new URLSearchParams({ limit: String(limit) })
        for (const key of ['kind', 'excludeKind', 'tag', 'q'] as const) {
          if (this.filters[key]) params.set(key, this.filters[key]!)
        }
        params.set('offset', String(offset > 0 ? offset : reset ? 0 : this.list.length))
        const result = await http.get<Paged<VersionedItem>>(`/items?${params}`)
        if (request !== this.request || filters !== JSON.stringify(this.filters) || !isItemsSessionCurrent(session)) return
        this.list = reset ? result.items : [...this.list, ...result.items]
        this.total = result.total
      } finally {
        if (request === this.request) this.loading = false
      }
    },
    async refreshAfterWrite(session: ReturnType<typeof captureItemsSession>) {
      if (!isItemsSessionCurrent(session)) return
      try {
        await this.fetch(true)
      } catch {
        if (isItemsSessionCurrent(session)) this.refreshError = '记录已保存，但列表刷新失败；请刷新列表，不要重复提交'
      }
    },
    async create(rawInput: string, kind = 'note', title?: string) {
      const session = captureItemsSession()
      this.lastDuplicate = null
      this.refreshError = ''
      let created: { id: string }
      try {
        created = await http.post<{ id: string }>('/items', { rawInput, kind, sourceChannel: 'web', title: title?.trim() || null })
      } catch (err) {
        assertCurrent(session)
        if (err instanceof ApiError && err.code === 'duplicate_content') {
          this.lastDuplicate = (err.detail as { duplicateOf?: string })?.duplicateOf ?? null
          return null
        }
        throw err
      }
      await this.refreshAfterWrite(session)
      return created
    },
    async upload(file: File) {
      const session = captureItemsSession()
      this.lastDuplicate = null
      this.refreshError = ''
      const form = new FormData()
      form.append('file', file)
      let created: { id: string }
      try {
        created = await http.upload<{ id: string }>('/items/upload', form)
      } catch (err) {
        assertCurrent(session)
        if (err instanceof ApiError && err.code === 'duplicate_content') {
          this.lastDuplicate = (err.detail as { duplicateOf?: string })?.duplicateOf ?? null
          return null
        }
        throw err
      }
      await this.refreshAfterWrite(session)
      return created
    },
    async get(id: string): Promise<VersionedItem> {
      const session = captureItemsSession()
      const item = await http.get<VersionedItem>(`/items/${encodeURIComponent(id)}`)
      assertCurrent(session)
      return item
    },
    async patch(id: string, patch: Partial<Pick<Item, 'title' | 'bodyMd' | 'kind' | 'tags'>> & { contentVersion?: number }) {
      const session = captureItemsSession()
      const updated = await http.patch<VersionedItem>(`/items/${encodeURIComponent(id)}`, patch)
      assertCurrent(session)
      const idx = this.list.findIndex(i => i.id === id)
      if (idx >= 0) this.list[idx] = updated
      return updated
    },
    async remove(id: string) {
      const session = captureItemsSession()
      await http.del(`/items/${encodeURIComponent(id)}`)
      assertCurrent(session)
      this.list = this.list.filter(i => i.id !== id)
      this.total = Math.max(0, this.total - 1)
    },
    async reanalyze(id: string) {
      const session = captureItemsSession()
      await http.post(`/items/${encodeURIComponent(id)}/reanalyze`)
      assertCurrent(session)
      const item = this.list.find(i => i.id === id)
      if (item) item.analysisStatus = 'pending'
    },
    async pollPending() {
      if (this.polling) return
      this.polling = true
      const session = captureItemsSession()
      try {
        await Promise.all(this.list.filter(i => ['pending', 'running'].includes(i.analysisStatus)).map(async item => {
          try {
            const full = await this.get(item.id)
            if (!isItemsSessionCurrent(session)) return
            const idx = this.list.findIndex(i => i.id === item.id)
            if (idx >= 0) this.list[idx] = full
          } catch { /* 单条失败不影响其它记录 */ }
        }))
      } finally { this.polling = false }
    },
  },
})
