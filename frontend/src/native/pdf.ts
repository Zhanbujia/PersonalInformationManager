/**
 * PDF 预览引擎选择：原生 PdfRenderer 优先，pdf.js 兜底。
 *
 * - 原生：Android 系统 PdfRenderer（API 21+），渲染快、内存可控，
 *   每页出一张 PNG 放在应用缓存里，WebView 用 convertFileSrc 显示。
 * - pdf.js：纯 JS 解析。原生插件不存在（老包 / Web 端）、打开失败
 *   （文件损坏）或渲染失败时自动降级到这里。
 *
 * 统一成 PdfHandle：调用方只管「第几页、画多宽」，不关心底下是谁。
 */

import { Capacitor, registerPlugin } from '@capacitor/core'
import { Directory, Filesystem } from '@capacitor/filesystem'
import * as pdfjsLib from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl

// ---------- 原生插件桥 ----------

interface NativePdfPlugin {
  open(opts: { path: string }): Promise<{ docId: string; pageCount: number; pageWidth: number; pageHeight: number }>
  renderPage(opts: { docId: string; page: number; scale: number }): Promise<{ uri: string; width: number; height: number }>
  close(opts: { docId: string }): Promise<void>
}

const PdfRenderer = registerPlugin<NativePdfPlugin>('PdfRenderer')

const nativeAvailable = (): boolean => Capacitor.isNativePlatform()

function bytesToBase64(bytes: Uint8Array): string {
  let binary = ''
  const chunk = 0x8000
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk))
  }
  return btoa(binary)
}

// ---------- 统一的句柄 ----------

export interface PdfPageImage {
  url: string
  width: number
  height: number
}

export interface PdfOutlineItem {
  title: string
  /** 页码从 1 开始；null 表示这个目录项没有可定位的目标 */
  page: number | null
  children: PdfOutlineItem[]
}

export interface PdfHandle {
  engine: 'native' | 'pdfjs'
  pageCount: number
  /** 第 1 页在 scale=1 下的尺寸（native 是 PDF 点，pdfjs 是 CSS 像素） */
  firstPage: { width: number; height: number }
  /** pdf.js 能直接给出目录；原生引擎没有目录接口 */
  outline: PdfOutlineItem[]
  /** 原生引擎按需用 pdf.js 补一份目录 */
  loadOutline?(): Promise<PdfOutlineItem[]>
  /** 渲染某页到目标宽度；native 返回图片 URL，pdfjs 返回画好的 canvas */
  renderPage(
    page: number,
    targetWidth: number,
    rotation?: number,
  ): Promise<PdfPageImage | { canvas: HTMLCanvasElement; width: number; height: number }>
  /** 把文本层铺到容器里，用于选择和搜索；native 句柄本身没有，外层用 pdf.js 补 */
  renderTextLayer?(
    page: number,
    targetWidth: number,
    container: HTMLElement,
    rotation?: number,
    isCurrent?: () => boolean,
  ): Promise<void>
  /** 取某页纯文本，供全文搜索 */
  getPageText?(page: number): Promise<string>
  close(): Promise<void>
}

async function destinationPage(doc: any, dest: any): Promise<number | null> {
  try {
    let target = dest
    if (typeof target === 'string') target = await doc.getDestination(target)
    if (!Array.isArray(target) || !target[0]) return null
    const ref = target[0]
    if (typeof ref === 'number') return ref + 1
    const index = await doc.getPageIndex(ref)
    return typeof index === 'number' ? index + 1 : null
  } catch {
    return null
  }
}

async function readOutline(
  doc: any,
  items: any[] | null | undefined,
  depth = 0,
): Promise<PdfOutlineItem[]> {
  if (!items?.length || depth > 8) return []
  const result: PdfOutlineItem[] = []
  for (const item of items) {
    const children = await readOutline(doc, item.items, depth + 1)
    result.push({
      title: String(item.title || '未命名章节').trim() || '未命名章节',
      page: await destinationPage(doc, item.dest),
      children,
    })
  }
  return result
}

// ---------- 原生实现 ----------

