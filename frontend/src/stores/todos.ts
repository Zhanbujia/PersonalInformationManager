import { defineStore } from 'pinia'
import * as client from '@/api/client'
import { getApiBase } from '@/api/endpoint'
import type { Todo, TodoGroup } from '@/types'

interface TodoPage { groups: TodoGroup[]; total: number; hasMore: boolean }
interface TodoListPage { items: Todo[]; total: number; hasMore: boolean }
const sessions = client as typeof client & {
  captureSession?: () => unknown
  assertSession?: (session: any) => void
  isSessionCurrent?: (session: any) => boolean
}
export function captureTodosSession() {
  return { central: sessions.captureSession?.(), token: client.getToken(), base: getApiBase() }
}
export function isTodosSessionCurrent(s: ReturnType<typeof captureTodosSession>) {
  return s.token === client.getToken() && s.base === getApiBase()
    && (!sessions.captureSession || !sessions.isSessionCurrent || sessions.isSessionCurrent(s.central))
}
function assertCurrent(s: ReturnType<typeof captureTodosSession>) {
  sessions.assertSession?.(s.central)
  if (!isTodosSessionCurrent(s)) throw new Error('会话已变化，请重新加载待办')
}

export const useTodosStore = defineStore('todos', {
  state: () => ({
    open: [] as Todo[], groups: [] as TodoGroup[], loading: false, saving: false,
    busy: {} as Record<string, boolean>, errors: {} as Record<string, string>,
    error: '', refreshError: '', total: 0, hasMore: false, offset: 0, pageSize: 50,
    request: 0, revision: 0, retryIds: {} as Record<string, string>,
    /** 今日 + 已逾期（首页只关心这部分，不再拿全部未完成凑数） */
    today: [] as Todo[], todayLoading: false, todayError: '',
    /** 已完成列表：撤销完成、回顾做过什么 */
    completed: [] as Todo[], completedTotal: 0, completedOffset: 0,
    completedLoading: false, completedError: '', completedPageSize: 30, completedRequest: 0,
  }),
  actions: {
    async fetch(offset = 0) {
      const session = captureTodosSession()
      const request = ++this.request
      const revision = this.revision
      this.loading = true
      this.error = ''
      try {
        const [page, summary] = await Promise.all([
          client.http.get<TodoPage>(`/todos/grouped?limit=${this.pageSize}&offset=${offset}`),
          client.http.get<{ items: Todo[] }>('/todos?status=open&limit=5&offset=0'),
        ])
        if (request !== this.request || revision !== this.revision || !isTodosSessionCurrent(session)) return
        this.groups = page.groups
        this.open = summary.items
        this.total = page.total
        this.hasMore = page.hasMore
        this.offset = offset
        this.refreshError = ''
      } catch (err) {
        if (request === this.request && revision === this.revision && isTodosSessionCurrent(session)) this.error = '待办加载失败，请重试'
        throw err
      } finally {
        if (request === this.request) this.loading = false
      }
    },
    /** 首页用：只取今天到期与逾期的未完成项（按优先级、截止日排序）。 */
    async fetchToday() {
      const session = captureTodosSession()
      const revision = this.revision
      const today = (() => {
        const d = new Date()
        return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
      })()
      this.todayLoading = true
      this.todayError = ''
      try {
        const page = await client.http.get<{ items: Todo[] }>(
          `/todos?status=open&due_before=${today}&limit=20&offset=0`,
        )
        if (revision !== this.revision || !isTodosSessionCurrent(session)) return
        this.today = page.items
      } catch {
        if (isTodosSessionCurrent(session)) this.todayError = '今日待办加载失败，请重试'
      } finally {
        if (isTodosSessionCurrent(session)) this.todayLoading = false
      }
    },
    async fetchCompleted(offset = 0) {
      const session = captureTodosSession()
      const request = ++this.completedRequest
      this.completedLoading = true
      this.completedError = ''
      try {
        const page = await client.http.get<TodoListPage>(
          `/todos?status=done&limit=${this.completedPageSize}&offset=${offset}`,
        )
        if (request !== this.completedRequest || !isTodosSessionCurrent(session)) return
        this.completed = page.items
        this.completedTotal = page.total
        this.completedOffset = offset
      } catch {
        if (request === this.completedRequest && isTodosSessionCurrent(session)) this.completedError = '已完成待办加载失败，请重试'
      } finally {
        if (request === this.completedRequest) this.completedLoading = false
      }
    },
    async refreshAfterWrite(session: ReturnType<typeof captureTodosSession>) {
      if (!isTodosSessionCurrent(session)) return
      try {
        const offset = this.offset >= this.total && this.offset > 0 ? Math.max(0, this.offset - this.pageSize) : this.offset
        await Promise.all([this.fetch(offset), this.fetchToday()])
        if (this.completed.length) await this.fetchCompleted(this.completedOffset)
      } catch {
        if (isTodosSessionCurrent(session)) this.refreshError = '待办已保存，但列表刷新失败；请重新加载，不要重复提交'
      }
    },
    async create(text: string, dueDate?: string | null) {
      if (this.saving) throw new Error('待办正在保存，请稍候')
      const session = captureTodosSession()
      const payload = { text: text.trim(), dueDate: dueDate || null }
      const key = JSON.stringify([session.token, session.base, payload])
      const id = this.retryIds[key] ?? `web-${crypto.randomUUID()}`
      this.retryIds[key] = id
      this.saving = true
      this.refreshError = ''
      try {
        assertCurrent(session)
        const todo = await client.http.post<Todo>('/todos', { ...payload, clientId: id })
        if (!isTodosSessionCurrent(session)) return todo
        delete this.retryIds[key]
        this.revision++
        if (todo.status === 'open' && !this.open.some(t => t.id === todo.id)) {
          this.open = [todo, ...this.open]
          const today = new Date()
          const day = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
          const week = new Date(today)
          week.setDate(week.getDate() + 7)
          const bucket = !todo.dueDate ? 'someday' : todo.dueDate <= day(today) ? 'today' : todo.dueDate <= day(week) ? 'week' : 'later'
          const labels: Record<string, string> = { today: '今天', week: '本周', later: '以后', someday: '没有期限' }
          if (!this.groups.some(g => g.bucket === bucket)) this.groups.push({ bucket, label: labels[bucket]!, todos: [] })
          this.groups = this.groups.map(g => g.bucket === bucket ? { ...g, todos: [todo, ...g.todos] } : g)
          this.total++
        }
        await this.refreshAfterWrite(session)
        return todo
      } finally {
        this.saving = false
      }
    },
    async toggle(todo: Todo) {
      if (this.busy[todo.id]) return
      const session = captureTodosSession()
      const next = todo.status === 'done' ? 'open' : 'done'
      this.busy[todo.id] = true
      delete this.errors[todo.id]
      this.refreshError = ''
      try {
        assertCurrent(session)
        const updated = await client.http.patch<Todo>(`/todos/${encodeURIComponent(todo.id)}`, { status: next })
        if (!isTodosSessionCurrent(session)) return updated
        this.revision++
        const wasOpen = todo.status === 'open'
        this.open = this.open.filter(t => t.id !== todo.id)
        this.today = this.today.filter(t => t.id !== todo.id)
        this.completed = this.completed.filter(t => t.id !== todo.id)
        this.groups = this.groups.map(g => ({ ...g, todos: g.todos.filter(t => t.id !== todo.id) }))
        if (next === 'done') this.completed = [updated, ...this.completed]
        if (next === 'open') {
          this.open.push(updated)
          if (updated.dueDate && updated.dueDate <= todayKey()) this.today.push(updated)
        } else if (wasOpen) this.total = Math.max(0, this.total - 1)
        await this.refreshAfterWrite(session)
        return updated
      } catch (err) {
        if (isTodosSessionCurrent(session)) this.errors[todo.id] = (err as Error).message || '更新失败，请重试'
        throw err
      } finally {
        delete this.busy[todo.id]
      }
    },
    /** 编辑文字、改截止日、调整优先级都走这里；成功后原地替换各列表。 */
    async update(todo: Todo, patch: { text?: string; dueDate?: string | null; priority?: number }) {
      if (this.busy[todo.id]) throw new Error('这条待办正在更新，请稍候')
      const session = captureTodosSession()
      this.busy[todo.id] = true
      delete this.errors[todo.id]
      this.refreshError = ''
      try {
        assertCurrent(session)
        const updated = await client.http.patch<Todo>(
          `/todos/${encodeURIComponent(todo.id)}`,
          {
            ...(patch.text !== undefined ? { text: patch.text } : {}),
            ...(patch.dueDate !== undefined ? { dueDate: patch.dueDate } : {}),
            ...(patch.priority !== undefined ? { priority: patch.priority } : {}),
          },
        )
        if (!isTodosSessionCurrent(session)) return updated
        this.revision++
        const replace = (list: Todo[]) => list.map(t => (t.id === updated.id ? updated : t))
        this.open = replace(this.open)
        this.completed = replace(this.completed)
        this.groups = this.groups.map(g => ({ ...g, todos: replace(g.todos) }))
        await this.refreshAfterWrite(session)
        return updated
      } catch (err) {
        if (isTodosSessionCurrent(session)) this.errors[todo.id] = (err as Error).message || '修改失败，请重试'
        throw err
      } finally {
        delete this.busy[todo.id]
      }
    },
  },
})

function todayKey(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
