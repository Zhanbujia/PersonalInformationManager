/**
 * SSE 流式读取。
 *
 * ⚠️ 这里最容易踩的坑：**不能用 EventSource**。
 * EventSource 有三个硬限制：只能 GET、不能带自定义 header、不能带请求体。
 * 而问答接口需要 POST（带 query）+ Authorization（带 JWT），三条全中。
 *
 * 所有"用 EventSource 做 AI 流式输出"的教程在这个场景都会失败，
 * 而且失败方式很迷惑：要么 405，要么一直 pending。
 *
 * 正确做法：fetch + ReadableStream 手动解析 SSE 帧。
 */

import { ApiError, authHeaders, getToken } from './client'
import { getApiBase } from './endpoint'

export interface SseEvent {
  event: string
  data: any
}

export interface AskPayload {
  query: string
  sessionId?: string | null
  clientTurnId: string
  attachmentIds?: string[]
  /** 限定检索的知识分类 id（含子孙，由后端展开）；不传为全库检索 */
  collectionIds?: string[]
}

export async function* streamAsk(
  payload: AskPayload,
  signal: AbortSignal,
): AsyncGenerator<SseEvent, void, unknown> {
  const token = getToken()
  const base = getApiBase()
  const assertOwner = () => {
    if (token !== getToken() || base !== getApiBase()) {
      throw new Error('登录状态或服务器已切换，本轮回答已中断')
    }
  }
  let res: Response
  try {
    res = await fetch(`${getApiBase()}/ask`, {
      method: 'POST', // EventSource 做不到这条
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(payload),
      signal,
    })
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new Error('连不上服务器，请检查服务器地址或网络')
  }

  assertOwner()
  if (!res.ok || !res.body) {
    const text = await res.text().catch(() => '')
    let message = `问答请求失败（${res.status}）`
    try {
      const body = JSON.parse(text)
      message = body.message ?? body.detail?.message ?? message
    } catch { /* 不展示原始代理错误页。 */ }
    throw new ApiError(res.status, 'ask_failed', message)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  try {
    for (;;) {
      const { value, done } = await reader.read()
      assertOwner()
      if (signal.aborted) throw new DOMException('请求已停止', 'AbortError')
      if (done) break
      buffer += decoder.decode(value, { stream: true })

      // 同时支持 LF / CRLF；分隔符也可能跨网络分块。
      let separator: RegExpExecArray | null
      while ((separator = /\r?\n\r?\n/.exec(buffer))) {
        const raw = buffer.slice(0, separator.index)
        buffer = buffer.slice(separator.index + separator[0].length)
        const parsed = parseFrame(raw)
        if (parsed) {
          yield parsed
          if (parsed.event === 'done' || parsed.event === 'error') return
        }
      }
    }
    throw new Error('连接已中断：未收到完成确认，回答可能不完整')
  } finally {
    await reader.cancel().catch(() => void 0)
    reader.releaseLock()
  }
}

function parseFrame(raw: string): SseEvent | null {
  let event = 'message'
  const dataLines: string[] = []

  for (const line of raw.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
    // 忽略注释行（以 : 开头）和 id/retry
  }
  if (dataLines.length === 0) return null

  const data = dataLines.join('\n')
  try {
    return { event, data: JSON.parse(data) }
  } catch {
    return { event, data }
  }
}