async function openNative(bytes: Uint8Array): Promise<PdfHandle> {
  // 字节先落到应用缓存，再让插件从这个文件打开（避免几 MB 的 base64 走桥两次）
  const cachePath = `pdf-cache/${Date.now()}-${Math.random().toString(36).slice(2, 8)}.pdf`
  const written = await Filesystem.writeFile({
    path: cachePath,
    data: bytesToBase64(bytes),
    directory: Directory.Cache,
    recursive: true,
  })
  let opened: Awaited<ReturnType<NativePdfPlugin['open']>>
  try {
    opened = await PdfRenderer.open({ path: written.uri })
  } catch (error) {
    await Filesystem.deleteFile({ path: cachePath, directory: Directory.Cache }).catch(() => undefined)
    throw error
  }
  const docId = opened.docId

  const cleanup = async () => {
    await PdfRenderer.close({ docId }).catch(() => undefined)
    await Filesystem.deleteFile({ path: cachePath, directory: Directory.Cache }).catch(() => undefined)
  }

  return {
    engine: 'native',
    pageCount: opened.pageCount,
    firstPage: { width: opened.pageWidth, height: opened.pageHeight },
    outline: [],
    async renderPage(page, targetWidth) {
      // targetWidth 是容器像素宽；除以第 1 页的点宽得到渲染倍率，夹在 1~4 防 OOM
      const scale = Math.min(4, Math.max(1, targetWidth / opened.pageWidth))
      const rendered = await PdfRenderer.renderPage({ docId, page, scale })
      return {
        url: Capacitor.convertFileSrc(rendered.uri),
        width: rendered.width,
        height: rendered.height,
      }
    },
    close: cleanup,
  }
}

/** 计算「按容器宽度显示 + 额外旋转」的 viewport。 */
function pageViewport(page: any, targetWidth: number, rotation = 0) {
  const raw = page.getViewport({ scale: 1, rotation: 0 })
  const absolute = ((Number(page.rotate) || 0) + rotation + 360) % 360
  // 旋转 90/270 后，决定显示宽度的是原始页高
  const basis = absolute % 180 === 0 ? raw.width : raw.height
  const scale = Math.min(8, Math.max(0.1, targetWidth / Math.max(1, basis)))
  return page.getViewport({ scale, rotation: absolute })
}

// ---------- pdf.js 实现 ----------

async function openPdfjs(bytes: Uint8Array): Promise<PdfHandle> {
  // 传给 pdf.js 前复制一份：它可能会转移（transfer）底层缓冲区
  const data = bytes.slice()
  const task = pdfjsLib.getDocument({ data })
  let doc: Awaited<typeof task.promise>
  let firstViewport: { width: number; height: number }
  try {
    doc = await task.promise
    const first = await doc.getPage(1)
    firstViewport = first.getViewport({ scale: 1 })
    first.cleanup()
  } catch (error) {
    await task.destroy().catch(() => undefined)
    throw error
  }

  return {
    engine: 'pdfjs',
    pageCount: doc.numPages,
    firstPage: { width: firstViewport.width, height: firstViewport.height },
    outline: await readOutline(doc, await doc.getOutline().catch(() => null)),
    async renderPage(page, targetWidth, rotation = 0) {
      const p = await doc.getPage(page + 1) // pdf.js 的页码从 1 开始
      const viewport = pageViewport(p, targetWidth, rotation)
      const canvas = document.createElement('canvas')
      canvas.width = Math.floor(viewport.width)
      canvas.height = Math.floor(viewport.height)
      const ctx = canvas.getContext('2d')
      if (!ctx) throw new Error('canvas 不可用')
      try {
        await p.render({ canvasContext: ctx, viewport }).promise
        return { canvas, width: canvas.width, height: canvas.height }
      } finally {
        p.cleanup()
      }
    },
    async renderTextLayer(
      page: number,
      targetWidth: number,
      container: HTMLElement,
      rotation = 0,
      isCurrent?: () => boolean,
    ): Promise<void> {
      const p = await doc.getPage(page + 1)
      const viewport = pageViewport(p, targetWidth, rotation)
      try {
        const content = await p.getTextContent()
        if (isCurrent && !isCurrent()) return
        // 文本层是透明的，字体只影响"透明文字的度量"，也就是选区和搜索高亮的位置。
        // pdf.js 给的是 sans-serif/serif 这类泛型，浏览器会落到各平台默认字体
        // （Windows 中文环境常是微软雅黑，行高 1.35），选区的背景框因此比实际
        // 文字高出好几像素。这里换成度量稳定的具体字体，让选区贴合文字。
        for (const style of Object.values(content.styles || {}) as any[]) {
          const family = String(style?.fontFamily || '')
          if (/^\s*sans-serif\s*$/i.test(family)) {
            style.fontFamily = 'Arial, "Helvetica Neue", Helvetica, sans-serif'
          } else if (/^\s*serif\s*$/i.test(family)) {
            style.fontFamily = '"Times New Roman", Times, serif'
          } else if (/^\s*monospace\s*$/i.test(family)) {
            style.fontFamily = '"Courier New", Courier, monospace'
          }
        }
        // 先渲染到游离节点，再一次性替换：
        // 文本层是分片异步追加的，若直接写进可见容器，
        // 缩放时新旧两次渲染会交错，出现两套偏移的透明文字，
        // 选中时就能看到"文字被分成两块"。
        const holder = document.createElement('div')
        holder.style.setProperty('--scale-factor', String(viewport.scale))
        const textLayer = new pdfjsLib.TextLayer({
          textContentSource: content,
          container: holder,
          viewport,
        })
        await textLayer.render()
        if (isCurrent && !isCurrent()) return
        container.style.setProperty('--scale-factor', String(viewport.scale))
        container.dataset.pdfScale = String(viewport.scale)
        container.dataset.pdfWidth = String(viewport.width)
        container.replaceChildren(...Array.from(holder.children))
      } finally {
        p.cleanup()
      }
    },
    async getPageText(page) {
      const p = await doc.getPage(page + 1)
      try {
        const content = await p.getTextContent()
        return content.items
          .map((item: any) => (typeof item.str === 'string' ? item.str : ''))
          .join(' ')
      } finally {
        p.cleanup()
      }
    },
    async close() {
      await doc.destroy()
    },
  }
}

