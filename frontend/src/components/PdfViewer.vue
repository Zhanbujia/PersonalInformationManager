<template>
  <!-- 全屏时挂到 body，避免被右侧预览卡的 sticky 层叠上下文困住（侧栏/顶栏会压在上面） -->
  <Teleport to="body" :disabled="!fs">
  <div class="pdfv" :class="{ fs, inReader }">
    <div v-if="state === 'loading' && showLoadingTip" class="pdfv-tip">{{ loadingLabel || '正在加载 PDF…' }}</div>

    <div v-else-if="state === 'password'" class="pdfv-tip">
      该 PDF 有密码保护，请在电脑上先解除密码后重新上传。
      <div class="pdfv-tip-actions"><button class="btn sm" @click="retry">重试</button></div>
    </div>

    <div v-else-if="state === 'error'" class="pdfv-tip">
      无法预览：{{ errorMessage }}
      <div class="pdfv-tip-actions"><button class="btn sm" @click="retry">重试</button></div>
    </div>

    <template v-else>
      <!-- 工具栏：两行布局，PDF 工具独占一行，不与标签区挤压 -->
      <div v-if="fs || inReader" class="pdfv-topbar">
        <button
          class="btn sm pdfv-side-toggle"
          :class="{ on: sidebarOpen }"
          aria-label="目录与缩略图"
          :aria-pressed="sidebarOpen"
          @click="toggleSidebar"
        >
          <AppIcon name="list" :size="14" />
          目录
        </button>
        <span class="pdfv-pagenav">
          <input
            v-model="pageInput"
            type="number"
            min="1"
            :max="pageCount"
            inputmode="numeric"
            aria-label="跳转到页码"
            @change="jumpFromInput"
            @keydown.enter.prevent="jumpFromInput"
          />
          <span>/ {{ pageCount }}</span>
        </span>
        <button class="btn sm" aria-label="缩小" @click="zoomBy(1 / 1.25)">－</button>
        <span class="pdfv-zoom">{{ Math.round(scale * 100) }}%</span>
        <button class="btn sm" aria-label="放大" @click="zoomBy(1.25)">＋</button>
        <button class="btn sm" @click="fitWidth">适应宽度</button>
        <button class="btn sm" @click="rotatePage">旋转 {{ rotation }}°</button>
        <button class="btn sm" :disabled="printing" @click="printPdf">
          {{ printing ? '打印中…' : '打印' }}
        </button>
        <button class="btn sm" @click="download">下载</button>
        <button v-if="fs" class="btn sm" @click="setFs(false)">退出全屏</button>
      </div>

      <aside v-if="sidebarOpen" class="pdfv-side">
        <div class="pdfv-side-tabs" role="tablist" aria-label="PDF 目录">
          <button :class="{ on: sideTab === 'outline' }" @click="setSideTab('outline')">目录</button>
          <button :class="{ on: sideTab === 'thumbs' }" @click="setSideTab('thumbs')">缩略图</button>
          <button :class="{ on: sideTab === 'search' }" @click="setSideTab('search')">搜索</button>
        </div>
        <div v-if="sideTab === 'outline'" class="pdfv-side-body">
          <div v-if="outlineLoading" class="pdfv-side-empty">正在读取目录…</div>
          <ul v-else-if="flatOutline.length" class="pdfv-outline">
            <li v-for="(o, i) in flatOutline" :key="`${o.title}-${i}`">
              <button
                :class="{ on: cur + 1 === o.page }"
                :style="{ paddingLeft: 10 + o.depth * 14 + 'px' }"
                :disabled="!o.page"
                :title="o.title"
                @click="o.page && goToPage(o.page)"
              >
                <span class="pdfv-outline-title">{{ o.title }}</span>
                <span v-if="o.page" class="pdfv-outline-page">{{ o.page }}</span>
              </button>
            </li>
          </ul>
          <div v-else class="pdfv-side-empty">这份 PDF 没有目录</div>
        </div>
        <div v-else-if="sideTab === 'thumbs'" class="pdfv-side-body pdfv-thumbs">
          <button
            v-for="(p, i) in pages"
            :key="i"
            class="pdfv-thumb"
            :class="{ on: cur === i }"
            @click="goToPage(i + 1)"
          >
            <span class="pdfv-thumb-frame" :style="{ aspectRatio: pageRatio(i) }">
              <img v-if="thumbSrc(i)" :src="thumbSrc(i)" :alt="`第 ${i + 1} 页缩略图`" />
              <span v-else class="pdfv-thumb-placeholder">{{ i + 1 }}</span>
            </span>
            <span class="pdfv-thumb-no">{{ i + 1 }}</span>
          </button>
        </div>
        <div v-else class="pdfv-side-body pdfv-search">
          <div class="pdfv-search-box">
            <input
              ref="searchInputEl"
              v-model="searchQuery"
              type="search"
              placeholder="搜索全文…"
              aria-label="搜索 PDF 全文"
              @input="onSearchInput"
              @keydown.enter.prevent="runSearch"
            />
            <button class="btn sm" @click="runSearch">搜索</button>
          </div>
          <div v-if="searchLoading" class="pdfv-side-empty">正在搜索全部页面…</div>
          <div v-else-if="searchResults.length" class="pdfv-search-results">
            <div class="pdfv-search-count">找到 {{ searchResults.length }} 页匹配</div>
            <button
              v-for="r in searchResults"
              :key="r.page"
              :class="{ on: cur + 1 === r.page }"
              @click="goToPage(r.page)"
            >
              <span class="pdfv-search-page">第 {{ r.page }} 页</span>
              <span class="pdfv-search-snippet">{{ r.snippet }}</span>
            </button>
          </div>
          <div v-else-if="searchQuery.trim()" class="pdfv-side-empty">没有找到匹配内容</div>
          <div v-else class="pdfv-side-empty">输入关键词，查找所有页面</div>
        </div>
      </aside>

      <!-- 连续页面流：捏合缩放靠容器宽度变化实现，平移交给原生滚动 -->
      <div
        ref="scrollEl"
        class="pdfv-scroll"
        :class="{ 'with-side': sidebarOpen }"
        style="touch-action: pan-x pan-y"
        @scroll.passive="onScroll"
        @pointerdown="onPointerDown"
        @pointermove="onPointerMove"
        @pointerup="onPointerUp"
        @pointercancel="onPointerUp"
        @wheel="onWheel"
      >
        <div class="pdfv-flow" :style="{ width: scale * 100 + '%' }">
          <div
            v-for="(p, i) in pages"
            :key="i"
            class="pdfv-page"
            :data-idx="i"
            :style="{ aspectRatio: pageRatio(i) }"
            :ref="(el) => onPageEl(i, el)"
          >
            <div v-if="p.status !== 'ready'" class="pdfv-ph">{{ i + 1 }}</div>
            <img
              v-else-if="p.url"
              :src="p.url"
              class="pdfv-img"
              :alt="`第 ${i + 1} 页`"
            />
            <div
              v-else
              class="pdfv-canvas-host"
              :ref="(el) => setCanvasHost(i, el)"
            />
            <div class="pdfv-text-layer" :ref="(el) => onTextEl(i, el)" />
          </div>
        </div>
      </div>

      <!-- 非全屏的页码浮标（阅读器内已有工具栏页码，不再重复） -->
      <div v-if="!fs && !inReader" class="pdfv-float">{{ cur + 1 }} / {{ pageCount }}</div>
    </template>
  </div>
  </Teleport>
