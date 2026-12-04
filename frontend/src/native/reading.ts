/**
 * 阅读位置持久化（按 服务器 + 账号 + 文件）。
 *
 * 之前只在组件内存里记位置：切标签不丢，但关掉预览、切页面、重启就回顶部。
 * 这里把「正文滚动 / PDF 页码 / 页内位置 / iframe 滚动 / 原文或解析视图」
 * 存到 localStorage，重新打开同一个文件时续读。
 *
 * 只存数字与视图名，不存正文；按最近使用保留有限条数，避免无限增长。
 */
import { getApiBase } from '@/api/endpoint'

export interface ReadingState {
  body: Record<string, number>
  readerBody: Record<string, number>
  iframe: number
  readerIframe: number
  pdfPage: number
  pdfTop: number
  mode?: 'original' | 'parsed'
}

const PREFIX = 'pim.read'
const INDEX_KEY = 'pim.read.index'
const MAX_ENTRIES = 200
const PRUNE_BATCH = 40

function entryKey(userId: string, itemId: string): string {
  return `${PREFIX}:${encodeURIComponent(getApiBase())}:${encodeURIComponent(userId)}:${itemId}`
}

function readIndex(): [string, number][] {
  try {
    const raw = localStorage.getItem(INDEX_KEY)
    const parsed = raw ? JSON.parse(raw) : []
    if (!Array.isArray(parsed)) return []
    return parsed.filter(
      (row): row is [string, number] =>
        Array.isArray(row) && typeof row[0] === 'string' && typeof row[1] === 'number',
    )
  } catch {
    return []
  }
}

function writeIndex(rows: [string, number][]): void {
  try {
    localStorage.setItem(INDEX_KEY, JSON.stringify(rows))
  } catch { /* 配额满时保留已有记录，不影响阅读 */ }
}

function touch(key: string): void {
  const now = Date.now()
  const rows = readIndex().filter(([k]) => k !== key)
  rows.push([key, now])
  if (rows.length > MAX_ENTRIES) {
    const drop = rows.sort((a, b) => a[1] - b[1]).slice(0, PRUNE_BATCH)
    for (const [old] of drop) {
      try { localStorage.removeItem(old) } catch { /* 忽略单条清理失败 */ }
    }
    writeIndex(rows.filter(([k]) => !drop.some(([d]) => d === k)))
    return
  }
  writeIndex(rows)
}

export function loadReading(userId: string, itemId: string): ReadingState | null {
  if (!userId || !itemId) return null
  try {
    const raw = localStorage.getItem(entryKey(userId, itemId))
    if (!raw) return null
    const value = JSON.parse(raw) as ReadingState
    if (!value || typeof value !== 'object') return null
    return {
      body: value.body && typeof value.body === 'object' ? value.body : { original: 0, parsed: 0 },
      readerBody:
        value.readerBody && typeof value.readerBody === 'object'
          ? value.readerBody
          : { original: 0, parsed: 0 },
      iframe: Number(value.iframe) || 0,
      readerIframe: Number(value.readerIframe) || 0,
      pdfPage: Math.max(1, Number(value.pdfPage) || 1),
      pdfTop: Math.max(0, Number(value.pdfTop) || 0),
      mode: value.mode === 'parsed' || value.mode === 'original' ? value.mode : undefined,
    }
  } catch {
    return null
  }
}

export function saveReading(userId: string, itemId: string, state: ReadingState): void {
  if (!userId || !itemId) return
  const key = entryKey(userId, itemId)
  try {
    localStorage.setItem(key, JSON.stringify({ ...state, savedAt: Date.now() }))
    touch(key)
  } catch { /* 存储不可用时退化为「本次会话内记忆」，不打断阅读 */ }
}

/** 退出该账号时清掉索引（条目内容保留，重新登录仍可续读）。 */
export function clearReadingIndex(): void {
  try { localStorage.removeItem(INDEX_KEY) } catch { /* 忽略 */ }
}