// ---------- 对外入口 ----------

/** 同一句柄内串行渲染 / 降级 / 关闭，关闭请求后不再启动排队的绘制。 */
export async function openPdf(bytes: Uint8Array): Promise<PdfHandle> {
  // 保留未转移的原始数据，单页原生渲染失败时无需重新下载。
  let source: Uint8Array | null = bytes.slice()
  let native: PdfHandle | null = null
  let fallback: PdfHandle | null = null
  if (nativeAvailable()) {
    try {
      native = await openNative(source)
    } catch {
      // 插件缺失或打开失败，直接使用备用引擎。
    }
  }
  if (!native) fallback = await openPdfjs(source)
  let active = (native ?? fallback)!
  // 原生引擎没有目录/文本层/旋转渲染接口，按需开一份 pdf.js 文档补这些能力；
  // 普通页仍由原生渲染，只有旋转页和文本层会走 aux。
  let auxDoc: PdfHandle | null = null
  let closed = false
  let queue: Promise<void> = Promise.resolve()
  let closing: Promise<void> | null = null
  const assertOpen = () => {
    if (closed) throw new Error('PDF 已关闭')
  }
  const ensureAux = async (): Promise<PdfHandle> => {
    if (!source) throw new Error('PDF 已关闭')
    if (!auxDoc) auxDoc = await openPdfjs(source)
    return auxDoc
  }

  return {
    get engine() { return active.engine },
    get pageCount() { return active.pageCount },
    get firstPage() { return active.firstPage },
    get outline() { return active.outline },
    async loadOutline() {
      if (active.outline.length) return active.outline
      return (await ensureAux()).outline
    },
    async renderTextLayer(page, targetWidth, container, rotation = 0, isCurrent) {
      const doc = active.renderTextLayer ? active : await ensureAux()
      await doc.renderTextLayer?.(page, targetWidth, container, rotation, isCurrent)
    },
    async getPageText(page) {
      const doc = active.getPageText ? active : await ensureAux()
      return doc.getPageText ? doc.getPageText(page) : ''
    },
    renderPage(page, targetWidth, rotation = 0) {
      const result = queue.then(async () => {
        assertOpen()
        const rotated = ((rotation % 360) + 360) % 360 !== 0
        const target = active.engine === 'native' && rotated ? await ensureAux() : active
        try {
          const rendered = await target.renderPage(page, targetWidth, rotation)
          assertOpen()
          return rendered
        } catch (error) {
          assertOpen()
          if (target !== native) throw error
          fallback = await openPdfjs(source!)
          assertOpen()
          active = fallback
          const rendered = await active.renderPage(page, targetWidth, rotation)
          assertOpen()
          return rendered
        }
      })
      // 队列不因某一页失败而中断；关闭等待所有在途操作退出。
      queue = result.then(() => undefined, () => undefined)
      return result
    },
    close() {
      if (closing) return closing
      closed = true
      closing = queue.then(async () => {
        await Promise.all([
          native?.close().catch(() => undefined),
          fallback?.close().catch(() => undefined),
          auxDoc?.close().catch(() => undefined),
        ])
        source = null
        native = null
        fallback = null
        auxDoc = null
      })
      return closing
    },
  }
}

/** 原生渲染是否抛过密码错误（用于区分「要密码」和「文件坏了」）。 */
export function isPasswordError(e: unknown): boolean {
  const code = (e as { code?: string })?.code
  return code === 'PASSWORD' || (e instanceof Error && /password/i.test(e.message))
}