</template>

<script setup lang="ts">
/**
 * 手机上的 PDF 预览（连续滚动版）。
 *
 * - 双引擎：原生 PdfRenderer 优先，失败自动落到 pdf.js（见 native/pdf.ts）。
 * - 页面一页接一页排成竖向长列表，往下滑就是读；IntersectionObserver
 *   懒渲染当前页 ±1，滚远的页卸载，31 页的文档也吃不满内存。
 * - 缩放：双指捏合 / 双击 / Ctrl+滚轮 / 按钮。实现方式是把页面流容器宽度
 *   变成 scale*100%，缩放后的平移直接用原生滚动，不自己维护位移状态。
 * - 全屏：组件内自己覆盖整屏（fixed），带页码/缩放/退出栏；横屏靠
 *   resize 重渲染适配，不清空已打开的文档。
 */
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import { downloadFile, fetchBytesCached } from '@/api/client'
import { openPdf, type PdfHandle, type PdfOutlineItem } from '@/native/pdf'
import { pushBackLayer } from '@/native/back'

const props = defineProps<{
  fileId: string
  fileName?: string
  /** 自定义取流地址；Office 转换预览会传 /items/{id}/preview.pdf */
  srcPath?: string
  /** 转换类预览的加载文案，避免 Word 用户误以为在等 PDF */
  loadingLabel?: string
  /** 标签切回时恢复到的页码（1 基） */
  initialPage?: number
  /** 页码内更细的滚动位置 */
  initialScrollTop?: number
  /** 嵌在全屏阅读器里：显示完整工具栏、撑满高度，但不启用 Teleport+fixed 的独立 fs */
  inReader?: boolean
}>()
const emit = defineEmits<{
  (e: 'page-change', page: number): void
  (e: 'scroll-state', state: { top: number; page: number }): void
}>()

const fetchPath = (): string => props.srcPath || `/items/${props.fileId}/file`

interface PageView {
  status: 'idle' | 'loading' | 'ready'
  url?: string
  ratio?: number // 高/宽
  request?: number
}

const state = ref<'loading' | 'ready' | 'password' | 'error'>('loading')
/** 加载提示延迟出现：命中缓存时通常 100ms 内就绪，闪一下文字比不显示更烦。 */
const showLoadingTip = ref(false)
let loadingTipTimer: number | undefined
function scheduleLoadingTip(): void {
  window.clearTimeout(loadingTipTimer)
  showLoadingTip.value = false
  loadingTipTimer = window.setTimeout(() => {
    if (state.value === 'loading') showLoadingTip.value = true
  }, 500)
}
const errorMessage = ref('')
const pageCount = ref(0)
const pages = ref<PageView[]>([])
const cur = ref(0)
const scale = ref(1)
const fs = ref(false)
const pageInput = ref('1')
const sidebarOpen = ref(false)
const sideTab = ref<'outline' | 'thumbs' | 'search'>('outline')
const outline = ref<PdfOutlineItem[]>([])
const outlineLoading = ref(false)
const outlineLoaded = ref(false)
const thumbUrls = ref<Record<number, string>>({})
const rotation = ref(0)
const printing = ref(false)
const searchQuery = ref('')
const searchResults = ref<{ page: number; snippet: string }[]>([])
const searchLoading = ref(false)
const searchInputEl = ref<HTMLInputElement | null>(null)
const pageTexts = new Map<number, string>()

const scrollEl = ref<HTMLElement | null>(null)
const canvasHosts: Record<number, HTMLElement | null> = {}
const textEls: Record<number, HTMLElement | null> = {}
const pageEls: (HTMLElement | null)[] = []

let handle: PdfHandle | null = null
let io: IntersectionObserver | null = null
let renderQueue: Promise<void> = Promise.resolve()
const rendering = new Set<number>()
let generation = 0
let renderGeneration = 0
let disposed = false
let disposeBackLayer: (() => void) | null = null
let thumbRun = 0
let textGeneration = 0
/** 每页文本层渲染序号：用于丢弃过期的异步结果 */
const textRuns: Record<number, number> = {}
let searchRun = 0
let searchTimer = 0

// ---------- 打开 / 关闭 ----------

async function load(): Promise<void> {
  if (disposed) return
  // release 同步使旧任务失效；后续关闭只操作捕获的旧句柄。
  const closing = release()
  const current = generation
  const valid = () => !disposed && current === generation
  state.value = 'loading'
  scheduleLoadingTip()
  errorMessage.value = ''
  cur.value = 0
  initialRestored = false
  scale.value = 1
  pageInput.value = '1'
  sidebarOpen.value = false
  sideTab.value = 'outline'
  outline.value = []
  outlineLoading.value = false
  outlineLoaded.value = false
  thumbUrls.value = {}
  rotation.value = 0
  printing.value = false
  searchQuery.value = ''
  searchResults.value = []
  searchLoading.value = false
  pageTexts.clear()
  textGeneration++
  searchRun++
  window.clearTimeout(searchTimer)
  thumbRun++
  try {
    await closing
    if (!valid()) return
    const bytes = await fetchBytesCached(fetchPath())
    if (!valid()) return
    const opened = await openPdf(bytes)
    if (!valid()) {
      await opened.close()
      return
    }
    handle = opened
    pageCount.value = opened.pageCount
    pages.value = Array.from({ length: opened.pageCount }, () => ({ status: 'idle' as const }))
    state.value = 'ready'
    await nextTick()
    if (!valid()) return
    setupObserver()
    rememberAnchor()
    ensureAround(0, 2)
    // 阅读器（全屏遮罩）里默认展开目录；普通内联预览不动侧栏
    if (props.inReader || fs.value) openOutlineOnOpen()
    const initial = Math.min(opened.pageCount - 1, Math.max(0, (props.initialPage || 1) - 1))
    const initialTop = Math.max(0, props.initialScrollTop || 0)
    const applyTop = () => {
      if (valid() && scrollEl.value && initialTop > 0) scrollEl.value.scrollTop = initialTop
    }
    if (initial > 0) {
      ensureAround(initial, 2)
      await nextTick()
      window.setTimeout(() => {
        if (valid() && scrollEl.value) scrollToPage(initial, false)
        applyTop()
        initialRestored = true
        if (valid()) {
          emit('page-change', initial + 1)
          emit('scroll-state', { top: initialTop, page: initial + 1 })
        }
        window.setTimeout(applyTop, 180)
      }, 80)
    } else {
      initialRestored = true
      if (initialTop > 0) {
        window.setTimeout(applyTop, 80)
        window.setTimeout(applyTop, 240)
      }
    }
  } catch (e) {
    if (!valid()) return
    const err = e as { name?: string; code?: string; message?: string }
    if (err?.name === 'PasswordException' || err?.code === 'PASSWORD' || /password/i.test(err?.message ?? '')) {
      state.value = 'password'
    } else {
      state.value = 'error'
      errorMessage.value = err?.message || '未知错误'
    }
  }
}

