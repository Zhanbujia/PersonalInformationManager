/**
 * 统一的 HTTP 客户端。
 *
 * 四条规则：
 * 1. 只用原生 fetch。axios 对流式响应的支持要绕一圈，这个项目有 SSE，不引入它。
 * 2. 基址从 `endpoint.ts` 运行时读取（Web 版是 `/api`，原生壳是用户填的 HTTPS 域名）。
 * 3. token 只从 localStorage 读一处，避免多个地方各存一份导致不一致。
 * 4. 401 统一处理：清 token 并跳登录，不让每个页面各写一遍。
 */

import { getApiBase, isNativeApp } from './endpoint'

const TOKEN_KEY = 'pim.token'

/** 连不上服务器时的统一文案：原生壳里最常见的就是地址填错 / 隧道没起 */
const OFFLINE_MESSAGE = '连不上服务器，请检查服务器地址或网络'

export class ApiError extends Error {
  status: number
  code: string
  detail?: unknown

  constructor(status: number, code: string, message: string, detail?: unknown) {
    super(message)
    this.status = status
    this.code = code
    this.detail = detail
  }
}

/** 把浏览器/WebView 抛出的网络异常转成可读的中文错误 */
function toNetworkError(e: unknown): ApiError {
  if (e instanceof ApiError) return e
  if (e instanceof DOMException && e.name === 'AbortError') {
    return new ApiError(0, 'aborted', '请求已取消')
  }
  return new ApiError(0, 'network', OFFLINE_MESSAGE, String((e as Error)?.message ?? e))
}

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string | null): void {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

export function authHeaders(): Record<string, string> {
  const t = getToken()
  return t ? { Authorization: `Bearer ${t}` } : {}
}

let onUnauthorized: (() => void) | null = null
export function setUnauthorizedHandler(fn: () => void): void {
  onUnauthorized = fn
}

/**
 * 会话代次：退出登录、401、切服务器时递增。
 *
 * 异步请求回来时先比对自己出发时的代次，代次不符就丢弃结果。
 * 只清 store 不够——在途请求仍可能在下一个账号登录后回写旧数据。
 */
let sessionEpoch = 0
const sessionResetListeners = new Set<() => void>()

export function captureSession(): number {
  return sessionEpoch
}

export function isSessionCurrent(epoch: unknown): boolean {
  return epoch === sessionEpoch
}

export function assertSession(epoch: unknown): void {
  if (epoch !== sessionEpoch) {
    throw new ApiError(0, 'session_changed', '登录状态已变化，请在当前账号重新操作')
  }
}

/** 注册“会话切换时清空用户态”的回调；返回取消注册函数。 */
export function onSessionReset(fn: () => void): () => void {
  sessionResetListeners.add(fn)
  return () => sessionResetListeners.delete(fn)
}

/** 递增代次并通知所有业务 store 清空。重复调用是安全的。 */
export function resetSession(): void {
  sessionEpoch++
  clearByteCache()
  for (const fn of sessionResetListeners) {
    try {
      fn()
    } catch {
      // 某个 store 清理失败不能阻断其它 store
    }
  }
}

async function handleResponse<T>(res: Response): Promise<T> {
  if (res.status === 401) {
    setToken(null)
    onUnauthorized?.()
    throw new ApiError(401, 'unauthenticated', '登录已过期，请重新登录')
  }

  if (res.status === 204) return undefined as T

  const text = await res.text()
  const body = text ? safeJson(text) : null

  if (!res.ok) {
    // 后端的错误结构是 {code, message, detail}；detail 里可能藏着 duplicateOf
    const code = body?.code ?? body?.detail?.code ?? 'request_failed'
    const message = body?.message ?? body?.detail?.message ?? `请求失败（${res.status}）`
    throw new ApiError(res.status, code, message, body?.detail ?? body)
  }
  return body as T
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res: Response
  try {
    res = await fetch(`${getApiBase()}${path}`, {
      ...init,
      headers: {
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        ...authHeaders(),
        ...(init.headers ?? {}),
      },
    })
  } catch (e) {
    throw toNetworkError(e)
  }
  return handleResponse<T>(res)
}

/** multipart 上传。不要手动设 Content-Type：浏览器要自己带 boundary。 */
export interface UploadProgress {
  loaded: number
  total: number
}

/**
 * 上传文件。用 XHR 而不是 fetch：fetch 拿不到上传字节进度，
 * 而「导入状态」需要显示真实的上传百分比。
 */
export function apiUpload<T>(
  path: string,
  form: FormData,
  signal?: AbortSignal,
  onProgress?: (p: UploadProgress) => void,
): Promise<T> {
  if (typeof XMLHttpRequest === 'undefined') {
    return fetch(`${getApiBase()}${path}`, {
      method: 'POST',
      body: form,
      headers: { ...authHeaders() },
      signal,
    }).then((res) => handleResponse<T>(res))
  }
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${getApiBase()}${path}`)
    for (const [k, v] of Object.entries(authHeaders())) xhr.setRequestHeader(k, v)
    xhr.responseType = 'text'
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress?.({ loaded: e.loaded, total: e.total })
    }
    xhr.onerror = () => reject(new ApiError(0, 'network', OFFLINE_MESSAGE))
    xhr.ontimeout = () => reject(new ApiError(0, 'network', '上传超时，请检查网络'))
    xhr.onabort = () => reject(new ApiError(0, 'aborted', '上传已取消'))
    xhr.onload = () => {
      const data = safeJson(xhr.responseText)
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(data as T)
        return
      }
      if (xhr.status === 401) {
        setToken(null)
        onUnauthorized?.()
      }
      reject(
        new ApiError(
          xhr.status,
          String(data?.code || 'http_error'),
          String(data?.message || `上传失败（${xhr.status}）`),
          data,
        ),
      )
    }
    const abort = () => xhr.abort()
    if (signal) {
      if (signal.aborted) {
        reject(new ApiError(0, 'aborted', '上传已取消'))
        return
      }
      signal.addEventListener('abort', abort, { once: true })
      xhr.addEventListener('loadend', () => signal.removeEventListener('abort', abort))
    }
    xhr.send(form)
  })
}

/** 带鉴权取二进制字节（PDF 渲染等需要原始数据的场景）。 */
export async function fetchBytes(path: string): Promise<Uint8Array> {
  let res: Response
  try {
    res = await fetch(`${getApiBase()}${path}`, { headers: { ...authHeaders() } })
  } catch (e) {
    throw toNetworkError(e)
  }
  if (res.status === 401) {
    setToken(null)
    onUnauthorized?.()
    throw new ApiError(401, 'unauthenticated', '登录已过期，请重新登录')
  }
  if (!res.ok) throw new ApiError(res.status, 'blob_failed', `加载失败（${res.status}）`)
  return new Uint8Array(await res.arrayBuffer())
}

/**
 * PDF 字节的小缓存：内联预览与全屏预览是两个组件实例，
 * 不缓存的话每次全屏都要把几十 MB 的 PDF 重新下载一遍，
 * 用户看到的就是「正在加载 PDF…」反复出现。
 *
 * 按字节预算做 LRU，超预算淘汰最久未用的；会话切换整体清空。
 */
const BYTE_CACHE_BUDGET = 64 * 1024 * 1024
const byteCache = new Map<string, Uint8Array>()
const inflightBytes = new Map<string, Promise<Uint8Array>>()
let byteCacheTotal = 0

export function clearByteCache(): void {
  byteCache.clear()
  inflightBytes.clear()
  byteCacheTotal = 0
}

export async function fetchBytesCached(path: string): Promise<Uint8Array> {
  const key = `${sessionEpoch}:${path}`
  const hit = byteCache.get(key)
  if (hit) {
    // 命中后移到队尾，保持「最近使用」顺序
    byteCache.delete(key)
    byteCache.set(key, hit)
    return hit
  }
  const running = inflightBytes.get(key)
  if (running) return running
  const task = fetchBytes(path)
    .then((bytes) => {
      // 单个文件超过预算就不缓存，避免一份超大 PDF 把预算占满
      if (bytes.byteLength <= BYTE_CACHE_BUDGET) {
        byteCache.set(key, bytes)
        byteCacheTotal += bytes.byteLength
        for (const [oldKey, old] of byteCache) {
          if (byteCacheTotal <= BYTE_CACHE_BUDGET) break
          if (oldKey === key) continue
          byteCache.delete(oldKey)
          byteCacheTotal -= old.byteLength
        }
      }
      return bytes
    })
    .finally(() => inflightBytes.delete(key))
  inflightBytes.set(key, task)
  return task
}

/** 带鉴权取二进制并转成 object URL（图片预览用）。 */
export async function fetchBlobUrl(path: string): Promise<string> {
  let res: Response
  try {
    res = await fetch(`${getApiBase()}${path}`, { headers: { ...authHeaders() } })
  } catch (e) {
    throw toNetworkError(e)
  }
  if (res.status === 401) {
    setToken(null)
    onUnauthorized?.()
    throw new ApiError(401, 'unauthenticated', '登录已过期，请重新登录')
  }
  if (!res.ok) throw new ApiError(res.status, 'blob_failed', `加载失败（${res.status}）`)
  return URL.createObjectURL(await res.blob())
}

/**
 * 带鉴权下载。
 *
 * - Web：`window.open` 不会带 Authorization 头，所以 fetch 成 blob 再触发下载。
 * - 原生壳：WebView 不支持 blob 下载（点了静默失败），必须写盘 + 唤起「打开方式」。
 */
export async function downloadFile(path: string, filename: string): Promise<void> {
  const url = `${getApiBase()}${path}`

  if (isNativeApp()) {
    const { saveUrlContent } = await import('@/native/download')
    try {
      await saveUrlContent(url, authHeaders(), filename)
    } catch (e) {
      throw new ApiError(0, 'download_failed', `保存失败：${(e as Error).message}`)
    }
    return
  }

  let res: Response
  try {
    res = await fetch(url, { headers: { ...authHeaders() } })
  } catch (e) {
    throw toNetworkError(e)
  }
  if (res.status === 401) {
    setToken(null)
    onUnauthorized?.()
    throw new ApiError(401, 'unauthenticated', '登录已过期，请重新登录')
  }
  if (!res.ok) throw new ApiError(res.status, 'download_failed', `下载失败（${res.status}）`)
  const blob = await res.blob()
  const objectUrl = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = objectUrl
  a.download = filename || 'download'
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(objectUrl)
}

function safeJson(text: string): any {
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

export const http = {
  get: <T>(path: string) => api<T>(path),
  post: <T>(path: string, body?: unknown) =>
    api<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) }),
  patch: <T>(path: string, body?: unknown) =>
    api<T>(path, { method: 'PATCH', body: JSON.stringify(body) }),
  del: <T>(path: string) => api<T>(path, { method: 'DELETE' }),
  upload: <T>(path: string, form: FormData, signal?: AbortSignal, onProgress?: (p: UploadProgress) => void) =>
    apiUpload<T>(path, form, signal, onProgress),
}
