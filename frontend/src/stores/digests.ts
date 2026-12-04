import { computed, ref } from 'vue'
import * as client from '@/api/client'
import { getApiBase } from '@/api/endpoint'
import type { Digest } from '@/types'

type Kind = 'weekly' | 'monthly'
type Period = { periodStart: string; periodEnd: string }
type Pending = Period & { kind: Kind; requestKey: string; jobId?: number; failed?: string }
// 中央会话接口尚未落地时，仍按服务器、账号、token 严格隔离。
const sessions = client as typeof client & {
  captureSession?: () => unknown
  isSessionCurrent?: (session: any) => boolean
  assertSession?: (session: any) => void
}

export function useDigestController(account: () => string | undefined) {
  const kind = ref<Kind>('weekly')
  const range = ref<Period | null>(null)
  const rangeLoading = ref(false)
  const listLoading = ref(false)
  const submitting = ref(false)
  const pending = ref<Pending | null>(null)
  const list = ref<Digest[]>([])
  const current = ref<Digest | null>(null)
  const hasMore = ref(false)
  const error = ref('')
  const rangeError = ref('')
  const listError = ref('')
  const persistenceBlocked = ref(false)
  let active = false
  let epoch = 0
  let rangeSeq = 0
  let listSeq = 0
  let polling = false
  let timer: ReturnType<typeof setTimeout> | undefined
  let scope = ''
  const busy = computed(() => submitting.value || !!pending.value && !pending.value.failed)
  const frozen = computed(() => submitting.value || !!pending.value || persistenceBlocked.value)

  function capture() {
    return { epoch, token: client.getToken(), base: getApiBase(), user: account(),
      central: sessions.captureSession?.() }
  }
  function valid(s: ReturnType<typeof capture>) {
    return active && s.epoch === epoch && s.token === client.getToken()
      && s.base === getApiBase() && s.user === account()
      && (!sessions.isSessionCurrent || sessions.isSessionCurrent(s.central))
  }
  function save() {
    if (!scope) return
    try {
      if (pending.value) localStorage.setItem(scope, JSON.stringify(pending.value))
      else localStorage.removeItem(scope)
    } catch { error.value = '无法保存任务状态，请勿关闭页面；可稍后重新查询' }
  }
  function stop() {
    active = false
    epoch++
    clearTimeout(timer)
    polling = false
  }
  function start() {
    stop()
    active = true
    scope = account() ? `pim.digest:${JSON.stringify([getApiBase(), account()])}` : ''
    pending.value = null
    list.value = []
    current.value = null
    submitting.value = false
    rangeLoading.value = false
    listLoading.value = false
    error.value = ''
    persistenceBlocked.value = false
    try {
      const value = scope && localStorage.getItem(scope)
      if (value) {
        const p = JSON.parse(value) as Pending
        if (['weekly', 'monthly'].includes(p.kind) && p.requestKey && p.periodStart && p.periodEnd
          && (p.jobId === undefined || Number.isSafeInteger(p.jobId) && p.jobId > 0)) {
          pending.value = p
          kind.value = p.kind
          if (!p.jobId) error.value = '提交结果尚未确认，请重试原请求以找回任务。'
        } else throw new Error('任务状态格式错误')
      }
    } catch {
      persistenceBlocked.value = true
      error.value = '任务状态读取失败，请勿重复生成；请检查本地存储后重新进入页面'
    }
    void loadRange()
    void loadList()
    resume()
  }
  async function loadRange() {
    const s = capture(), seq = ++rangeSeq, selected = kind.value
    range.value = null
    rangeLoading.value = true
    rangeError.value = ''
    try {
      const value = await client.http.get<Period>(`/digests/range/preview?kind=${selected}`)
      if (valid(s) && seq === rangeSeq) range.value = value
    } catch (e) {
      if (valid(s) && seq === rangeSeq) rangeError.value = (e as Error).message
    } finally {
      if (valid(s) && seq === rangeSeq) rangeLoading.value = false
    }
  }
  function switchKind(value: Kind) {
    if (frozen.value || value === kind.value) return
    kind.value = value
    void loadRange()
  }
  async function loadList(more = false) {
    if (listLoading.value) return
    const s = capture(), seq = ++listSeq, offset = more ? list.value.length : 0
    listLoading.value = true
    listError.value = ''
    try {
      const page = await client.http.get<{ items: Digest[]; hasMore: boolean }>(
        `/digests?paginated=true&limit=20&offset=${offset}`)
      if (!valid(s) || seq !== listSeq) return
      list.value = more ? [...list.value, ...page.items.filter(d => !list.value.some(x => x.id === d.id))] : page.items
      hasMore.value = page.hasMore
      if (!current.value) current.value = list.value[0] ?? null
    } catch (e) {
      if (valid(s) && seq === listSeq) listError.value = (e as Error).message
    } finally {
      if (valid(s) && seq === listSeq) listLoading.value = false
    }
  }
  async function submit() {
    if (!active || submitting.value || persistenceBlocked.value || !account()) return
    if (pending.value?.jobId) { resume(); return }
    if (!pending.value) {
      if (rangeLoading.value || !range.value) return
      pending.value = { kind: kind.value, ...range.value, requestKey: crypto.randomUUID() }
      save()
    }
    const s = capture(), p = { ...pending.value }
    submitting.value = true
    error.value = ''
    try {
      sessions.assertSession?.(s.central)
      const res = await client.api<{ jobId: number }>('/digests', {
        method: 'POST', headers: { 'Idempotency-Key': p.requestKey },
        body: JSON.stringify({ kind: p.kind, periodStart: p.periodStart, periodEnd: p.periodEnd }),
      })
      if (!valid(s)) return
      pending.value = { ...p, jobId: res.jobId }
      save()
    } catch (e) {
      if (valid(s)) error.value = `提交结果未确认：${(e as Error).message}。重试将复用原请求，不会新建任务。`
    } finally {
      if (valid(s)) { submitting.value = false; resume() }
    }
  }
  async function poll() {
    if (!active || polling || document.hidden || !pending.value?.jobId || pending.value.failed) return
    const s = capture(), id = pending.value.jobId
    polling = true
    error.value = ''
    try {
      const job = await client.http.get<{ status: string; digestId?: string; error?: string }>(`/digests/jobs/${id}`)
      if (!valid(s)) return
      if (job.status === 'failed') {
        pending.value = { ...pending.value!, failed: job.error || '回顾生成失败' }
        save()
      } else if (job.status === 'done') {
        if (!job.digestId) throw new Error('任务已完成但缺少回顾标识')
        const digest = await client.http.get<Digest>(`/digests/${job.digestId}`)
        if (!valid(s)) return
        current.value = digest
        pending.value = null
        save()
        await loadList()
      }
    } catch (e) {
      if (valid(s)) error.value = `查询中断：${(e as Error).message}。任务号已保留，可继续查询。`
    } finally {
      if (valid(s)) {
        polling = false
        if (pending.value?.jobId && !pending.value.failed && !error.value && !document.hidden) {
          timer = setTimeout(() => void poll(), 2000)
        }
      }
    }
  }
  function resume() {
    clearTimeout(timer)
    if (!active) return
    const nextScope = account() ? `pim.digest:${JSON.stringify([getApiBase(), account()])}` : ''
    if (scope !== nextScope) { start(); return }
    if (!document.hidden) void poll()
  }
  async function refreshCurrent() {
    const id = current.value?.id
    if (!id) return
    const s = capture()
    const digest = await client.http.get<Digest>(`/digests/${id}`)
    if (valid(s) && current.value?.id === id) current.value = digest
  }
  function acknowledgeFailure() {
    if (!pending.value?.failed) return
    pending.value = null
    save()
  }
  return { kind, range, rangeLoading, listLoading, submitting, pending, list, current,
    hasMore, error, rangeError, listError, busy, frozen, capture, valid,
    start, stop, resume, loadRange, loadList, switchKind, submit, acknowledgeFailure,
    refreshCurrent }
}