function release(): Promise<void> {
  generation++
  renderGeneration++
  restoreVersion++
  window.cancelAnimationFrame(restoreFrame)
  restoring = false
  readingAnchor = null
  layoutKey = ''
  window.clearTimeout(resizeTimer)
  window.clearTimeout(scrollTimer)
  io?.disconnect()
  io = null
  rendering.clear()
  renderQueue = Promise.resolve()
  const previous = handle
  handle = null
  pages.value = []
  pageCount.value = 0
  outline.value = []
  outlineLoaded.value = false
  outlineLoading.value = false
  thumbUrls.value = {}
  pageTexts.clear()
  textGeneration++
  searchRun++
  window.clearTimeout(searchTimer)
  for (const el of Object.values(textEls)) el?.replaceChildren()
  thumbRun++
  Object.keys(canvasHosts).forEach((k) => delete canvasHosts[Number(k)])
  pageEls.length = 0
  return previous?.close().catch(() => undefined) ?? Promise.resolve()
}

function retry(): void {
  void load()
}

// ---------- 懒渲染 ----------

function pageRatio(i: number): string {
  // CSS aspect-ratio 是「宽 / 高」；内部统一存 h/w
  const r = pages.value[i]?.ratio
  if (r && r > 0) return String(1 / r)
  const fw = handle?.firstPage
  if (!fw || fw.width <= 0 || fw.height <= 0) return '0.707'
  const base = fw.height / fw.width
  const display = rotation.value % 180 === 90 ? 1 / base : base
  return String(1 / display)
}

function containerWidth(): number {
  const w = scrollEl.value?.clientWidth ?? 0
  const width = pageEls[cur.value]?.getBoundingClientRect().width || (w > 100 ? w : 360) * scale.value
  return width * Math.min(2, window.devicePixelRatio || 1)
}

function enqueueRender(i: number): void {
  const target = pages.value[i]
  const doc = handle
  if (!doc || !target || target.status !== 'idle' || rendering.has(i)) return
  const current = generation
  const revision = renderGeneration
  const request = (target.request ?? 0) + 1
  target.request = request
  const validQueue = () => !disposed && current === generation && revision === renderGeneration && handle === doc
  const valid = () => validQueue() && pages.value[i] === target && target.request === request
  rendering.add(i)
  target.status = 'loading'
  renderQueue = renderQueue.then(async () => {
    try {
      if (!valid()) return
      const result = await doc.renderPage(i, containerWidth(), rotation.value)
      if (!valid()) return
      target.ratio = result.height / result.width
      target.url = 'url' in result ? result.url : undefined
      target.status = 'ready'
      if ('canvas' in result) {
        await nextTick()
        if (!valid()) return
        const host = canvasHosts[i]
        if (host) {
          host.replaceChildren(result.canvas)
          const c = result.canvas
          // 运行时插入的元素不吃 scoped 样式，用内联样式。
          c.style.display = 'block'
          c.style.width = '100%'
          c.style.height = 'auto'
          c.style.background = '#fff'
          c.style.borderRadius = '4px'
          c.style.boxShadow = '0 1px 6px rgba(0, 0, 0, 0.12)'
        } else {
          target.status = 'idle'
        }
      }
      if (valid()) void renderTextForPage(i)
    } catch {
      if (valid()) target.status = 'idle'
    } finally {
      // 旧任务不能删除新一代或同页新请求的排队标记。
      if (valid()) rendering.delete(i)
    }
  })
}

function unload(i: number): void {
  const p = pages.value[i]
  if (!p) return
  p.request = (p.request ?? 0) + 1
  rendering.delete(i)
  textRuns[i] = (textRuns[i] ?? 0) + 1
  p.status = 'idle'
  p.url = undefined
  const host = canvasHosts[i]
  if (host) host.replaceChildren()
  textEls[i]?.replaceChildren()
}

function ensureAround(center: number, radius: number): void {
  for (let i = Math.max(0, center - radius); i <= Math.min(pageCount.value - 1, center + radius); i++) {
    enqueueRender(i)
  }
}

function setupObserver(): void {
  io?.disconnect()
  if (!scrollEl.value) return
  const current = generation
  const observer = new IntersectionObserver(
    (entries) => {
      if (disposed || current !== generation || io !== observer) return
      for (const en of entries) {
        if (!en.isIntersecting) continue
        const idx = Number((en.target as HTMLElement).dataset.idx)
        if (!Number.isNaN(idx)) enqueueRender(idx)
      }
    },
    { root: scrollEl.value, rootMargin: '150% 0px' },
  )
  io = observer
  for (const el of pageEls) if (el) observer.observe(el)
}

function setCanvasHost(i: number, el: unknown): void {
  canvasHosts[i] = (el as HTMLElement) ?? null
}

function onTextEl(i: number, el: unknown): void {
  textEls[i] = (el as HTMLElement) ?? null
}

function onPageEl(i: number, el: unknown): void {
  pageEls[i] = (el as HTMLElement) ?? null
}

// ---------- 文本层 / 搜索 ----------

async function renderTextForPage(i: number): Promise<void> {
  const doc = handle
  const el = textEls[i]
  const page = pages.value[i]
  if (!doc || !el || !page || page.status !== 'ready') return
  const width = pageEls[i]?.getBoundingClientRect().width || 0
  if (width <= 0) return
  const gen = textGeneration
  // 每页一个序号：慢的那次渲染回来时直接丢弃，避免新旧两套文字叠在一起。
  const run = (textRuns[i] ?? 0) + 1
  textRuns[i] = run
  const stillCurrent = () =>
    gen === textGeneration && textRuns[i] === run && handle === doc && !disposed
  try {
    await doc.renderTextLayer?.(i, width, el, rotation.value, stillCurrent)
    if (!stillCurrent()) return
    applySearchHighlight(i)
  } catch {
    if (stillCurrent()) el.replaceChildren()
  }
}

/**
 * 缩放时立即把文本层的字号系数同步到新宽度，不等 300ms 后的重绘。
 * 文本层是透明的：字号偏大/偏小不会看出来，但拖动选择时高亮框会和画面错位。
 */
function syncTextLayerScale(): void {
  for (let i = 0; i < pageEls.length; i++) {
    const el = textEls[i]
    const pel = pageEls[i]
    if (!el || !pel) continue
    const baseScale = Number(el.dataset.pdfScale || 0)
    const baseWidth = Number(el.dataset.pdfWidth || 0)
    const width = pel.getBoundingClientRect().width
    if (!(baseScale > 0) || !(baseWidth > 0) || !(width > 0)) continue
    el.style.setProperty('--scale-factor', String((baseScale * width) / baseWidth))
  }
}

async function pageText(i: number): Promise<string> {  const cached = pageTexts.get(i)
  if (cached !== undefined) return cached
  const doc = handle
  if (!doc) return ''
  const text = doc.getPageText ? await doc.getPageText(i) : ''
  if (handle === doc) pageTexts.set(i, text)
  return text
}

async function runSearch(): Promise<void> {
  const q = searchQuery.value.trim()
  const doc = handle
  if (!doc || !q) {
    searchResults.value = []
    searchLoading.value = false
    return
  }
  const run = ++searchRun
  searchLoading.value = true
  searchResults.value = []
  const found: { page: number; snippet: string }[] = []
  try {
    for (let i = 0; i < pageCount.value && found.length < 100; i++) {
      if (run !== searchRun || handle !== doc) return
      const text = (await pageText(i)).replace(/\s+/g, ' ')
      if (run !== searchRun || handle !== doc) return
      const at = text.toLowerCase().indexOf(q.toLowerCase())
      if (at >= 0) {
        const start = Math.max(0, at - 28)
        const end = Math.min(text.length, at + q.length + 48)
        found.push({
          page: i + 1,
          snippet: `${start > 0 ? '…' : ''}${text.slice(start, end)}${end < text.length ? '…' : ''}`,
        })
      }
      if (i % 4 === 0) await new Promise((resolve) => setTimeout(resolve, 0))
    }
    if (run === searchRun && handle === doc) searchResults.value = found
  } finally {
    if (run === searchRun) searchLoading.value = false
  }
}

function onSearchInput(): void {
  window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => void runSearch(), 350)
}

function clearSearchMarks(el: HTMLElement): void {
  el.querySelectorAll('mark.pdfv-hit').forEach((mark) => {
    const parent = mark.parentNode
    if (!parent) return
    while (mark.firstChild) parent.insertBefore(mark.firstChild, mark)
    mark.remove()
  })
}

function applySearchHighlight(i: number): void {
  const el = textEls[i]
  const q = searchQuery.value.trim()
  if (!el) return
  clearSearchMarks(el)
  if (!q) return
  // PDF 文本层经常把一句话拆成多个 span，整串 query 不一定落在同一个文本节点里；
  // 按词高亮，既能看到命中位置，也不会因为跨 span 而完全不高亮。
  const terms = [...new Set(q.split(/\s+/).filter(Boolean))].sort((a, b) => b.length - a.length)
  if (!terms.length) return
  const pattern = new RegExp(`(${terms.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'gi')
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
  const nodes: Text[] = []
  while (walker.nextNode()) {
    const node = walker.currentNode as Text
    if (node.nodeValue && terms.some((t) => node.nodeValue!.toLowerCase().includes(t.toLowerCase()))) {
      nodes.push(node)
    }
  }
  for (const node of nodes) {
    const value = node.nodeValue || ''
    const parts = value.split(pattern)
    if (parts.length < 2) continue
    const frag = document.createDocumentFragment()
    for (const part of parts) {
      if (!part) continue
      if (terms.some((t) => t.toLowerCase() === part.toLowerCase())) {
        const mark = document.createElement('mark')
        mark.className = 'pdfv-hit'
        mark.textContent = part
        frag.appendChild(mark)
      } else {
        frag.appendChild(document.createTextNode(part))
      }
    }
    node.parentNode?.replaceChild(frag, node)
  }
}

// ---------- 目录 / 缩略图 / 页码 ----------

interface FlatOutlineItem {
  title: string
  page: number | null
  depth: number
}

function flattenOutline(items: PdfOutlineItem[], depth = 0, out: FlatOutlineItem[] = []) {
  for (const item of items) {
    out.push({ title: item.title, page: item.page, depth })
    if (item.children.length) flattenOutline(item.children, depth + 1, out)
  }
  return out
}

const flatOutline = computed(() => flattenOutline(outline.value))

function thumbSrc(i: number): string {
  return thumbUrls.value[i] || pages.value[i]?.url || ''
}

async function ensureOutline(): Promise<void> {
  const doc = handle
  if (!doc || outlineLoaded.value || outlineLoading.value) return
  outlineLoading.value = true
  try {
    const items = doc.loadOutline ? await doc.loadOutline() : doc.outline
    if (handle === doc) {
      outline.value = items
      outlineLoaded.value = true
    }
  } catch {
    if (handle === doc) {
      outline.value = []
      outlineLoaded.value = true
    }
  } finally {
    outlineLoading.value = false
  }
}

/**
 * 缩略图不额外开一套 PDF 渲染管线：复用 renderPage 的小尺寸渲染，
 * 串行填；主页面渲染插进来时最多等一张缩略图，不会把查看器卡死。
 */
async function fillThumbs(): Promise<void> {
  const run = ++thumbRun
  const doc = handle
  if (!sidebarOpen.value || sideTab.value !== 'thumbs' || !doc) return
  for (let i = 0; i < pageCount.value; i++) {
    if (run !== thumbRun || !sidebarOpen.value || sideTab.value !== 'thumbs' || handle !== doc) return
    if (thumbUrls.value[i]) continue
    try {
      const result = await doc.renderPage(i, 150, rotation.value)
      if (run !== thumbRun || handle !== doc) return
      thumbUrls.value[i] =
        'canvas' in result ? result.canvas.toDataURL('image/jpeg', 0.72) : result.url
    } catch {
      // 单页缩略图失败不影响整个目录
    }
    await new Promise((resolve) => setTimeout(resolve, 0))
  }
}

function setSideTab(tab: 'outline' | 'thumbs' | 'search'): void {
  sideTab.value = tab
  if (tab === 'outline') void ensureOutline()
  else if (tab === 'thumbs') void fillThumbs()
  else {
    void nextTick(() => searchInputEl.value?.focus())
    if (searchQuery.value.trim()) void runSearch()
  }
}

function toggleSidebar(): void {
  sidebarOpen.value = !sidebarOpen.value
  if (sidebarOpen.value) {
    if (sideTab.value === 'outline') void ensureOutline()
    else if (sideTab.value === 'thumbs') void fillThumbs()
    else {
      void nextTick(() => searchInputEl.value?.focus())
      if (searchQuery.value.trim()) void runSearch()
    }
  } else {
    thumbRun++
  }
  void nextTick(() => onResize())
}

/**
 * 打开阅读器/全屏时默认展开目录。
 *
 * 只在桌面端生效：手机上的侧栏是覆盖式抽屉，默认展开会直接盖住正文。
 * 如果这份 PDF 没有目录，读完目录后自动收起，不白占一块空白。
 */
function openOutlineOnOpen(): void {
  if (typeof window !== 'undefined' && window.matchMedia?.('(max-width: 860px)').matches) return
  if (state.value !== 'ready' || sidebarOpen.value) return
  sideTab.value = 'outline'
  sidebarOpen.value = true
  void nextTick(() => onResize())
  void ensureOutline().then(() => {
    if (sidebarOpen.value && sideTab.value === 'outline' && outlineLoaded.value && !flatOutline.value.length) {
      sidebarOpen.value = false
      thumbRun++
      void nextTick(() => onResize())
    }
  })
}

function scrollToPage(i: number, smooth = true): void {
  const root = scrollEl.value
  const el = pageEls[i]
  if (!root || !el) return
  const top = el.getBoundingClientRect().top - root.getBoundingClientRect().top + root.scrollTop - 10
  root.scrollTo({ top: Math.max(0, top), behavior: smooth ? 'smooth' : 'auto' })
}

function goToPage(page: number): void {
  if (!pageCount.value) return
  const i = Math.min(pageCount.value - 1, Math.max(0, page - 1))
  cur.value = i
  pageInput.value = String(i + 1)
  void nextTick(() => {
    scrollToPage(i)
    applySearchHighlight(i)
  })
}

function jumpFromInput(): void {
  const n = Number.parseInt(pageInput.value, 10)
  if (!Number.isFinite(n)) {
    pageInput.value = String(cur.value + 1)
    return
  }
  goToPage(n)
}

function fitWidth(): void {
  applyScale(1)
}

async function download(): Promise<void> {
  try {
    await downloadFile(
      `/items/${props.fileId}/file`,
      props.fileName || `document-${props.fileId}.pdf`,
    )
  } catch {
    // 下载失败由浏览器的下载提示/控制台体现，不打断阅读
  }
}

function rotatePage(): void {
  rotation.value = (rotation.value + 90) % 360
  void nextTick(() => {
    setupObserver()
    redraw()
  })
}

async function printPdf(): Promise<void> {
  const doc = handle
  if (!doc || printing.value) return
  const win = window.open('', '_blank')
  if (!win) return
  printing.value = true
  win.document.write(
    '<!doctype html><meta charset="utf-8"><title>正在准备打印…</title>' +
      '<body style="font:14px sans-serif;padding:24px;color:#334155">正在准备打印页面…</body>',
  )
  try {
    const images: { url: string; ratio: number }[] = []
    for (let i = 0; i < pageCount.value; i++) {
      const result = await doc.renderPage(i, 1200, rotation.value)
      const url =
        'canvas' in result ? result.canvas.toDataURL('image/jpeg', 0.88) : result.url
      images.push({ url, ratio: result.width / Math.max(1, result.height) })
      await new Promise((resolve) => setTimeout(resolve, 0))
    }
    if (handle !== doc) {
      win.close()
      return
    }
    const pages = images
      .map(
        (im) =>
          `<div class="page"><img src="${im.url}" style="aspect-ratio:${im.ratio}" alt=""></div>`,
      )
      .join('')
    win.document.open()
    win.document.write(`<!doctype html><meta charset="utf-8"><title>打印 PDF</title>
<style>
  @page { size: auto; margin: 0; }
  html, body { margin: 0; padding: 0; background: #fff; }
  .page { page-break-after: always; display: flex; justify-content: center; padding: 10mm 0; }
  .page:last-child { page-break-after: auto; }
  img { display: block; width: 100%; max-width: 100%; height: auto; }
</style><body>${pages}</body>`)
    win.document.close()
    win.focus()
    setTimeout(() => win.print(), 500)
  } finally {
    printing.value = false
  }
}

watch(cur, (v) => {
  pageInput.value = String(v + 1)
})

defineExpose({ toggleFullscreen })

// ---------- 滚动：当前页 + 卸载远处页面 ----------

interface ReadingAnchor {
  page: number
  x: number
  y: number
}

let readingAnchor: ReadingAnchor | null = null
let layoutKey = ''
let restoring = false
let restoreFrame = 0
let restoreVersion = 0
let scrollTimer = 0
let initialRestored = true

function currentLayoutKey(): string {
  const el = scrollEl.value
  return `${window.innerWidth}/${window.innerHeight}/${el?.clientWidth}/${el?.clientHeight}/${scale.value}/${fs.value}/${rotation.value}`
}

function rememberAnchor(): void {
  const el = scrollEl.value
  if (!el || restoring) return
  const page = estimateCurrentPage()
  const rect = pageEls[page]?.getBoundingClientRect()
  if (!rect?.height || !rect.width) return
  const viewport = el.getBoundingClientRect()
  readingAnchor = {
    page,
    x: (viewport.left + el.clientLeft + el.clientWidth / 2 - rect.left) / rect.width,
    y: (viewport.top + el.clientTop + el.clientHeight / 2 - rect.top) / rect.height,
  }
  layoutKey = currentLayoutKey()
  cur.value = page
  if (initialRestored) {
    emit('page-change', page + 1)
    emit('scroll-state', { top: el.scrollTop, page: page + 1 })
  }
}

function restoreAnchor(): void {
  const el = scrollEl.value
  const anchor = readingAnchor
  const rect = anchor && pageEls[anchor.page]?.getBoundingClientRect()
  if (!el || !anchor || !rect?.height) return
  const viewport = el.getBoundingClientRect()
  el.scrollTop += rect.top + rect.height * anchor.y - viewport.top - el.clientTop - el.clientHeight / 2
  el.scrollLeft += rect.left + rect.width * anchor.x - viewport.left - el.clientLeft - el.clientWidth / 2
  cur.value = anchor.page
}

function beginRestore(): void {
  restoring = true
  restoreVersion++
  window.cancelAnimationFrame(restoreFrame)
  window.clearTimeout(scrollTimer)
}

async function finishRestore(): Promise<void> {
  const version = restoreVersion
  const current = generation
  await nextTick()
  if (disposed || version !== restoreVersion || current !== generation) return
  restoreAnchor()
  // 跨两帧屏蔽浏览器滚动锚定、布局钳位和程序 scroll 事件。
  restoreFrame = window.requestAnimationFrame(() => {
    if (disposed || version !== restoreVersion || current !== generation) return
    restoreAnchor()
    restoreFrame = window.requestAnimationFrame(() => {
      if (disposed || version !== restoreVersion || current !== generation) return
      restoreAnchor()
      layoutKey = currentLayoutKey()
      restoring = false
      ensureAround(cur.value, 2)
    })
  })
}

function onScroll(): void {
  const el = scrollEl.value
  if (!el || restoring) return
  // resize 之前可能已收到重排产生的 scroll，不能用变形后的几何覆盖旧锚点。
  if (readingAnchor && layoutKey !== currentLayoutKey()) {
    onResize()
    return
  }
  rememberAnchor()
  window.clearTimeout(scrollTimer)
  scrollTimer = window.setTimeout(unloadFar, 400)
}

function estimateCurrentPage(): number {
  const el = scrollEl.value
  if (!el) return 0
  const midY = el.getBoundingClientRect().top + el.clientHeight / 2
  let nearest = 0
  let distance = Infinity
  for (let i = 0; i < pageEls.length; i++) {
    const pel = pageEls[i]
    if (!pel) continue
    const rect = pel.getBoundingClientRect()
    if (rect.height === 0) continue
    // 中线在页间隙时选最近的页边缘，不再跳到最后一页。
    const d = Math.max(rect.top - midY, midY - rect.bottom, 0)
    if (d < distance) {
      distance = d
      nearest = i
    }
    if (d === 0) break
  }
  return nearest
}

function pageRatioNum(i: number): number {
  const s = pageRatio(i)
  const v = Number(s)
  return v > 0 ? v : 1.414
}

function unloadFar(): void {
  const el = scrollEl.value
  if (!el) return
  const vh = el.clientHeight
  const containerTop = el.getBoundingClientRect().top
  for (let i = 0; i < pageEls.length; i++) {
    const pel = pageEls[i]
    if (!pel) continue
    const rect = pel.getBoundingClientRect()
    if (rect.height === 0) continue
    const relTop = rect.top - containerTop
    if (relTop + rect.height < -1.5 * vh || relTop > vh * 2.5) unload(i)
  }
}

// ---------- 缩放 ----------

function clampScale(v: number): number {
  return Math.min(4, Math.max(1, v))
}

function applyScale(ns: number, anchor?: { x: number; y: number }): void {
  const el = scrollEl.value
  if (!el) return
  ns = clampScale(ns)
  if (Math.abs(ns - scale.value) < 0.001) return
  const prev = scale.value
  const cx = anchor?.x ?? el.clientWidth / 2
  const cy = anchor?.y ?? el.clientHeight / 2
  const prevScrollH = el.scrollHeight
  const rx = (el.scrollLeft + cx) / (el.clientWidth * prev)
  const ry = (el.scrollTop + cy) / Math.max(1, prevScrollH)
  const current = generation
  beginRestore()
  scale.value = ns
  void nextTick(() => {
    if (disposed || current !== generation || scrollEl.value !== el || scale.value !== ns) return
    el.scrollLeft = Math.max(0, rx * el.clientWidth * ns - cx)
    el.scrollTop = Math.max(0, ry * el.scrollHeight - cy)
    syncTextLayerScale()
    // 缩放使用手势锚点；将结果作为随后清晰度重绘的阅读锚点。
    restoring = false
    rememberAnchor()
    onResize()
  })
}

function zoomBy(f: number): void {
  applyScale(scale.value * f)
}

function onWheel(e: WheelEvent): void {
  if (!e.ctrlKey) return
  e.preventDefault()
  const rect = scrollEl.value?.getBoundingClientRect()
  applyScale(
    scale.value * (e.deltaY < 0 ? 1.15 : 1 / 1.15),
    rect ? { x: e.clientX - rect.left, y: e.clientY - rect.top } : undefined,
  )
}

// 双指捏合 / 双击
const pointers = new Map<number, { x: number; y: number }>()
let pinchStartDist = 0
let pinchStartScale = 1
let pinchAnchor: { x: number; y: number } | null = null
let lastTapTime = 0
let lastTapX = 0
let lastTapY = 0

function onPointerDown(e: PointerEvent): void {
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  if (pointers.size === 2) {
    const [a, b] = [...pointers.values()]
    pinchStartDist = Math.hypot(a.x - b.x, a.y - b.y) || 1
    pinchStartScale = scale.value
    const rect = scrollEl.value?.getBoundingClientRect()
    if (rect) {
      pinchAnchor = { x: (a.x + b.x) / 2 - rect.left, y: (a.y + b.y) / 2 - rect.top }
    }
  } else if (pointers.size === 1) {
    const now = Date.now()
    if (now - lastTapTime < 300 && Math.hypot(e.clientX - lastTapX, e.clientY - lastTapY) < 40) {
      const rect = scrollEl.value?.getBoundingClientRect()
      const anchor = rect ? { x: e.clientX - rect.left, y: e.clientY - rect.top } : undefined
      applyScale(scale.value > 1.5 ? 1 : 2, anchor)
      lastTapTime = 0
    } else {
      lastTapTime = now
      lastTapX = e.clientX
      lastTapY = e.clientY
    }
  }
}

function onPointerMove(e: PointerEvent): void {
  if (!pointers.has(e.pointerId)) return
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  if (pointers.size === 2 && pinchStartDist > 0) {
    const [a, b] = [...pointers.values()]
    const dist = Math.hypot(a.x - b.x, a.y - b.y)
    applyScale(pinchStartScale * (dist / pinchStartDist), pinchAnchor ?? undefined)
  }
}

function onPointerUp(e: PointerEvent): void {
  pointers.delete(e.pointerId)
  if (pointers.size < 2) pinchStartDist = 0
}

// ---------- 全屏 ----------

function setFs(v: boolean): void {
  if (disposed || fs.value === v) return
  if (!restoring && layoutKey === currentLayoutKey()) rememberAnchor()
  beginRestore()
  fs.value = v
  if (!v) {
    sidebarOpen.value = false
    thumbRun++
  } else {
    // 进入全屏时默认展开目录（桌面端）
    openOutlineOnOpen()
  }
  disposeBackLayer?.()
  disposeBackLayer = v ? pushBackLayer(() => {
    if (!fs.value) return false
    setFs(false)
    return true
  }) : null
  const current = generation
  void nextTick(() => {
    if (disposed || current !== generation || fs.value !== v) return
    setupObserver()
    redraw()
  })
}

function toggleFullscreen(): void {
  setFs(!fs.value)
}

// ---------- 生命周期 ----------

let resizeTimer = 0
function redraw(): void {
  if (disposed || state.value !== 'ready' || !handle) return
  // 旧队列立即失效；句柄内部队列仍会等待实际在途绘制完成。
  renderGeneration++
  rendering.clear()
  renderQueue = Promise.resolve()
  for (let i = 0; i < pages.value.length; i++) unload(i)
  restoreAnchor()
  ensureAround(cur.value, 2)
  setupObserver()
  void finishRestore()
}

function onResize(): void {
  if (disposed || state.value !== 'ready') return
  beginRestore()
  window.clearTimeout(resizeTimer)
  const current = generation
  resizeTimer = window.setTimeout(() => {
    if (current === generation) redraw()
  }, 300)
}

function onKeydown(e: KeyboardEvent): void {
  if (e.key === 'Escape' && fs.value) {
    setFs(false)
    return
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f' && fs.value) {
    e.preventDefault()
    sidebarOpen.value = true
    setSideTab('search')
  }
}

onMounted(() => {
  void load()
  window.addEventListener('resize', onResize)
  window.addEventListener('keydown', onKeydown)
})

onUnmounted(() => {
  disposed = true
  window.clearTimeout(loadingTipTimer)
  disposeBackLayer?.()
  disposeBackLayer = null
  pointers.clear()
  window.removeEventListener('resize', onResize)
  window.removeEventListener('keydown', onKeydown)
  if (fs.value) document.body.style.overflow = ''
  void release()
})

// 全屏阅读时锁住底页滚动，否则滚轮会带着资料库页面一起动
watch(fs, (v) => {
  document.body.style.overflow = v ? 'hidden' : ''
})

watch(() => [props.fileId, props.srcPath], () => {
  void load()
})
</script>

<style scoped>
.pdfv {
  display: flex;
  flex-direction: column;
  position: relative;
  min-height: 240px;
}
/* 详情页里限制高度，让连续滚动发生在查看器内部（页码才能跟随） */
.pdfv:not(.fs):not(.inReader) {
  height: 68vh;
}
/* 嵌在阅读器里：撑满 reader-body，工具栏固定在顶部，滚动在内部发生 */
.pdfv.inReader {
  height: 100%;
  min-height: 0;
  background: var(--surface);
}
/* 独立全屏的深色浮层工具栏 */
.pdfv-topbar {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  z-index: 5;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  background: rgba(16, 22, 15, 0.92);
  color: #e8ede8;
  flex-wrap: wrap;
}
/* 阅读器内：PDF 工具独占一行，浅色、文档流中，紧凑排布 */
.pdfv.inReader .pdfv-topbar {
  position: static;
  z-index: auto;
  flex-shrink: 0;
  flex-wrap: nowrap;
  overflow-x: auto;
  background: var(--surface-2);
  border-bottom: 1px solid var(--line);
  color: var(--ink);
  padding: 5px 14px;
  gap: 6px;
  min-height: 38px;
}
.pdfv.inReader .pdfv-topbar::-webkit-scrollbar {
  display: none;
}
.pdfv.inReader .pdfv-topbar .btn {
  background: var(--surface);
  color: var(--ink-2);
  border: 1px solid var(--line);
  height: 26px;
  font-size: 11px;
}
.pdfv.inReader .pdfv-topbar .btn:hover {
  border-color: var(--green);
  color: var(--green);
}
.pdfv.inReader .pdfv-side-toggle.on {
  background: var(--green-soft);
  color: var(--green);
  border-color: var(--green);
}
.pdfv.inReader .pdfv-pagenav input {
  width: 40px;
  height: 24px;
  border: 1px solid var(--line);
  border-radius: 5px;
  background: var(--surface);
  color: var(--ink);
  font-size: 11px;
}
.pdfv.inReader .pdfv-pagenav span {
  font-size: 11px;
}
.pdfv.inReader .pdfv-zoom {
  min-width: 40px;
  color: var(--ink-2);
  font-size: 11px;
}
/* ---------- 移动端：工具行不换行、侧栏抽屉化 ---------- */
@media (max-width: 860px) {
  .pdfv.inReader .pdfv-topbar {
    flex-wrap: nowrap;
    overflow-x: auto;
    padding: 4px 8px;
    gap: 5px;
    min-height: 36px;
  }
  .pdfv.inReader .pdfv-topbar .btn.btn.sm {
    height: 24px !important;
    padding: 2px 6px !important;
    min-height: 0 !important;
  }
  .pdfv.inReader .pdfv-topbar .pdfv-pagenav input {
    height: 22px !important;
  }
  /* 次要工具收起，保留目录/页码/缩放；功能在独立全屏(fs)仍完整可用 */
  .pdfv.inReader .pdfv-topbar > .btn:nth-of-type(n + 4),
  .pdfv.inReader .pdfv-topbar > .btn:not(.pdfv-side-toggle):not([aria-label='缩小']):not([aria-label='放大']) {
    display: none;
  }
  .pdfv.inReader .pdfv-side {
    /* 抽屉覆盖，不挤压 PDF 内容 */
    box-shadow: 6px 0 24px -8px rgba(15, 23, 42, 0.45);
    width: min(70vw, 300px);
  }
  .pdfv.inReader .pdfv-scroll.with-side,
  .pdfv.inReader.pdfv-scroll.with-side {
    margin-left: 0 !important;
  }
  .pdfv.inReader .pdfv-side {
    width: min(70vw, 300px) !important;
  }
}
.pdfv.inReader .pdfv-scroll {
  min-height: 0;
}
/* 侧栏覆盖滚动区，顶部让出 PDF 工具行 */
.pdfv.inReader .pdfv-side {
  position: absolute;
  top: 38px;
  bottom: 0;
  left: 0;
  height: auto;
  z-index: 6;
  box-shadow: 4px 0 16px -6px rgba(15, 23, 42, 0.35);
}
.pdfv.inReader .pdfv-scroll.with-side {
  margin-left: 236px;
}
.pdfv.fs {
  position: fixed;
  inset: 0;
  z-index: 300;
  background: #10160f;
  min-height: 0;
}
.pdfv-tip {
  padding: 24px 8px;
  text-align: center;
  font-size: 13px;
  color: var(--muted);
}
.pdfv-tip-actions {
  margin-top: 10px;
  display: flex;
  justify-content: center;
}
.pdfv-topbar {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  z-index: 5;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  background: rgba(16, 22, 15, 0.92);
  color: #e8ede8;
  flex-wrap: wrap;
}
.pdfv-topbar .btn {
  background: rgba(255, 255, 255, 0.12);
  color: #e8ede8;
  border: none;
}
.pdfv-side-toggle.on {
  background: rgba(255, 255, 255, 0.28);
}
.pdfv-pagenav {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12.5px;
  white-space: nowrap;
}
.pdfv-pagenav input {
  width: 48px;
  height: 28px;
  border: 1px solid rgba(255, 255, 255, 0.18);
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.1);
  color: inherit;
  font: inherit;
  text-align: center;
  padding: 0 4px;
}
.pdfv-pagenav input:focus {
  outline: none;
  border-color: rgba(255, 255, 255, 0.55);
}
.pdfv-pagenav input::-webkit-inner-spin-button,
.pdfv-pagenav input::-webkit-outer-spin-button {
  opacity: 0.6;
}
.pdfv-ind,
.pdfv-zoom {
  font-size: 12.5px;
  min-width: 56px;
  text-align: center;
}
.pdfv-side {
  width: 236px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: #1a231c;
  color: #dfe7df;
  border-right: 1px solid rgba(255, 255, 255, 0.08);
}
.fs .pdfv-side {
  position: absolute;
  top: 52px;
  bottom: 0;
  left: 0;
  z-index: 4;
}
.pdfv-side-tabs {
  display: flex;
  flex-shrink: 0;
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
}
.pdfv-side-tabs button {
  flex: 1;
  border: 0;
  background: transparent;
  color: rgba(223, 231, 223, 0.65);
  font: inherit;
  font-size: 12px;
  padding: 10px 4px;
  cursor: pointer;
}
.pdfv-side-tabs button.on {
  color: #fff;
  background: rgba(255, 255, 255, 0.1);
  font-weight: 600;
}
.pdfv-side-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 8px;
}
.pdfv-side-empty {
  padding: 22px 10px;
  font-size: 12px;
  color: rgba(223, 231, 223, 0.55);
  text-align: center;
}
.pdfv-outline {
  list-style: none;
  margin: 0;
  padding: 0;
}
.pdfv-outline button {
  display: flex;
  align-items: baseline;
  gap: 8px;
  width: 100%;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: rgba(223, 231, 223, 0.8);
  font: inherit;
  font-size: 12px;
  line-height: 1.45;
  text-align: left;
  padding: 7px 8px;
  cursor: pointer;
}
.pdfv-outline button:hover,
.pdfv-outline button.on {
  background: rgba(255, 255, 255, 0.1);
  color: #fff;
}
.pdfv-outline button:disabled {
  opacity: 0.42;
  cursor: default;
}
.pdfv-outline-title {
  min-width: 0;
  white-space: normal;
  overflow-wrap: anywhere;
  line-height: 1.4;
}
.pdfv-outline-page {
  margin-left: auto;
  flex-shrink: 0;
  font-size: 10.5px;
  opacity: 0.5;
  font-variant-numeric: tabular-nums;
}
.pdfv-thumbs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  align-content: start;
  gap: 10px;
}
.pdfv-thumb {
  display: flex;
  flex-direction: column;
  gap: 4px;
  border: 0;
  border-radius: 7px;
  padding: 4px;
  background: transparent;
  color: rgba(223, 231, 223, 0.7);
  font: inherit;
  cursor: pointer;
}
.pdfv-thumb:hover,
.pdfv-thumb.on {
  background: rgba(255, 255, 255, 0.1);
  color: #fff;
}
.pdfv-thumb-frame {
  display: block;
  width: 100%;
  background: #fff;
  border-radius: 3px;
  overflow: hidden;
}
.pdfv-thumb-frame img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.pdfv-thumb-placeholder {
  display: grid;
  place-items: center;
  aspect-ratio: 0.707;
  color: rgba(30, 41, 59, 0.4);
  font-size: 14px;
}
.pdfv-thumb-no {
  font-size: 10.5px;
  text-align: center;
  font-variant-numeric: tabular-nums;
}
.pdfv-topbar .btn:last-child {
  margin-left: auto;
}
.pdfv-scroll {
  flex: 1;
  overflow: auto;
  overflow-anchor: none;
  -webkit-overflow-scrolling: touch;
  background: rgba(0, 0, 0, 0.05);
  border-radius: 8px;
  padding: 8px;
}
.fs .pdfv-scroll {
  border-radius: 0;
  background: #10160f;
  padding-top: 52px; /* 给顶栏留出空间 */
}
.fs .pdfv-scroll.with-side {
  margin-left: 236px;
}
.pdfv-flow {
  display: flex;
  flex-direction: column;
  gap: 10px;
  align-items: center;
  margin: 0 auto;
}
.pdfv-page {
  width: 100%;
  position: relative;
  overflow: hidden;
}
.pdfv-ph {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
  color: rgba(0, 0, 0, 0.25);
  background: rgba(255, 255, 255, 0.55);
  border-radius: 4px;
}
.pdfv-img {
  display: block;
  width: 100%;
  height: auto;
  border-radius: 4px;
  box-shadow: 0 1px 6px rgba(0, 0, 0, 0.12);
  background: #fff;
}
.pdfv-canvas-host {
  width: 100%;
}
.pdfv-text-layer {
  position: absolute;
  inset: 0;
  /* pdf.js 会写死 px 宽高；强制跟随页面盒子，缩放时百分比坐标才不会缩到一角 */
  width: 100% !important;
  height: 100% !important;
  z-index: 1;
  overflow: hidden;
  line-height: 1;
  text-align: initial;
  text-size-adjust: none;
  -webkit-text-size-adjust: none;
  transform-origin: 0 0;
  forced-color-adjust: none;
  caret-color: CanvasText;
  pointer-events: none;
  user-select: text;
}
.pdfv-text-layer :deep(span),
.pdfv-text-layer :deep(br) {
  position: absolute;
  white-space: pre;
  transform-origin: 0% 0%;
  pointer-events: auto;
  color: transparent;
  -webkit-text-fill-color: transparent;
  cursor: text;
}
/* pdf.js 用 markedContent 包住带标签的内容：它只是定位锚点，不能参与布局 */
.pdfv-text-layer :deep(span.markedContent) {
  top: 0;
  height: 0;
}
.pdfv-text-layer :deep(span[role='img']) {
  user-select: none;
  pointer-events: none;
}
.pdfv-text-layer :deep(::selection) {
  /* 文本层只是为了"能选中/能搜索"而存在的透明文字：
     选中时浏览器会用系统高亮色把这段文字重新画一遍，于是透明字变成可见，
     和画布上的字差几像素，看起来就是"重影"。这里把选中前景也设成透明，
     只留高亮底色，画面上永远只有画布那一份文字。 */
  background: rgba(37, 99, 235, 0.35);
  color: transparent;
  -webkit-text-fill-color: transparent;
}
.pdfv-text-layer :deep(mark.pdfv-hit) {
  background: rgba(250, 204, 21, 0.55);
  color: transparent;
  -webkit-text-fill-color: transparent;
  border-radius: 2px;
  padding: 0;
}
.pdfv-search-box {
  display: flex;
  gap: 6px;
  margin-bottom: 8px;
}
.pdfv-search-box input {
  flex: 1;
  min-width: 0;
  height: 30px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.08);
  color: #eef2ee;
  font: inherit;
  font-size: 12px;
  padding: 0 8px;
}
.pdfv-search-box input:focus {
  outline: none;
  border-color: rgba(255, 255, 255, 0.5);
}
.pdfv-search-box .btn {
  background: rgba(255, 255, 255, 0.12);
  color: #eef2ee;
  border: none;
  white-space: nowrap;
}
.pdfv-search-count {
  font-size: 11px;
  color: rgba(223, 231, 223, 0.55);
  padding: 0 4px 8px;
}
.pdfv-search-results button {
  display: flex;
  flex-direction: column;
  gap: 3px;
  width: 100%;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: rgba(223, 231, 223, 0.8);
  font: inherit;
  text-align: left;
  padding: 8px;
  cursor: pointer;
}
.pdfv-search-results button:hover,
.pdfv-search-results button.on {
  background: rgba(255, 255, 255, 0.1);
  color: #fff;
}
.pdfv-search-page {
  font-size: 11px;
  font-weight: 600;
  color: #a5b4fc;
}
.pdfv-search-snippet {
  font-size: 11.5px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.pdfv-float {
  position: absolute;
  right: 12px;
  bottom: 12px;
  z-index: 4;
  font-size: 12px;
  padding: 4px 10px;
  border-radius: 999px;
  background: rgba(16, 22, 15, 0.75);
  color: #e8ede8;
}
</style>
