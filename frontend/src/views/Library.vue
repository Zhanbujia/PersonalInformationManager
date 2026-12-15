<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import PdfViewer from '@/components/PdfViewer.vue'
import ImageViewer from '@/components/ImageViewer.vue'
import SheetViewer from '@/components/SheetViewer.vue'
import MindMapViewer from '@/components/MindMapViewer.vue'
import MarkdownText from '@/components/MarkdownText.vue'
import MarkdownPreview from '@/components/MarkdownPreview.vue'
import Pager from '@/components/Pager.vue'
import { fetchBlobUrl, http } from '@/api/client'
import { pushBackLayer } from '@/native/back'
import { isNativeApp } from '@/api/endpoint'
import { loadReading, saveReading } from '@/native/reading'
import { useAuthStore } from '@/stores/auth'
import { useLibraryStore } from '@/stores/library'
import type { UploadBatch } from '@/stores/library'
import type { Collection, CollectionSummary, LibraryFile, LibraryPage } from '@/types'

const store = useLibraryStore()
const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const mobileQuery = window.matchMedia('(max-width: 860px)')
const isMobile = ref(mobileQuery.matches)
const moreOpen = ref(false)
const editDirty = computed(() => editingParsed.value && editText.value !== previewText.value)
let discardPrompt: Promise<boolean> | undefined

async function allowLeaveEdit(): Promise<boolean> {
  if (previewSaving.value) {
    ElMessage.info('正文正在保存，请稍后再操作')
    return false
  }
  if (!editDirty.value) return true
  if (!discardPrompt) {
    discardPrompt = ElMessageBox.confirm('解析正文尚未保存，确定放弃修改？', '未保存的修改', {
      confirmButtonText: '放弃修改',
      cancelButtonText: '继续编辑',
      closeOnClickModal: false,
      closeOnPressEscape: false,
    }).then(() => true, () => false).finally(() => { discardPrompt = undefined })
  }
  return discardPrompt
}

onBeforeRouteLeave(() => allowLeaveEdit())

function onBeforeUnload(event: BeforeUnloadEvent): void {
  if (!editDirty.value && !previewSaving.value) return
  event.preventDefault()
  event.returnValue = ''
}

function onViewportChange(event: MediaQueryListEvent): void {
  isMobile.value = event.matches
  if (event.matches) {
    previewPinned.value = false
    addTabOpen.value = false
  } else {
    railOpen.value = false
    moreOpen.value = false
  }
}

function resetSearch(): void {
  store.q = ''
  store.ext = ''
}

const selected = ref<LibraryFile | null>(null)
const previewText = ref('')
const previewLoading = ref(false)
const previewSaving = ref(false)
const editingParsed = ref(false)
const editText = ref('')
const fullscreen = ref(false)
const closePreviewOnFullscreenExit = ref(false)
/** 从卡片全屏按钮进入时，预览卡只用于挂载查看器，不先亮出来 */
const preparingFullscreen = ref(false)
/** 预览支持多标签；固定后不再显示蒙层，可以继续点文件开新标签 */
const previewTabs = ref<LibraryFile[]>([])
const previewPinned = ref(false)
const addTabOpen = ref(false)
const addQuery = ref('')
const addResults = ref<LibraryFile[]>([])
const addLoading = ref(false)
const addInputRef = ref<HTMLInputElement | null>(null)
let addSearchTimer: number | undefined
let addSearchSeq = 0

async function loadAddResults(): Promise<void> {
  const seq = ++addSearchSeq
  const query = addQuery.value
  addLoading.value = true
  try {
    const p = new URLSearchParams()
    p.set('limit', '30')
    if (addQuery.value.trim()) p.set('q', addQuery.value.trim())
    const page = await http.get<LibraryPage>(`/library/files?${p.toString()}`)
    if (seq !== addSearchSeq || query !== addQuery.value || !addTabOpen.value) return
    const openIds = new Set(previewTabs.value.map((tab) => tab.id))
    addResults.value = page.items.filter((f) => !openIds.has(f.id))
  } catch {
    if (seq === addSearchSeq && query === addQuery.value) addResults.value = []
  } finally {
    if (seq === addSearchSeq) addLoading.value = false
  }
}

function toggleAddTab(): void {
  addTabOpen.value = !addTabOpen.value
  if (!addTabOpen.value) return
  addQuery.value = ''
  void loadAddResults()
  void nextTick(() => addInputRef.value?.focus())
}

function scheduleAddSearch(): void {
  ++addSearchSeq
  window.clearTimeout(addSearchTimer)
  addSearchTimer = window.setTimeout(() => void loadAddResults(), 180)
}

function addFullscreenTab(f: LibraryFile): void {
  addTabOpen.value = false
  addQuery.value = ''
  void openFile(f, { keepFullscreen: true })
}

type PreviewMode = 'original' | 'parsed'
interface TabScrollMemory {
  body: Record<PreviewMode, number>
  readerBody: Record<PreviewMode, number>
  iframe: number
  readerIframe: number
  pdfPage: number
  pdfTop: number
}
const scrollMemory = new Map<string, TabScrollMemory>()
const tabModes = new Map<string, PreviewMode>()
const previewBodyRef = ref<HTMLElement | null>(null)
const originalFrameRef = ref<HTMLIFrameElement | null>(null)
const readerBodyRef = ref<HTMLElement | null>(null)
const readerFrameRef = ref<HTMLIFrameElement | null>(null)
let suppressScrollSave = false
let restoreVersion = 0

function memoryFor(id: string): TabScrollMemory {
  let m = scrollMemory.get(id)
  if (!m) {
    const stored = loadReading(auth.user?.id || '', id)
    m = {
      body: { original: stored?.body.original ?? 0, parsed: stored?.body.parsed ?? 0 },
      readerBody: {
        original: stored?.readerBody.original ?? 0,
        parsed: stored?.readerBody.parsed ?? 0,
      },
      iframe: stored?.iframe ?? 0,
      readerIframe: stored?.readerIframe ?? 0,
      pdfPage: stored?.pdfPage ?? 1,
      pdfTop: stored?.pdfTop ?? 0,
    }
    if (stored?.mode) tabModes.set(id, stored.mode)
    scrollMemory.set(id, m)
  }
  return m
}

/** 阅读位置写盘：防抖，避免滚动时每一帧都碰 localStorage。 */
const readingSaves = new Map<string, number>()
function persistReading(id: string): void {
  window.clearTimeout(readingSaves.get(id))
  readingSaves.set(id, window.setTimeout(() => {
    readingSaves.delete(id)
    flushReading(id)
  }, 500))
}

function flushReading(id: string): void {
  const userId = auth.user?.id
  const m = scrollMemory.get(id)
  if (!userId || !m) return
  saveReading(userId, id, {
    body: { ...m.body },
    readerBody: { ...m.readerBody },
    iframe: m.iframe,
    readerIframe: m.readerIframe,
    pdfPage: m.pdfPage,
    pdfTop: m.pdfTop,
    mode: selected.value?.id === id ? previewMode.value : tabModes.get(id),
  })
}

function flushAllReading(): void {
  for (const [id, timer] of readingSaves) {
    window.clearTimeout(timer)
    readingSaves.delete(id)
    flushReading(id)
  }
}
type ViewerView = { toggleFullscreen: () => void }
const pdfViewerRef = ref<ViewerView | null>(null)
const imageViewerRef = ref<ViewerView | null>(null)
const sheetViewerRef = ref<ViewerView | null>(null)
const mindViewerRef = ref<ViewerView | null>(null)

/** 文件类预览用查看器自带的全屏（带缩放/页码），文本类仍走通用阅读遮罩 */
function onFullscreenClick(): void {
  if (editingParsed.value || previewSaving.value) {
    ElMessage.info('请先保存或取消编辑，再进入全屏阅读')
    return
  }
  // 从预览头部点最大化时，退出后仍回到预览；从卡片全屏按钮进入时由调用方置 true
  closePreviewOnFullscreenExit.value = false
  if (previewMode.value === 'parsed') {
    enterReader()
    return
  }
  switch (originalKind.value) {
    case 'pdf':
    case 'ppt':
    case 'docx':
      // PDF 引擎自己的 fs 是 fixed 在预览卡内部，层级会被预览卡压住；
      // 统一走阅读器全屏，才能盖住预览卡并使用顶部标签。
      enterReader()
      return
    case 'image':
      imageViewerRef.value?.toggleFullscreen()
      return
    case 'sheet':
      sheetViewerRef.value?.toggleFullscreen()
      return
    case 'mind':
      mindViewerRef.value?.toggleFullscreen()
      return
    default:
      enterReader()
  }
}

function enterReader(): void {
  const id = selected.value?.id
  if (id) {
    const mem = memoryFor(id)
    mem.readerBody[previewMode.value] = previewBodyRef.value?.scrollTop ?? mem.body[previewMode.value]
    mem.readerIframe = mem.iframe
  }
  moreOpen.value = false
  fullscreen.value = true
  if (selected.value) void restoreScrollFor(selected.value.id, openSeq)
}

// ---- 原文 / 解析 切换 ----
// 默认显示原文（上传的原始文件），可切到「解析」看抽取的文本。
// 原文按类型分三档：iframe 原生渲染（pdf/html）、文本原样（md/txt/csv/…）、
// office 浏览器渲染不了（docx/xlsx/pptx，引导下载）。
const previewMode = ref<'original' | 'parsed'>('original')
const originalUrl = ref('')
const originalText = ref('')
/** Markdown 原文按渲染后显示，别把 # 和 ** 当纯文本摊开 */
const isMarkdown = computed(() => {
  const e = (selected.value?.fileExt || '').toLowerCase()
  return e === '.md' || e === '.markdown'
})
const originalLoading = ref(false)

const IFRAME_EXTS = new Set(['.html', '.htm'])
const TEXT_EXTS = new Set(['.md', '.markdown', '.txt', '.csv', '.tsv', '.json', '.log', '.yaml', '.yml', '.xml'])
const IMAGE_EXTS = new Set(['.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.heic', '.heif'])
const SHEET_EXTS = new Set(['.xlsx', '.xls', '.csv', '.tsv'])
const MIND_EXTS = new Set(['.xmind', '.mm'])
const OFFICE_EXTS = new Set(['.docx', '.xlsx', '.pptx'])

/** 原生壳里不要试图用 iframe 打开 PDF：Android WebView 没有 PDF 插件，只会白屏 */
const nativeApp = isNativeApp()

type PreviewKind =
  | 'pdf'   // PDF：原生 PdfRenderer + pdf.js 兜底
  | 'ppt'   // PPT：服务端转 PDF 后复用 PDF 阅读器
  | 'docx'  // Word：mammoth 转 HTML
  | 'sheet' // Excel / CSV：SheetJS 渲染表格
  | 'image' // 图片：缩放查看
  | 'mind'  // 思维导图：解析成大纲
  | 'iframe'
  | 'text'
  | 'none'

const originalKind = computed<PreviewKind>(() => {
  const e = (selected.value?.fileExt || '').toLowerCase()
  if (e === '.pdf') return 'pdf'
  if (e === '.pptx' || e === '.ppt' || e === '.doc') return 'ppt' // 服务端转 PDF 保版式
  if (e === '.docx') return 'docx' // mammoth 还原文字排版，可复制
  if (SHEET_EXTS.has(e)) return 'sheet'
  if (IMAGE_EXTS.has(e)) return 'image'
  if (MIND_EXTS.has(e)) return 'mind'
  if (IFRAME_EXTS.has(e)) return 'iframe'
  if (TEXT_EXTS.has(e)) return 'text'
  return 'none'
})

const readerPlain = computed(
  () =>
    previewMode.value === 'original' &&
    ['iframe', 'pdf', 'ppt', 'docx'].includes(originalKind.value),
)


/** 这些类型由各自查看器自己取流，不用 loadOriginal 再拉一遍 */
const SELF_LOADING: PreviewKind[] = ['pdf', 'ppt', 'docx', 'sheet', 'image', 'mind']

function revokeOriginal() {
  if (originalUrl.value) {
    URL.revokeObjectURL(originalUrl.value)
    originalUrl.value = ''
  }
  originalText.value = ''
}

/**
 * sandbox 不放开 allow-same-origin 时，iframe 里的 `#anchor` 导航会被浏览器拒绝
 * （blob URL 下表现为 "Not allowed to load local resource"）。这段注入脚本只接管
 * 文档内锚点点击，改用 scrollIntoView，既恢复目录跳转，又不把应用登录态暴露给 HTML。
 */
const PREVIEW_ANCHOR_FIX = `<script>
(function () {
  document.addEventListener('click', function (event) {
    var node = event.target;
    if (node && node.nodeType !== 1) node = node.parentElement;
    var link = node && node.closest ? node.closest('a[href^="#"]') : null;
    if (!link) return;
    var id = link.getAttribute('href').slice(1);
    var target = id && document.getElementById(id);
    if (!target) return;
    event.preventDefault();
    target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    try { history.replaceState(null, '', '#' + id); } catch (e) {}
  }, true);

  var scrollTimer = 0;
  function sendScroll() {
    var top = window.scrollY || document.documentElement.scrollTop || document.body.scrollTop || 0;
    try {
      parent.postMessage({ type: 'pim-preview-scroll', top: top }, '*');
    } catch (e) {}
  }
  function scheduleScroll() {
    window.clearTimeout(scrollTimer);
    scrollTimer = window.setTimeout(sendScroll, 60);
  }
  window.addEventListener('scroll', scheduleScroll, { passive: true });
  document.addEventListener('scroll', scheduleScroll, { passive: true, capture: true });
  var lastScroll = -1;
  window.setInterval(function () {
    var top = window.scrollY || document.documentElement.scrollTop || document.body.scrollTop || 0;
    if (top === lastScroll) return;
    lastScroll = top;
    sendScroll();
  }, 120);
  window.addEventListener('message', function (event) {
    var data = event.data;
    if (!data || data.type !== 'pim-preview-scroll-restore') return;
    var top = Math.max(0, Number(data.top) || 0);
    var html = document.documentElement;
    var body = document.body;
    var prevHtml = html.style.scrollBehavior;
    var prevBody = body.style.scrollBehavior;
    // 文档常见 html{scroll-behavior:smooth}，恢复位置必须瞬时，不能播放滚动动画。
    html.style.scrollBehavior = 'auto';
    body.style.scrollBehavior = 'auto';
    window.scrollTo(0, top);
    html.scrollTop = top;
    body.scrollTop = top;
    requestAnimationFrame(function () {
      window.scrollTo(0, top);
      html.scrollTop = top;
      body.scrollTop = top;
    });
    window.setTimeout(function () {
      html.style.scrollBehavior = prevHtml;
      body.style.scrollBehavior = prevBody;
    }, 60);
  });
})();
<\/script>`

function injectPreviewAnchorFix(source: string): string {
  return /<\/body\s*>/i.test(source)
    ? source.replace(/<\/body\s*>/i, `${PREVIEW_ANCHOR_FIX}</body>`)
    : source + PREVIEW_ANCHOR_FIX
}

async function loadOriginal(f: LibraryFile) {
  revokeOriginal()
  originalLoading.value = false
  // 自取流的类型（PDF/Office/图片/表格/导图）不在这里重复拉，避免一次几百兆的请求
  if (originalKind.value === 'none' || SELF_LOADING.includes(originalKind.value)) return
  originalLoading.value = true
  try {
    const url = await fetchBlobUrl(`/items/${f.id}/file`)
    if (selected.value?.id !== f.id) {
      URL.revokeObjectURL(url)
      return
    }
    const blob = await (await fetch(url)).blob()
    if (selected.value?.id !== f.id) {
      URL.revokeObjectURL(url)
      return
    }
    if (originalKind.value === 'iframe') {
      const source = await blob.text()
      if (selected.value?.id !== f.id) {
        URL.revokeObjectURL(url)
        return
      }
      originalUrl.value = URL.createObjectURL(
        new Blob([injectPreviewAnchorFix(source)], { type: 'text/html;charset=utf-8' }),
      )
    } else {
      originalText.value = await blob.text()
    }
    URL.revokeObjectURL(url)
  } catch {
    // 原文拿不到就停在空态，不弹错误打断阅读
  } finally {
    if (selected.value?.id === f.id) originalLoading.value = false
  }
}

// 数据类文本（csv/json/yaml…）保持等宽原样预览；其余按 Markdown 渲染
const RICH_EXTS = new Set(['.md', '.markdown', '.txt', '.html', '.htm'])
const isRichText = computed(() => {
  const e = (selected.value?.fileExt || '').toLowerCase()
  return RICH_EXTS.has(e) || e === ''
})

const fileInput = ref<HTMLInputElement | null>(null)
const dragOver = ref(false)
const accept =
  '.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.png,.jpg,.jpeg,.webp,.gif,.bmp,.heic,.heif,.xmind,.mm,.txt,.md,.markdown,.csv,.tsv,.json,.log,.yaml,.yml,.html,.htm,.xml'

const extOptions = [
  { value: '', label: '全部类型' },
  { value: '.pdf', label: 'PDF' },
  { value: '.docx', label: 'Word' },
  { value: '.xlsx', label: 'Excel' },
  { value: '.pptx', label: 'PPT' },
  { value: '.md', label: 'Markdown' },
  { value: '.txt', label: '文本' },
]

const currentName = computed(() => {
  const f = store.collectionFilter
  if (!f) return '全部文件'
  if (f === 'uncategorized') return '未分类'
  return store.collections.find((c) => c.id === f)?.name || '文件夹'
})

// ---- 分类树 ----
const collapsed = ref<Set<string>>(new Set())
// 当前展开操作菜单的分类 id（悬停出现的「⋯」点开后，避免鼠标移开时触发按钮消失）
const openMenuId = ref<string | null>(null)

function onMenuVisibleChange(visible: boolean, id: string) {
  if (visible) openMenuId.value = id
  else if (openMenuId.value === id) openMenuId.value = null
}

// 分类「⋯」菜单的统一入口：用菜单而不是悬停并排的多个小按钮，
// 避免鼠标扫过列表时误触「改名 / 删除」这类操作。
function onCollectionCommand(cmd: string, node: Collection) {
  if (cmd === 'consolidate') void openConsolidate(node)
  else if (cmd === 'sub') void newSubFolder(node)
  else if (cmd === 'rename') void renameFolder(node)
  else if (cmd === 'delete') void removeFolder(node)
}

interface TreeNode {
  node: Collection
  children: TreeNode[]
}
const tree = computed<TreeNode[]>(() => {
  const map = new Map<string, TreeNode>()
  store.collections.forEach((c) => map.set(c.id, { node: c, children: [] }))
  const roots: TreeNode[] = []
  store.collections.forEach((c) => {
    const item = map.get(c.id)!
    if (c.parentId && map.has(c.parentId)) map.get(c.parentId)!.children.push(item)
    else roots.push(item)
  })
  const sortRec = (nodes: TreeNode[]) => {
    nodes.sort((a, b) => a.node.name.localeCompare(b.node.name, 'zh'))
    nodes.forEach((n) => sortRec(n.children))
  }
  sortRec(roots)
  return roots
})

// 按展开状态扁平化成可渲染列表（含缩进深度）
const renderList = computed<{ node: Collection; depth: number }[]>(() => {
  const out: { node: Collection; depth: number }[] = []
  const walk = (nodes: TreeNode[], depth: number) => {
    for (const n of nodes) {
      out.push({ node: n.node, depth })
      if (n.children.length && !collapsed.value.has(n.node.id)) {
        walk(n.children, depth + 1)
      }
    }
  }
  walk(tree.value, 0)
  return out
})

const moveOptions = computed(() => renderList.value)

const breadcrumb = computed<string[]>(() => {
  const f = store.collectionFilter
  if (!f || f === 'uncategorized') return []
  return store.collections.find((c) => c.id === f)?.path || []
})

/** 手机上的分类按钮文案：面包屑比单个名字更能说明"我在哪一层" */
const breadcrumbText = computed(() =>
  breadcrumb.value.length ? breadcrumb.value.join(' / ') : currentName.value,
)

/**
 * 移动端分类抽屉。手机上分类树会把整屏占满、把文件挤到下面，
 * 所以窄屏把它收进底部弹出层；桌面这份状态不参与渲染之外的任何逻辑。
 */
const railOpen = ref(false)

function isCollapsed(id: string) {
  return collapsed.value.has(id)
}
function toggleExpand(id: string) {
  const s = new Set(collapsed.value)
  if (s.has(id)) s.delete(id)
  else s.add(id)
  collapsed.value = s
}

let timer: number | undefined

// 详情浮层是组件内部状态，返回键看不见它——注册一层，让返回先关详情再谈路由
let disposeBackLayer: (() => void) | undefined

onMounted(() => {
  disposeBackLayer = pushBackLayer(closeTopLayer)
  mobileQuery.addEventListener('change', onViewportChange)
  window.addEventListener('beforeunload', onBeforeUnload)
  window.addEventListener('pagehide', flushAllReading)
  window.addEventListener('message', onPreviewMessage)
  store
    .refresh()
    .then(() => openFromQuery())
    .catch((e) => ElMessage.error((e as Error).message))
  timer = window.setInterval(() => {
    if (!document.hidden && !store.loading && store.files.some((f) => f.analysisStatus === 'pending' || f.analysisStatus === 'running')) {
      store.fetchFiles(true, true).catch(() => void 0)
    }
  }, 4000)
  window.addEventListener('keydown', onKeydown)
})
onUnmounted(() => {
  ++addSearchSeq
  disposeBackLayer?.()
  flushAllReading()
  mobileQuery.removeEventListener('change', onViewportChange)
  window.removeEventListener('beforeunload', onBeforeUnload)
  window.removeEventListener('pagehide', flushAllReading)
  window.clearTimeout(debounce)
  window.clearTimeout(addSearchTimer)
  window.clearInterval(timer)
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('message', onPreviewMessage)
  revokeOriginal()
})

function closeTopLayer(): boolean {
  if (discardPrompt || document.querySelector('.el-message-box__wrapper:not([style*="display: none"])')) return true
  if (moreOpen.value) { moreOpen.value = false; return true }
  if (summaryOpen.value) { summaryOpen.value = false; return true }
  if (railOpen.value) { railOpen.value = false; return true }
  if (addTabOpen.value) { addTabOpen.value = false; return true }
  if (fullscreen.value) { void exitReader(); return true }
  if (selected.value) { void closePreview(); return true }
  return false
}

async function exitReader(): Promise<void> {
  if (!(await allowLeaveEdit())) return
  fullscreen.value = false
}

function onKeydown(e: KeyboardEvent) {
  if (e.key !== 'Escape' || e.defaultPrevented) return
  if (closeTopLayer()) e.preventDefault()
}

watch(fullscreen, (open) => {
  if (!open) {
    addTabOpen.value = false
    moreOpen.value = false
    const id = selected.value?.id
    if (id) {
      const mem = memoryFor(id)
      mem.body[previewMode.value] = mem.readerBody[previewMode.value]
      mem.iframe = mem.readerIframe
      void restoreScrollFor(id, openSeq)
    }
  }
  if (open || !closePreviewOnFullscreenExit.value) return
  closePreviewOnFullscreenExit.value = false
  closePreview()
})

let debounce: number | undefined
watch(
  () => store.q,
  () => {
    window.clearTimeout(debounce)
    store.invalidateFiles()
    store.filePage = 1
    debounce = window.setTimeout(() => store.fetchFiles(true).catch(() => void 0), 320)
  },
)
watch(() => store.ext, () => {
  store.filePage = 1
  void store.fetchFiles(true).catch(() => void 0)
})

function selectFilter(f: string | null) {
  store.collectionFilter = f
  store.filePage = 1
  // 手机上选完就收起分类层，直接看到文件
  railOpen.value = false
  store.fetchFiles(true).catch((e) => ElMessage.error((e as Error).message))
}

async function onFilePage(page: number): Promise<void> {
  await store.fetchFilePage(page)
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

async function onFilePageSize(size: number): Promise<void> {
  await store.fetchFilePage(1, size)
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

const uploadMode = ref<'parse' | 'store'>('parse')
const largeOpen = ref(false)
const pendingLarge = ref<File[]>([])
/** 超过这个大小的文件解析要几分钟，先问一句再决定要不要解析。 */
const LARGE_FILE_BYTES = 20 * 1024 * 1024

function pickFiles(mode: 'parse' | 'store' = 'parse') {
  if (store.uploading) return
  uploadMode.value = mode
  fileInput.value?.click()
}

async function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  if (!files.length) return
  if (uploadMode.value === 'parse' && files.some((f) => f.size > LARGE_FILE_BYTES)) {
    pendingLarge.value = files
    largeOpen.value = true
    return
  }
  await doUpload(files, uploadMode.value)
}

async function startLargeUpload(mode: 'parse' | 'store') {
  const files = pendingLarge.value
  largeOpen.value = false
  pendingLarge.value = []
  if (files.length) await doUpload(files, mode)
}

function onUploadCommand(cmd: string) {
  pickFiles(cmd === 'store' ? 'store' : 'parse')
}

const pendingLargeLabel = computed(() => {
  const files = pendingLarge.value
  if (!files.length) return ''
  const biggest = files.reduce((a, b) => (a.size >= b.size ? a : b))
  const mb = (biggest.size / 1024 / 1024).toFixed(1)
  return files.length === 1
    ? `「${biggest.name}」约 ${mb} MB`
    : `${files.length} 个文件，最大「${biggest.name}」约 ${mb} MB`
})

function onDrop(e: DragEvent) {
  dragOver.value = false
  const files = Array.from(e.dataTransfer?.files || [])
  if (files.length) doUpload(files)
}

function reportUpload(batch: UploadBatch) {
  if (!store.uploadBatch) return
  const parts = [
    batch.ok ? `成功 ${batch.ok}` : '',
    batch.dup ? `重复 ${batch.dup}` : '',
    batch.failed ? `失败 ${batch.failed}` : '',
    batch.cancelled ? `已取消 ${batch.cancelled}` : '',
    batch.notAttempted ? `未发送 ${batch.notAttempted}` : '',
  ].filter(Boolean)
  const message = parts.length
    ? `${store.uploadBatch?.skipAnalysis ? '上传结束（未解析）' : '上传结束'}：${parts.join('，')}`
    : '上传结束'
  if (batch.failed || batch.cancelled) ElMessage.warning(message)
  else ElMessage.success(message)
  if (batch.refreshError) ElMessage.warning(batch.refreshError)
  if (batch.ok) store.importPanelOpen = true
}

const batchOpen = ref(false)
const uploadProgressText = computed(() => {
  const b = store.uploadBatch
  if (!b) return '正在上传…'
  const total = b.bytesTotal || 0
  const done = (b.bytesDone || 0) + (b.currentLoaded || 0)
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0
  const index = b.currentIndex || 1
  const count = b.currentCount || b.results.length || 0
  return `正在上传 ${index}/${count} · ${pct}%`
})
/** 只有需要用户注意（失败/取消/进行中）时才占用一行；纯成功或纯重复只用 toast。 */
const showBatchStrip = computed(() => {
  const b = store.uploadBatch
  if (!b) return false
  return store.uploading || b.failed > 0 || b.cancelled > 0 || b.notAttempted > 0
})
const batchSummary = computed(() => {
  const b = store.uploadBatch
  if (!b) return ''
  const total = b.results.length
  const parts = [
    b.ok ? `成功 ${b.ok}` : '',
    b.dup ? `重复 ${b.dup}` : '',
    b.failed ? `失败 ${b.failed}` : '',
    b.cancelled ? `已取消 ${b.cancelled}` : '',
  ].filter(Boolean)
  return `本批 ${total} 个文件${b.skipAnalysis ? '（仅上传，未解析）' : ''}${parts.length ? `：${parts.join(' · ')}` : ''}`
})

const STATUS_TEXT: Record<string, string> = {
  ok: '成功',
  dup: '重复',
  failed: '失败',
  cancelled: '已取消',
  'not attempted': '未发送',
}

function dismissBatch() {
  store.clearUploadBatch()
  batchOpen.value = false
}

async function doUpload(files: File[], mode: 'parse' | 'store' = uploadMode.value) {
  try {
    uploadMode.value = mode
    reportUpload(
      await store.uploadFiles(files, store.collectionFilter, { skipAnalysis: mode === 'store' }),
    )
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function retryFailedUploads() {
  try {
    const batch = await store.retryFailedUploads()
    if (batch) reportUpload(batch)
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function newRootFolder() {
  const { value } = await ElMessageBox.prompt('给分类起个名字', '新建分类', {
    inputPlaceholder: '如：合同 / 论文 / 会议纪要',
    confirmButtonText: '创建',
    cancelButtonText: '取消',
  }).catch(() => ({ value: '' }))
  const name = (value || '').trim()
  if (!name) return
  try {
    await store.createCollection(name, null)
    ElMessage.success('已创建')
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function newSubFolder(parent: Collection) {
  const { value } = await ElMessageBox.prompt(`在「${parent.name}」下新建子分类`, '新建子分类', {
    inputPlaceholder: '如：2026 季度',
    confirmButtonText: '创建',
    cancelButtonText: '取消',
  }).catch(() => ({ value: '' }))
  const name = (value || '').trim()
  if (!name) return
  try {
    await store.createCollection(name, parent.id)
    // 新建后确保父节点是展开状态
    const s = new Set(collapsed.value)
    s.delete(parent.id)
    collapsed.value = s
    ElMessage.success('已创建子分类')
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function renameFolder(c: Collection) {
  const { value } = await ElMessageBox.prompt('新的分类名', '重命名分类', {
    inputValue: c.name,
    confirmButtonText: '保存',
    cancelButtonText: '取消',
  }).catch(() => ({ value: '' }))
  const name = (value || '').trim()
  if (!name || name === c.name) return
  try {
    await store.renameCollection(c.id, name)
    ElMessage.success('已重命名')
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function removeFolder(c: Collection) {
  const tip = c.hasChildren
    ? `删除分类「${c.name}」？它有子分类，会一并删除；里面的文件会移到「未分类」。`
    : `删除分类「${c.name}」？里面的文件会移到「未分类」，不会被删除。`
  try {
    await ElMessageBox.confirm(tip, '删除分类', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await store.deleteCollection(c.id)
    if (store.collectionFilter === c.id) store.collectionFilter = null
    ElMessage.success('已删除')
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

// ---- 整合（分类综述）----
const summaryOpen = ref(false)
const summaryLoading = ref(false)
const summaryData = ref<CollectionSummary | null>(null)
const summaryId = ref<string | null>(null)

async function openConsolidate(c: Collection) {
  summaryId.value = c.id
  summaryOpen.value = true
  summaryLoading.value = true
  summaryData.value = null
  try {
    const s = await store.fetchSummary(c.id)
    summaryData.value = s
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    summaryLoading.value = false
  }
}

async function runConsolidate() {
  if (!summaryId.value) return
  summaryLoading.value = true
  try {
    const s = await store.consolidate(summaryId.value)
    summaryData.value = s
    ElMessage.success('整合完成')
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    summaryLoading.value = false
  }
}

let openSeq = 0

function onPreviewScroll(e: Event): void {
  const id = selected.value?.id
  if (!id || suppressScrollSave) return
  memoryFor(id).body[previewMode.value] = (e.currentTarget as HTMLElement).scrollTop
  persistReading(id)
}

function onPdfPage(page: number): void {
  const id = selected.value?.id
  if (!id || suppressScrollSave) return
  memoryFor(id).pdfPage = Math.max(1, page)
  persistReading(id)
}

function onPdfScroll(state: { top: number; page: number }): void {
  const id = selected.value?.id
  if (!id || suppressScrollSave) return
  const mem = memoryFor(id)
  mem.pdfPage = Math.max(1, state.page)
  mem.pdfTop = Math.max(0, state.top)
  persistReading(id)
}

function onReaderScroll(e: Event): void {
  const id = selected.value?.id
  if (!id || suppressScrollSave) return
  memoryFor(id).readerBody[previewMode.value] = (e.currentTarget as HTMLElement).scrollTop
  persistReading(id)
}

function onPreviewMessage(e: MessageEvent): void {
  const id = selected.value?.id
  if (!id || suppressScrollSave) return
  const data = e.data as { type?: string; top?: number } | null
  if (data?.type !== 'pim-preview-scroll') return
  if (originalFrameRef.value?.contentWindow === e.source) {
    memoryFor(id).iframe = Number(data.top) || 0
    persistReading(id)
    return
  }
  if (readerFrameRef.value?.contentWindow === e.source) {
    memoryFor(id).readerIframe = Number(data.top) || 0
    persistReading(id)
  }
}

function restoreIframeScroll(): void {
  const id = selected.value?.id
  const top = id ? memoryFor(id).iframe : 0
  originalFrameRef.value?.contentWindow?.postMessage(
    { type: 'pim-preview-scroll-restore', top },
    '*',
  )
}

function restoreReaderIframeScroll(): void {
  const id = selected.value?.id
  const top = id ? memoryFor(id).readerIframe : 0
  readerFrameRef.value?.contentWindow?.postMessage(
    { type: 'pim-preview-scroll-restore', top },
    '*',
  )
}

async function restoreScrollFor(id: string, seq: number): Promise<void> {
  const mem = memoryFor(id)
  const rv = ++restoreVersion
  const apply = () => {
    if (rv !== restoreVersion || seq !== openSeq || selected.value?.id !== id) return
    const body = previewBodyRef.value
    if (body) body.scrollTop = mem.body[previewMode.value] || 0
    if (readerBodyRef.value) {
      readerBodyRef.value.scrollTop = mem.readerBody[previewMode.value] || 0
    }
    if (originalKind.value === 'iframe') {
      originalFrameRef.value?.contentWindow?.postMessage(
        { type: 'pim-preview-scroll-restore', top: mem.iframe },
        '*',
      )
      readerFrameRef.value?.contentWindow?.postMessage(
        { type: 'pim-preview-scroll-restore', top: mem.readerIframe },
        '*',
      )
    }
  }
  suppressScrollSave = true
  await nextTick()
  apply()
  window.setTimeout(apply, 80)
  window.setTimeout(() => {
    apply()
    if (rv === restoreVersion) suppressScrollSave = false
  }, 260)
}

async function setPreviewMode(mode: PreviewMode): Promise<void> {
  if (previewMode.value === mode) return
  if (!(await allowLeaveEdit())) return
  editingParsed.value = false
  const id = selected.value?.id
  if (id) tabModes.set(id, mode)
  previewMode.value = mode
  if (id) {
    persistReading(id)
    void restoreScrollFor(id, openSeq)
  }
}

function activateTab(f: LibraryFile): void {
  if (selected.value?.id === f.id) return
  void openFile(f, { keepFullscreen: fullscreen.value })
}

async function closeTab(id: string): Promise<void> {
  if (selected.value?.id === id && !(await allowLeaveEdit())) return
  if (selected.value?.id === id) editingParsed.value = false
  const idx = previewTabs.value.findIndex((t) => t.id === id)
  if (idx < 0) return
  flushReading(id)
  previewTabs.value.splice(idx, 1)
  scrollMemory.delete(id)
  tabModes.delete(id)
  if (selected.value?.id !== id) return
  const next = previewTabs.value[idx] ?? previewTabs.value[idx - 1]
  if (next) void openFile(next, { keepFullscreen: fullscreen.value })
  else closePreview()
}

async function closePreview(): Promise<void> {
  if (!(await allowLeaveEdit())) return
  const leaving = selected.value?.id
  if (leaving) flushReading(leaving)
  editingParsed.value = false
  moreOpen.value = false
  closePreviewOnFullscreenExit.value = false
  openSeq++
  preparingFullscreen.value = false
  fullscreen.value = false
  previewTabs.value = []
  previewPinned.value = false
  scrollMemory.clear()
  tabModes.clear()
  selected.value = null
  previewText.value = ''
  originalLoading.value = false
  revokeOriginal()
}

async function openFile(f: LibraryFile, opts: { keepFullscreen?: boolean } = {}) {
  if (!(await allowLeaveEdit())) return false
  moreOpen.value = false
  const seq = ++openSeq
  const prev = selected.value
  if (prev && prev.id !== f.id) {
    tabModes.set(prev.id, previewMode.value)
    flushReading(prev.id)
  }
  const existing = previewTabs.value.findIndex((t) => t.id === f.id)
  if (isMobile.value) {
    previewTabs.value = [f]
    previewPinned.value = false
  } else if (existing < 0) previewTabs.value.push(f)
  else previewTabs.value[existing] = f
  suppressScrollSave = true
  selected.value = f
  if (!opts.keepFullscreen) fullscreen.value = false
  previewText.value = ''
  previewMode.value = tabModes.get(f.id) ?? 'original'
  editingParsed.value = false
  void loadOriginal(f)
  previewLoading.value = true
  try {
    const full = await store.getFile(f.id)
    if (seq !== openSeq) return
    previewText.value = full.bodyMd || ''
  } catch {
    if (seq === openSeq) previewText.value = ''
  } finally {
    if (seq === openSeq) previewLoading.value = false
  }
  if (seq === openSeq) void restoreScrollFor(f.id, seq)
}

function viewerReadyForFullscreen(): boolean {
  switch (originalKind.value) {
    case 'pdf':
    case 'ppt':
    case 'docx':
      return !!pdfViewerRef.value
    case 'image':
      return !!imageViewerRef.value
    case 'sheet':
      return !!sheetViewerRef.value
    case 'mind':
      return !!mindViewerRef.value
    default:
      return true
  }
}

/** 卡片全屏按钮：先确保选中并挂载查看器，再直接进入全屏。 */
async function openFileFullscreen(f: LibraryFile) {
  if (!(await allowLeaveEdit())) return
  editingParsed.value = false
  const ext = (f.fileExt || '').toLowerCase()
  if (['.pdf', '.ppt', '.pptx', '.doc', '.docx'].includes(ext)) {
    const hadPreview = !!selected.value
    // 直接挂载阅读器，避免先在隐藏预览中创建一次 PDF 引擎。
    closePreviewOnFullscreenExit.value = false
    fullscreen.value = true
    if (selected.value?.id !== f.id) await openFile(f, { keepFullscreen: true })
    if (selected.value?.id !== f.id) return
    enterReader()
    closePreviewOnFullscreenExit.value = !hadPreview
    return
  }
  // 静默挂载：预览卡只负责把查看器组件挂上，避免用户看到“预览闪一下再全屏”
  preparingFullscreen.value = true
  const hadTabs = previewTabs.value.length > 0
  if (selected.value?.id !== f.id) await openFile(f)
  if (selected.value?.id !== f.id) { preparingFullscreen.value = false; return }
  // 卡片点击可能还在走 openFile，查看器要等一两个渲染帧才挂上 ref。
  for (let attempt = 0; attempt < 8; attempt++) {
    await nextTick()
    await new Promise((resolve) => setTimeout(resolve, 50))
    if (viewerReadyForFullscreen()) {
      onFullscreenClick()
      preparingFullscreen.value = false
      closePreviewOnFullscreenExit.value = !hadTabs
      return
    }
  }
  // 查看器迟迟没挂上时退回通用全屏遮罩，至少不让点击无反应。
  fullscreen.value = true
  preparingFullscreen.value = false
  closePreviewOnFullscreenExit.value = !hadTabs
}

/**
 * 单击立即预览；全屏走卡片右上角独立按钮 / 预览头部最大化。
 * 不再用 250ms 延迟等双击：单双击混在一起既会先闪预览，也容易和快速点击抢状态。
 */
function onFileClick(f: LibraryFile): void {
  void openFile(f)
}

/** 从问一句的生成卡片跳过来时带 ?open=<itemId>，直接打开那个文件 */
async function openFromQuery() {
  const id = route.query.open
  if (typeof id !== 'string' || !id) return
  let f = store.files.find((x) => x.id === id)
  if (!f) {
    try {
      const item = await store.getFile(encodeURIComponent(id))
      if (item.kind !== 'file') {
        await router.replace({ name: 'inbox', query: { focus: id } })
        return
      }
      f = { ...item, excerpt: (item.bodyMd || item.rawInput || '').slice(0, 240) }
    } catch {
      ElMessage.error('无法打开文件，可能已删除、无访问权限或网络暂不可用')
      return
    }
  }
  // 打开后清掉参数：否则用户关掉详情再点同一张卡片，地址没变、不会再触发
  void router.replace({ path: '/library' })
  if (!f) {
    ElMessage.warning('这个文件可能已被删除')
    return
  }
  await openFile(f)
}

// 资料库可能被复用（不重新挂载），地址变了也要能直达
watch(
  () => route.query.open,
  (v) => {
    if (typeof v === 'string' && v) void openFromQuery()
  },
)

function startEditParsed() {
  if (previewLoading.value || editingParsed.value || previewSaving.value) return
  moreOpen.value = false
  closePreviewOnFullscreenExit.value = false
  fullscreen.value = false
  previewMode.value = 'parsed'
  editText.value = previewText.value
  editingParsed.value = true
}

async function cancelEditParsed() {
  if (!(await allowLeaveEdit())) return
  editingParsed.value = false
  editText.value = previewText.value
}

async function saveParsed() {
  if (!selected.value || previewSaving.value) return
  previewSaving.value = true
  try {
    const updated = await store.updateParsedText(selected.value.id, editText.value)
    previewText.value = updated.bodyMd
    selected.value = {
      ...selected.value,
      analysisStatus: updated.analysisStatus,
      analysisVersion: updated.analysisVersion,
    }
    editingParsed.value = false
    ElMessage.success('正文已保存，正在重新分析记忆')
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    previewSaving.value = false
  }
}

async function reanalyzeSelected() {
  if (!selected.value) return
  try {
    await store.reanalyze(selected.value.id)
    selected.value = { ...selected.value, analysisStatus: 'pending' }
    ElMessage.success('已加入重新分析队列')
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function renameFile(f: LibraryFile) {
  const { value } = await ElMessageBox.prompt('新的文件名', '重命名', {
    inputValue: f.title || f.fileName || '',
    confirmButtonText: '保存',
    cancelButtonText: '取消',
  }).catch(() => ({ value: '' }))
  const title = (value || '').trim()
  if (!title || title === f.title) return
  try {
    await store.renameFile(f.id, title)
    if (selected.value?.id === f.id) selected.value = { ...selected.value, title }
    ElMessage.success('已重命名')
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function onMoveChange(e: Event) {
  if (!selected.value) return
  const value = (e.target as HTMLSelectElement).value
  try {
    await store.moveFile(selected.value.id, value || null)
    selected.value = { ...selected.value, collectionId: value || null }
    ElMessage.success('已移动')
  } catch (err) {
    ElMessage.error((err as Error).message)
  }
}

async function removeFile(f: LibraryFile) {
  if (selected.value?.id === f.id && !(await allowLeaveEdit())) return
  try {
    await ElMessageBox.confirm(`删除「${f.title || f.fileName}」？`, '删除文件', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await store.removeFile(f.id)
    if (selected.value?.id === f.id) editingParsed.value = false
    const tabIdx = previewTabs.value.findIndex((t) => t.id === f.id)
    if (tabIdx >= 0) previewTabs.value.splice(tabIdx, 1)
    if (selected.value?.id === f.id) {
      const next = previewTabs.value[tabIdx] ?? previewTabs.value[tabIdx - 1]
      if (next) void openFile(next)
      else closePreview()
    }
    ElMessage.success('已删除')
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function download(f: LibraryFile) {
  try {
    await store.download(f.id, f.fileName || f.title || f.id)
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

function formatSize(n?: number | null) {
  if (!n) return '—'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

function formatDate(s: string) {
  return new Date(s).toLocaleString('zh-CN', {
    hour12: false,
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function extLabel(f: LibraryFile) {
  return (f.fileExt || '').replace('.', '').toUpperCase().slice(0, 4) || 'FILE'
}

function typeClass(f: LibraryFile) {
  const e = (f.fileExt || '').toLowerCase()
  if (e === '.pdf') return 'pdf'
  if (e === '.docx') return 'doc'
  if (e === '.xlsx') return 'xls'
  if (e === '.pptx') return 'ppt'
  return 'txt'
}

const STAGE_TEXT: Record<string, string> = {
  extract: '抽取正文',
  normalize: '整理文本',
  analyze: 'AI 分析',
  embed: '向量化',
  link: '建关联',
}

/** 卡片角标：直接用阶段 + 百分比，比笼统的"解析中"更能说明卡在哪 */
function statusText(f: LibraryFile) {
  const stage = f.ingestStage || ''
  if (stage === 'failed' || f.analysisStatus === 'failed') return '解析失败'
  if (stage === 'skipped') return '未解析'
  if (stage && stage !== 'queued' && stage !== 'done') {
    return `${STAGE_TEXT[stage] || '处理中'} ${f.ingestProgress ?? 0}%`
  }
  if (f.analysisStatus === 'pending') return '排队中'
  if (f.analysisStatus === 'running') return '处理中'
  return ''
}

function indent(depth: number) {
  return { paddingLeft: `${isMobile.value ? 10 : 10 + depth * 14}px` }
}

/* ---------------- 多选与批量操作 ---------------- */
const selectMode = ref(false)
const selectedIds = ref(new Set<string>())
const batchBusy = ref(false)
const batchMoveOpen = ref(false)
const batchMoveTarget = ref<string>('')
let pressTimer: number | undefined
let pressFired = false

const batchMoveOptions = computed(() =>
  [...store.collections].sort((a, b) =>
    a.path.join('/').localeCompare(b.path.join('/'), 'zh-CN'),
  ),
)

function enterSelect(id?: string) {
  selectMode.value = true
  if (id) {
    const next = new Set(selectedIds.value)
    next.add(id)
    selectedIds.value = next
  }
}

function exitSelect() {
  selectMode.value = false
  selectedIds.value = new Set()
  batchMoveOpen.value = false
}

function togglePick(id: string) {
  const next = new Set(selectedIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selectedIds.value = next
}

function selectAllPage() {
  selectedIds.value = new Set(store.files.map((f) => f.id))
}

function clearPick() {
  selectedIds.value = new Set()
}

function onPressStart(f: LibraryFile, event: PointerEvent) {
  if (selectMode.value || event.pointerType === 'mouse') return
  pressFired = false
  window.clearTimeout(pressTimer)
  pressTimer = window.setTimeout(() => {
    pressFired = true
    enterSelect(f.id)
  }, 480)
}

function onPressEnd() {
  window.clearTimeout(pressTimer)
  // 长按后可能没有后续 click（比如手指滑走触发 pointercancel），
  // 延迟清标记，避免下一次正常点击被误吞。
  if (pressFired) {
    window.setTimeout(() => { pressFired = false }, 400)
  }
}

function onFileTap(f: LibraryFile) {
  if (pressFired) {
    pressFired = false
    return
  }
  if (selectMode.value) togglePick(f.id)
  else void openFile(f)
}

async function batchDelete() {
  const ids = [...selectedIds.value]
  if (!ids.length || batchBusy.value) return
  try {
    await ElMessageBox.confirm(
      `删除选中的 ${ids.length} 个文件？记录会软删除，解析与引用将不再出现。`,
      '批量删除',
      { confirmButtonText: `删除 ${ids.length} 个`, cancelButtonText: '取消', type: 'warning' },
    )
  } catch { return }
  batchBusy.value = true
  try {
    const result = await store.batchFiles(ids, 'delete')
    if (result.failed.length) {
      ElMessage.warning(`已删除 ${result.updated.length} 个，${result.failed.length} 个未能删除（可能已被删除）`)
    } else {
      ElMessage.success(`已删除 ${result.updated.length} 个文件`)
    }
    const left = new Set(result.failed)
    selectedIds.value = left
    if (!left.size) selectMode.value = false
  } catch (err) {
    ElMessage.error((err as Error).message)
  } finally {
    batchBusy.value = false
  }
}

async function batchMove() {
  const ids = [...selectedIds.value]
  if (!ids.length || batchBusy.value) return
  const target = batchMoveTarget.value || null
  const targetName = target
    ? batchMoveOptions.value.find((c) => c.id === target)?.name || '所选分类'
    : '未分类'
  batchBusy.value = true
  try {
    const result = await store.batchFiles(ids, 'move', target)
    if (result.failed.length) {
      ElMessage.warning(`已移动 ${result.updated.length} 个到「${targetName}」，${result.failed.length} 个失败`)
    } else {
      ElMessage.success(`已移动 ${result.updated.length} 个到「${targetName}」`)
    }
    batchMoveOpen.value = false
    selectedIds.value = new Set(result.failed)
    if (!result.failed.length) selectMode.value = false
  } catch (err) {
    ElMessage.error((err as Error).message)
  } finally {
    batchBusy.value = false
  }
}

function cancelUploads() {
  if (!store.cancelUploads()) return
  ElMessage.info('已取消未发送的文件；已经发出的上传可能仍会入库')
}
</script>

<template>
  <div class="library" :class="{ 'with-preview': !!selected }">
    <!-- 左侧：分类树（手机上是底部弹出层） -->
    <div v-if="railOpen" class="rail-mask" @click="railOpen = false" />
    <aside class="rail card" :class="{ open: railOpen }">
      <div class="rail-head">
        <span class="rail-head-title">选择分类</span>
        <button class="icon-btn sm" aria-label="收起分类" @click="railOpen = false">
          <AppIcon name="x" :size="14" />
        </button>
      </div>
      <button class="btn primary new-folder" @click="newRootFolder">＋ 新建分类</button>

      <button class="rail-item" :class="{ on: !store.collectionFilter }" @click="selectFilter(null)">
        <span class="rail-name">全部文件</span>
        <span class="rail-count">{{ store.total }}</span>
      </button>
      <button
        class="rail-item"
        :class="{ on: store.collectionFilter === 'uncategorized' }"
        @click="selectFilter('uncategorized')"
      >
        <span class="rail-name">未分类</span>
        <span class="rail-count">{{ store.uncategorized }}</span>
      </button>

      <div class="rail-title">分类</div>
      <template v-for="row in renderList" :key="row.node.id">
        <div
          class="rail-item-wrap"
          :style="{ '--tree-depth': row.depth }"
          :class="{
            on: store.collectionFilter === row.node.id,
            'menu-open': openMenuId === row.node.id,
            'has-twist': row.node.hasChildren,
          }"
        >
          <button
            v-if="row.node.hasChildren"
            class="twist"
            :class="{ closed: isCollapsed(row.node.id) }"
            :style="indent(row.depth)"
            :aria-label="isCollapsed(row.node.id) ? '展开' : '折叠'"
            @click.stop="toggleExpand(row.node.id)"
          >
            <AppIcon name="chevron" :size="12" />
          </button>
          <button
            class="rail-item treenode"
            :style="indent(row.depth)"
            @click="selectFilter(row.node.id)"
          >
            <span class="rail-name">{{ row.node.name }}</span>
            <span class="rail-count">{{ row.node.fileCount }}</span>
          </button>
          <span class="rail-actions">
            <el-dropdown
              trigger="click"
              placement="bottom-end"
              @command="onCollectionCommand($event, row.node)"
              @visible-change="onMenuVisibleChange($event, row.node.id)"
            >
              <button class="mini more" title="更多操作" aria-label="更多操作">
                <AppIcon name="more" :size="15" />
              </button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="consolidate">
                    <span class="menu-row"><AppIcon name="spark" :size="14" /> 整合本分类</span>
                  </el-dropdown-item>
                  <el-dropdown-item command="sub">
                    <span class="menu-row"><AppIcon name="folder-plus" :size="14" /> 新建子分类</span>
                  </el-dropdown-item>
                  <el-dropdown-item command="rename">
                    <span class="menu-row"><AppIcon name="pencil" :size="14" /> 重命名</span>
                  </el-dropdown-item>
                  <el-dropdown-item command="delete" divided>
                    <span class="menu-row danger"><AppIcon name="trash" :size="14" /> 删除分类</span>
                  </el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </span>
        </div>
      </template>
      <p v-if="!store.collections.length" class="rail-empty small muted">还没有分类</p>
    </aside>

    <!-- 中间：文件区 -->
    <section class="content">
      <div class="folder-bar">
        <button class="rail-toggle" aria-label="选择分类" @click="railOpen = true">
          <AppIcon name="folder" :size="15" />
          <span class="rail-toggle-text">{{ breadcrumbText }}</span>
          <span class="tiny tabular">{{ store.fileTotal }}</span>
          <AppIcon name="down" :size="13" />
        </button>
        <div class="folder-name">
          <AppIcon :name="store.collectionFilter ? 'folder' : 'inbox'" :size="16" />
          <template v-if="breadcrumb.length">
            <span v-for="(p, i) in breadcrumb" :key="i" class="crumb">
              {{ p }}<span v-if="i < breadcrumb.length - 1" class="crumb-sep">/</span>
            </span>
          </template>
          <template v-else>{{ currentName }}</template>
          <span class="tiny muted tabular">{{ store.fileTotal }}</span>
        </div>
        <div class="head-actions" v-if="store.collectionFilter && store.collectionFilter !== 'uncategorized'">
          <button class="btn ghost sm" @click="openConsolidate(store.collections.find(c => c.id === store.collectionFilter)!)">
            <AppIcon name="spark" :size="14" /> 整合
          </button>
        </div>
        <div class="view-toggle">
          <button
            class="icon-btn sm"
            :class="{ on: store.view === 'grid' }"
            aria-label="网格视图"
            :aria-pressed="store.view === 'grid'"
            @click="store.view = 'grid'"
          >
            <AppIcon name="grid" :size="15" />
          </button>
          <button
            class="icon-btn sm"
            :class="{ on: store.view === 'list' }"
            aria-label="列表视图"
            :aria-pressed="store.view === 'list'"
            @click="store.view = 'list'"
          >
            <AppIcon name="list" :size="15" />
          </button>
        </div>
      </div>

      <div class="lib-toolbar">
        <label class="search-inline">
          <AppIcon name="search" :size="16" />
          <input v-model="store.q" type="search" placeholder="搜索文件名或内容…" aria-label="搜索文件" />
        </label>
        <select v-model="store.ext" aria-label="按类型筛选">
          <option v-for="o in extOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
        </select>
        <div class="upload-split">
          <button class="btn primary" :disabled="store.uploading" @click="pickFiles('parse')">
            <AppIcon name="upload" :size="15" />
            {{ store.uploading ? '上传中…' : '上传' }}
          </button>
          <el-dropdown trigger="click" :disabled="store.uploading" @command="onUploadCommand">
            <button class="btn primary caret" :disabled="store.uploading" aria-label="更多上传方式">
              <AppIcon name="chevron" :size="12" />
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="parse">上传并解析</el-dropdown-item>
                <el-dropdown-item command="store">只上传（不解析）</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
        <button v-if="!selectMode" class="btn sm pick-toggle" :disabled="!store.files.length" @click="enterSelect()">选择</button>
        <button v-else class="btn sm pick-toggle" @click="exitSelect">退出选择</button>
        <input ref="fileInput" type="file" multiple :accept="accept" hidden @change="onFileChange" />
      </div>

      <div v-if="selectMode" class="select-bar card" aria-live="polite">
        <span class="select-count">已选 <strong>{{ selectedIds.size }}</strong> 项</span>
        <div class="select-actions">
          <button class="btn sm" :disabled="!store.files.length" @click="selectAllPage">全选本页</button>
          <button class="btn sm" :disabled="!selectedIds.size" @click="clearPick">清空</button>
          <button class="btn sm" :disabled="!selectedIds.size || batchBusy" @click="batchMoveOpen = true">移动到…</button>
          <button class="btn sm danger" :disabled="!selectedIds.size || batchBusy" @click="batchDelete">{{ batchBusy ? '处理中…' : '删除' }}</button>
        </div>
      </div>

      <section v-if="showBatchStrip" class="batch-strip" :class="{ bad: !!store.uploadBatch?.failed }" role="status">
        <AppIcon :name="store.uploading ? 'upload' : 'check'" :size="14" />
        <span class="batch-text">{{ store.uploading ? uploadProgressText : batchSummary }}</span>
        <div class="batch-actions">
          <button v-if="store.uploading" class="link danger" @click="cancelUploads">取消剩余</button>
          <button v-else class="link" @click="batchOpen = true">详情</button>
          <button v-if="!store.uploading" class="link" aria-label="关闭本批结果" @click="dismissBatch">×</button>
        </div>
      </section>

      <div v-if="store.q || store.ext" class="filter-context" role="status">
        <span>{{ currentName }} · {{ store.fileTotal }} 个结果<span v-if="store.ext"> · {{ extOptions.find(o => o.value === store.ext)?.label || store.ext }}</span></span>
        <button class="btn ghost sm" @click="resetSearch">清除筛选</button>
      </div>

      <div
        class="dropzone"
        :class="{ over: dragOver }"
        @dragover.prevent="dragOver = true"
        @dragleave.prevent="dragOver = false"
        @drop.prevent="onDrop"
      >
        <AppIcon name="upload" :size="14" />
        把文件拖到这里上传（PDF / Word / Excel / PPT / 文本，≤ 90 MB）
      </div>

      <div v-if="!store.loading && !store.files.length" class="empty card">
        <div class="empty-ico"><AppIcon name="folder" :size="20" /></div>
        <div class="empty-title">{{ store.q || store.ext ? '没有匹配的文件' : '这里还没有文件' }}</div>
        <div class="empty-hint">{{ store.q || store.ext ? '试试缩短关键词、切换类型，或到全部文件中查找。' : '上传后自动解析，支持搜索正文和问答引用。' }}</div>
        <button v-if="store.q || store.ext" class="btn primary" @click="resetSearch">清除搜索与类型筛选</button>
        <button v-else class="btn primary" :disabled="store.uploading" @click="pickFiles('parse')">上传第一份文件</button>
      </div>

      <div v-else-if="store.view === 'grid'" class="grid" :class="{ selecting: selectMode }">
        <div
          v-for="f in store.files"
          :key="f.id"
          class="file-card"
          :class="{ sel: selected?.id === f.id, picked: selectedIds.has(f.id) }"
          role="button"
          tabindex="0"
          :title="selectMode ? '点击选择 / 取消' : '单击预览；右上角按钮全屏'"
          :aria-label="`${f.title || f.fileName || '未命名'}，${selectMode ? '点击选择' : '单击预览，右上角按钮全屏'}`"
          :aria-pressed="selectMode ? selectedIds.has(f.id) : undefined"
          @click="onFileTap(f)"
          @keydown.enter.prevent="onFileTap(f)"
          @keydown.space.prevent="onFileTap(f)"
          @pointerdown="onPressStart(f, $event)"
          @pointerup="onPressEnd"
          @pointerleave="onPressEnd"
          @pointercancel="onPressEnd"
        >
          <span v-if="selectMode" class="pick" :class="{ on: selectedIds.has(f.id) }" aria-hidden="true">
            <AppIcon v-if="selectedIds.has(f.id)" name="check" :size="12" :stroke="2.6" />
          </span>
          <span class="file-badge" :class="typeClass(f)">{{ extLabel(f) }}</span>
          <span class="file-name">{{ f.title || f.fileName || '未命名' }}</span>
          <span class="file-meta">{{ formatSize(f.fileSize) }} · {{ formatDate(f.capturedAt) }}</span>
          <span v-if="statusText(f)" class="file-status" :class="{ bad: f.analysisStatus === 'failed' }">
            {{ statusText(f) }}
          </span>
          <button
            v-if="!selectMode"
            class="card-full"
            type="button"
            title="全屏阅读"
            aria-label="全屏阅读"
            @click.stop="openFileFullscreen(f)"
            @keydown.stop
          >
            <AppIcon name="maximize" :size="12" />
          </button>
        </div>
      </div>

      <div v-else class="file-list card flush" :class="{ selecting: selectMode }">
        <div
          v-for="f in store.files"
          :key="f.id"
          class="file-row"
          :class="{ sel: selected?.id === f.id, picked: selectedIds.has(f.id) }"
          :title="selectMode ? '点击选择 / 取消' : '单击预览；右侧按钮全屏'"
          role="button"
          tabindex="0"
          :aria-label="`${f.title || f.fileName || '未命名'}，${selectMode ? '选择' : '打开阅读'}`"
          :aria-pressed="selectMode ? selectedIds.has(f.id) : undefined"
          @keydown.enter.prevent="onFileTap(f)"
          @keydown.space.prevent="onFileTap(f)"
          @click="onFileTap(f)"
          @pointerdown="onPressStart(f, $event)"
          @pointerup="onPressEnd"
          @pointerleave="onPressEnd"
          @pointercancel="onPressEnd"
        >
          <span v-if="selectMode" class="pick" :class="{ on: selectedIds.has(f.id) }" aria-hidden="true">
            <AppIcon v-if="selectedIds.has(f.id)" name="check" :size="12" :stroke="2.6" />
          </span>
          <span class="file-badge small" :class="typeClass(f)">{{ extLabel(f) }}</span>
          <span class="file-name">{{ f.title || f.fileName || '未命名' }}</span>
          <span class="file-meta">{{ formatSize(f.fileSize) }}</span>
          <span class="file-meta">{{ formatDate(f.capturedAt) }}</span>
          <span v-if="statusText(f)" class="file-status" :class="{ bad: f.analysisStatus === 'failed' }">
            {{ statusText(f) }}
          </span>
          <button
            v-if="!selectMode"
            class="row-full"
            type="button"
            title="全屏阅读"
            aria-label="全屏阅读"
            @click.stop="openFileFullscreen(f)"
            @keydown.stop
          >
            <AppIcon name="maximize" :size="12" />
          </button>
        </div>
      </div>

      <div v-if="store.loading" class="skeleton-wrap">
        <div class="skeleton" style="width: 100%" />
        <div class="skeleton" style="width: 80%" />
      </div>

      <Pager
        v-if="store.fileTotal > 0"
        class="lib-pager"
        :total="store.fileTotal"
        :page="store.filePage"
        :page-size="store.filePageSize"
        :page-sizes="[12, 20, 40, 80]"
        unit="个文件"
        @update:page="onFilePage"
        @update:page-size="onFilePageSize"
      />
    </section>

    <!-- 右侧：预览 -->
    <div
      v-if="selected && !fullscreen && !preparingFullscreen && (!previewPinned || isMobile)"
      class="preview-mask"
      aria-hidden="true"
      @click="closePreview"
    />
    <aside
      v-if="selected && !fullscreen"
      class="preview card"
      :class="{ preparing: preparingFullscreen, pinned: previewPinned }"
    >
      <div v-if="!isMobile" class="preview-tabs">
        <div class="preview-tabs-scroll" role="tablist" aria-label="已打开的文件">
          <div
            v-for="tab in previewTabs"
            :key="tab.id"
            class="preview-tab"
            :class="{ on: tab.id === selected.id }"
            role="tab"
            tabindex="0"
            :aria-selected="tab.id === selected.id"
            @click="activateTab(tab)"
            @keydown.enter.prevent="activateTab(tab)"
          >
            <span class="tab-ext">{{ extLabel(tab) }}</span>
            <span class="tab-name">{{ tab.title || tab.fileName || '未命名' }}</span>
            <button
              class="tab-close"
              type="button"
              :aria-label="`关闭 ${tab.title || tab.fileName}`"
              @click.stop="closeTab(tab.id)"
            >
              <AppIcon name="x" :size="10" />
            </button>
          </div>
        </div>
        <button
          class="preview-pin"
          :class="{ on: previewPinned }"
          type="button"
          :aria-pressed="previewPinned"
          :title="previewPinned ? '已固定：点文件可继续开新标签' : '开启多标签：固定预览后可继续点文件'"
          @click="previewPinned = !previewPinned"
        >
          <AppIcon name="pin" :size="11" />
          <span>{{ previewPinned ? '已固定' : '多标签' }}</span>
        </button>
      </div>
      <div class="preview-head">
        <span class="file-badge" :class="typeClass(selected)">{{ extLabel(selected) }}</span>
        <div class="preview-title">
          <div class="name">{{ selected.title || selected.fileName }}</div>
          <div class="tiny muted">{{ selected.fileName }}</div>
        </div>
        <button v-if="isMobile" class="icon-btn sm" aria-label="文件更多操作" :aria-expanded="moreOpen" @click="moreOpen = true">
          <AppIcon name="more" :size="18" />
        </button>
        <button class="icon-btn sm" :disabled="editingParsed || previewSaving" aria-label="全屏阅读" title="全屏阅读" @click="onFullscreenClick">
          <AppIcon name="maximize" :size="14" />
        </button>
        <button class="icon-btn sm" aria-label="关闭预览" @click="closePreview">
          <AppIcon name="x" :size="14" />
        </button>
      </div>

      <div v-if="!isMobile" class="preview-meta tiny muted">
        {{ formatSize(selected.fileSize) }} · {{ formatDate(selected.capturedAt) }}
        <span v-if="statusText(selected)"> · {{ statusText(selected) }}</span>
        <span> · 分析版本 {{ selected.analysisVersion }}</span>
      </div>

      <div class="preview-actions">
        <div class="mode-switch" role="tablist" aria-label="预览模式">
          <button :class="{ on: previewMode === 'original' }" @click="setPreviewMode('original')">原文</button>
          <button :class="{ on: previewMode === 'parsed' }" @click="setPreviewMode('parsed')">解析</button>
        </div>
        <template v-if="!isMobile">
        <button class="btn sm" @click="download(selected)">下载</button>
        <button class="btn sm" @click="renameFile(selected)">重命名</button>
        <button class="btn sm" @click="startEditParsed">编辑解析正文</button>
        <button class="btn sm" :disabled="selected.analysisStatus === 'running'" @click="reanalyzeSelected">
          {{ selected.analysisStatus === 'skipped' ? '开始解析' : '重新分析' }}
        </button>
        <select :value="selected.collectionId || ''" aria-label="移动到分类" @change="onMoveChange">
          <option value="">未分类</option>
          <option v-for="o in moveOptions" :key="o.node.id" :value="o.node.id">
            {{ '　'.repeat(o.depth) }}{{ o.node.name }}
          </option>
        </select>
        <button class="btn sm danger" @click="removeFile(selected)">删除</button>
        </template>
        <span v-if="isMobile && editingParsed" class="tiny muted">{{ editDirty ? '有未保存的修改' : '编辑解析正文' }}</span>
      </div>

      <div v-if="selected.parseError" class="parse-error">{{ selected.parseError }}</div>

      <div
        ref="previewBodyRef"
        class="preview-body"
        :class="{ plain: readerPlain }"
        @scroll.passive="onPreviewScroll"
      >
        <template v-if="previewMode === 'original'">
          <div v-if="originalLoading" class="small muted">加载原文…</div>
          <iframe
            v-else-if="originalKind === 'iframe' && originalUrl"
            ref="originalFrameRef"
            :src="originalUrl"
            class="original-frame"
            title="原文预览"
            sandbox="allow-scripts allow-popups"
            referrerpolicy="no-referrer"
            @load="restoreIframeScroll"
          />
          <MarkdownPreview
            v-else-if="originalKind === 'text' && isMarkdown && originalText"
            :source="originalText"
            compact
            class="original-md"
          />
          <pre v-else-if="originalKind === 'text'">{{ originalText || '（原文为空）' }}</pre>
          <PdfViewer
            v-else-if="originalKind === 'pdf'"
            ref="pdfViewerRef"
            :in-reader="isMobile"
            :key="`pdf-${selected.id}`"
            :file-id="selected.id"
            :file-name="selected.fileName ?? undefined"
            :initial-page="memoryFor(selected.id).pdfPage"
            :initial-scroll-top="memoryFor(selected.id).pdfTop"
            @page-change="onPdfPage"
            @scroll-state="onPdfScroll"
          />
          <PdfViewer
            v-else-if="originalKind === 'ppt'"
            ref="pdfViewerRef"
            :in-reader="isMobile"
            :key="`ppt-${selected.id}`"
            :file-id="selected.id"
            :file-name="selected.fileName ?? undefined"
            :src-path="`/items/${selected.id}/preview.pdf`"
            :initial-page="memoryFor(selected.id).pdfPage"
            :initial-scroll-top="memoryFor(selected.id).pdfTop"
            @page-change="onPdfPage"
            @scroll-state="onPdfScroll"
          />
          <PdfViewer
            v-else-if="originalKind === 'docx'"
            ref="pdfViewerRef"
            :in-reader="isMobile"
            :key="`docx-${selected.id}`"
            :file-id="selected.id"
            :file-name="selected.fileName ?? undefined"
            :src-path="`/items/${selected.id}/preview.pdf`"
            loading-label="正在转换 Word 版式…"
            :initial-page="memoryFor(selected.id).pdfPage"
            :initial-scroll-top="memoryFor(selected.id).pdfTop"
            @page-change="onPdfPage"
            @scroll-state="onPdfScroll"
          />
          <SheetViewer
            v-else-if="originalKind === 'sheet'"
            ref="sheetViewerRef"
            :key="selected.id"
            :file-id="selected.id"
            :file-name="selected.fileName ?? undefined"
          />
          <ImageViewer
            v-else-if="originalKind === 'image'"
            ref="imageViewerRef"
            :key="selected.id"
            :file-id="selected.id"
            :file-name="selected.fileName ?? undefined"
          />
          <MindMapViewer
            v-else-if="originalKind === 'mind'"
            ref="mindViewerRef"
            :key="selected.id"
            :file-id="selected.id"
            :file-name="selected.fileName ?? undefined"
          />
          <div v-else class="small muted">（没有可预览的原文）</div>
        </template>
        <template v-else>
          <div v-if="previewLoading" class="small muted">加载正文…</div>
          <div v-else-if="editingParsed" class="parsed-editor">
            <textarea v-model="editText" aria-label="编辑解析正文" />
            <div class="editor-actions">
              <span class="tiny muted">保存后会自动重建摘要、检索切片和关联。</span>
              <button class="btn sm" :disabled="previewSaving" @click="cancelEditParsed">取消</button>
              <button class="btn primary sm" :disabled="previewSaving" @click="saveParsed">
                {{ previewSaving ? '保存中…' : '保存并重新分析' }}
              </button>
            </div>
          </div>
          <template v-else-if="previewText">
            <MarkdownPreview v-if="isRichText" :source="previewText" compact />
            <pre v-else>{{ previewText }}</pre>
          </template>
          <div v-else class="small muted">（没有可预览的文本）</div>
        </template>
      </div>
    </aside>

    <!-- 整合（分类综述）抽屉 -->
    <transition name="slide">
      <div v-if="summaryOpen" class="summary-mask" @click.self="summaryOpen = false">
        <div class="summary-drawer card">
          <div class="summary-head">
            <div class="summary-title">
              <AppIcon name="spark" :size="16" />
              分类整合
              <span v-if="summaryData?.stale" class="badge stale">内容已变动</span>
            </div>
            <button class="icon-btn sm" aria-label="关闭" @click="summaryOpen = false">
              <AppIcon name="x" :size="14" />
            </button>
          </div>

          <div class="summary-body">
            <div v-if="summaryLoading" class="small muted">正在整合该分类下的知识…</div>
            <template v-else-if="summaryData && summaryData.exists">
              <div v-if="summaryData.coreThemes?.length" class="themes">
                <span v-for="t in summaryData.coreThemes" :key="t" class="theme-chip">{{ t }}</span>
              </div>
              <MarkdownText :source="summaryData.contentMd" />
              <div class="summary-foot tiny muted">
                由 {{ summaryData.model || 'AI' }} 生成 · {{ summaryData.createdAt ? new Date(summaryData.createdAt).toLocaleString('zh-CN') : '' }}
              </div>
            </template>
            <div v-else class="small muted">
              这个分类还没有整合综述。点击下面按钮，AI 会把该分类（含子分类）下的文件整合成一份结构化知识速览。
            </div>
          </div>

          <div class="summary-actions">
            <button class="btn primary" :disabled="summaryLoading" @click="runConsolidate">
              <AppIcon name="spark" :size="14" />
              {{ summaryData?.exists ? '重新整合' : '生成整合' }}
            </button>
          </div>
        </div>
      </div>
    </transition>

    <!-- 更多独立于阅读器挂载，避免被全屏层遮挡。 -->
    <Teleport to="body">
      <div v-if="isMobile && moreOpen && selected" class="file-more-mask" @click.self="moreOpen = false">
        <section class="file-more card" role="dialog" aria-modal="true" aria-labelledby="file-more-title">
          <header class="summary-head">
            <strong id="file-more-title">文件与操作</strong>
            <button class="icon-btn" aria-label="关闭更多操作" @click="moreOpen = false"><AppIcon name="x" :size="18" /></button>
          </header>
          <div class="more-file-name">{{ selected.title || selected.fileName }}</div>
          <p class="tiny muted">{{ selected.fileName }} · {{ formatSize(selected.fileSize) }} · {{ formatDate(selected.capturedAt) }} · 分析版本 {{ selected.analysisVersion }}</p>
          <p v-if="statusText(selected)" class="file-status">{{ statusText(selected) }}</p>
          <p v-if="selected.parseError" class="parse-error">{{ selected.parseError }}</p>
          <div v-if="fullscreen" class="mode-switch" role="group" aria-label="阅读模式">
            <button :class="{ on: previewMode === 'original' }" @click="setPreviewMode('original'); moreOpen = false">原文</button>
            <button :class="{ on: previewMode === 'parsed' }" @click="setPreviewMode('parsed'); moreOpen = false">解析</button>
          </div>
          <div class="more-actions">
            <button class="btn" @click="download(selected)">下载原文件</button>
            <button class="btn" @click="renameFile(selected)">重命名</button>
            <button class="btn" :disabled="previewLoading || editingParsed || previewSaving" @click="startEditParsed">编辑解析正文</button>
            <button class="btn" :disabled="selected.analysisStatus === 'running' || previewSaving" @click="reanalyzeSelected">
              {{ selected.analysisStatus === 'skipped' ? '开始解析' : '重新分析' }}
            </button>
          </div>
          <label class="more-move">移动到分类
            <select :value="selected.collectionId || ''" @change="onMoveChange">
              <option value="">未分类</option>
              <option v-for="o in moveOptions" :key="o.node.id" :value="o.node.id">{{ '　'.repeat(o.depth) }}{{ o.node.name }}</option>
            </select>
          </label>
          <button class="btn danger" :disabled="previewSaving" @click="removeFile(selected)">删除文件</button>
        </section>
      </div>
    </Teleport>

    <!-- 全屏阅读 -->
    <Teleport to="body">
        <div v-if="fullscreen && selected" class="reader-mask" @click.self="exitReader">
          <div class="reader card">
            <div class="reader-topbar">
              <div v-if="isMobile" class="reader-mobile-title">{{ selected.title || selected.fileName }}</div>
              <div v-if="!isMobile" class="preview-tabs reader-tabs">
                <div class="preview-tabs-scroll" role="tablist" aria-label="全屏已打开的文件">
                  <div
                    v-for="tab in previewTabs"
                    :key="tab.id"
                    class="preview-tab"
                    :class="{ on: tab.id === selected.id }"
                    role="tab"
                    tabindex="0"
                    :aria-selected="tab.id === selected.id"
                    :title="tab.title || tab.fileName || undefined"
                    @click="activateTab(tab)"
                    @keydown.enter.prevent="activateTab(tab)"
                  >
                    <span class="tab-ext">{{ extLabel(tab) }}</span>
                    <span class="tab-name">{{ tab.title || tab.fileName || '未命名' }}</span>
                    <button
                      class="tab-close"
                      type="button"
                      :aria-label="`关闭 ${tab.title || tab.fileName}`"
                      @click.stop="closeTab(tab.id)"
                    >
                      <AppIcon name="x" :size="10" />
                    </button>
                  </div>
                </div>
              </div>

              <div v-if="!isMobile" class="reader-add-wrap">
                <button
                  class="reader-add-btn"
                  type="button"
                  title="添加文件到全屏标签"
                  aria-label="添加文件到全屏标签"
                  :aria-expanded="addTabOpen"
                  @click.stop="toggleAddTab"
                >
                  <AppIcon name="plus" :size="14" />
                </button>
                <div v-if="addTabOpen" class="reader-add-pop" @click.stop>
                  <label class="reader-add-search">
                    <AppIcon name="search" :size="13" />
                    <input
                      ref="addInputRef"
                      v-model="addQuery"
                      placeholder="搜索文件"
                      aria-label="搜索文件"
                      @input="scheduleAddSearch"
                      @keydown.esc.stop.prevent="addTabOpen = false"
                    />
                  </label>
                  <div class="reader-add-list">
                    <button
                      v-for="f in addResults"
                      :key="f.id"
                      type="button"
                      class="reader-add-item"
                      @click="addFullscreenTab(f)"
                    >
                      <span class="file-badge small" :class="typeClass(f)">{{ extLabel(f) }}</span>
                      <span class="reader-add-name">{{ f.title || f.fileName || '未命名' }}</span>
                      <span class="tiny muted">{{ formatSize(f.fileSize) }}</span>
                    </button>
                    <div v-if="addLoading" class="small muted reader-add-empty">加载中…</div>
                    <div v-else-if="!addResults.length" class="small muted reader-add-empty">
                      没有匹配的新文件
                    </div>
                  </div>
                </div>
              </div>

              <div class="reader-topbar-spacer" />

              <button v-if="isMobile" class="icon-btn sm" aria-label="文件更多操作" :aria-expanded="moreOpen" @click="moreOpen = true">
                <AppIcon name="more" :size="18" />
              </button>
              <button class="icon-btn sm" aria-label="退出全屏" title="退出全屏 (Esc)" @click="exitReader">
                <AppIcon name="x" :size="14" />
              </button>
            </div>
            <div v-if="addTabOpen" class="reader-add-mask" @click="addTabOpen = false" />
            <div
              ref="readerBodyRef"
              class="reader-body"
              :class="{ plain: readerPlain }"
              @scroll.passive="onReaderScroll"
            >
              <template v-if="previewMode === 'original'">
                <div v-if="originalLoading" class="small muted">加载原文…</div>
                <iframe
                  v-else-if="originalKind === 'iframe' && originalUrl"
                  ref="readerFrameRef"
                  :src="originalUrl"
                  class="original-frame"
                  title="原文预览"
                  sandbox="allow-scripts allow-popups"
                  referrerpolicy="no-referrer"
                  @load="restoreReaderIframeScroll"
                />
                <MarkdownPreview
                  v-else-if="originalKind === 'text' && isMarkdown && originalText"
                  :source="originalText"
                  class="original-md"
                />
                <pre v-else-if="originalKind === 'text'">{{ originalText || '（原文为空）' }}</pre>
                <PdfViewer
                  v-else-if="originalKind === 'pdf'"
                  :key="`pdf-${selected.id}`"
                  in-reader
                  :file-id="selected.id"
                  :file-name="selected.fileName ?? undefined"
                  :initial-page="memoryFor(selected.id).pdfPage"
                  :initial-scroll-top="memoryFor(selected.id).pdfTop"
                  @page-change="onPdfPage"
                  @scroll-state="onPdfScroll"
                />
                <PdfViewer
                  v-else-if="originalKind === 'ppt'"
                  :key="`ppt-${selected.id}`"
                  in-reader
                  :file-id="selected.id"
                  :file-name="selected.fileName ?? undefined"
                  :initial-page="memoryFor(selected.id).pdfPage"
                  :initial-scroll-top="memoryFor(selected.id).pdfTop"
                  @page-change="onPdfPage"
                  @scroll-state="onPdfScroll"
                  :src-path="`/items/${selected.id}/preview.pdf`"
                />
                <PdfViewer
                  v-else-if="originalKind === 'docx'"
                  :key="`reader-docx-${selected.id}`"
                  in-reader
                  :file-id="selected.id"
                  :file-name="selected.fileName ?? undefined"
                  :initial-page="memoryFor(selected.id).pdfPage"
                  :initial-scroll-top="memoryFor(selected.id).pdfTop"
                  @page-change="onPdfPage"
                  @scroll-state="onPdfScroll"
                  :src-path="`/items/${selected.id}/preview.pdf`"
                  loading-label="正在转换 Word 版式…"
                />
                <SheetViewer
                  v-else-if="originalKind === 'sheet'"
                  :key="selected.id"
                  :file-id="selected.id"
                  :file-name="selected.fileName ?? undefined"
                />
                <ImageViewer
                  v-else-if="originalKind === 'image'"
                  :key="selected.id"
                  :file-id="selected.id"
                  :file-name="selected.fileName ?? undefined"
                />
                <MindMapViewer
                  v-else-if="originalKind === 'mind'"
                  :key="selected.id"
                  :file-id="selected.id"
                  :file-name="selected.fileName ?? undefined"
                />
                <div v-else class="small muted">（没有可预览的原文）</div>
              </template>
              <template v-else>
                <div v-if="previewLoading" class="small muted">加载正文…</div>
                <template v-else-if="previewText">
                  <MarkdownPreview v-if="isRichText" :source="previewText" />
                  <pre v-else>{{ previewText }}</pre>
                </template>
                <div v-else class="small muted">（没有可预览的文本）</div>
              </template>
            </div>
          </div>
        </div>
    </Teleport>

    <el-dialog v-model="largeOpen" title="文件较大，怎么处理？" width="min(480px, calc(100% - 24px))">
      <p class="small" style="margin-top: 0">{{ pendingLargeLabel }}。</p>
      <p class="small muted">
        解析大文件通常要几分钟甚至更久，期间会占用后台队列。
        「只上传」会立刻完成，之后仍可在文件详情里点「重新分析」补上。
      </p>
      <template #footer>
        <button class="btn sm" @click="largeOpen = false; pendingLarge = []">取消</button>
        <button class="btn sm" @click="startLargeUpload('store')">只上传</button>
        <button class="btn sm primary" @click="startLargeUpload('parse')">仍要解析</button>
      </template>
    </el-dialog>

    <el-dialog v-model="batchOpen" title="本批上传结果" width="min(520px, calc(100% - 24px))">
      <p class="small muted" style="margin-top: 0">{{ batchSummary }}</p>
      <p v-if="store.uploadBatch?.refreshError" class="small batch-warn">{{ store.uploadBatch.refreshError }}</p>
      <ul class="batch-list">
        <li v-for="(r, i) in store.uploadBatch?.results || []" :key="i">
          <span class="batch-name" :title="r.file.name">{{ r.file.name }}</span>
          <span class="batch-chip" :class="r.status">{{ STATUS_TEXT[r.status] || r.status }}</span>
          <span class="batch-msg">{{ r.message }}</span>
        </li>
      </ul>
      <template #footer>
        <button
          v-if="store.uploadBatch?.failed"
          class="btn sm"
          :disabled="store.uploading"
          @click="retryFailedUploads().then(() => { batchOpen = false })"
        >
          仅重试失败文件（{{ store.uploadBatch?.failed }}）
        </button>
        <button class="btn sm primary" @click="batchOpen = false">知道了</button>
      </template>
    </el-dialog>

    <el-dialog v-model="batchMoveOpen" title="移动所选文件" width="min(460px, calc(100% - 24px))" :close-on-press-escape="true">
      <p class="small muted" style="margin-top: 0">已选 {{ selectedIds.size }} 个文件，移动后可随时再调整。</p>
      <div class="move-list">
        <button
          v-for="o in [{ id: '', name: '未分类' }, ...batchMoveOptions.map((c) => ({ id: c.id, name: `${'　'.repeat(c.depth)}${c.name}` }))]"
          :key="o.id || 'none'"
          class="move-item"
          :class="{ on: batchMoveTarget === o.id }"
          @click="batchMoveTarget = o.id"
        >
          {{ o.name }}
        </button>
      </div>
      <template #footer>
        <button class="btn sm" @click="batchMoveOpen = false">取消</button>
        <button class="btn sm primary" :disabled="batchBusy" @click="batchMove">{{ batchBusy ? '移动中…' : '移到这里' }}</button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.library {
  display: grid;
  grid-template-columns: 220px minmax(0, 1fr);
  gap: 14px;
  align-items: start;
}
/* 预览改为浮层：内容列宽不随预览开合变化，避免文件卡重排 */

/* 仅移动端出现的控件：桌面一律不渲染视觉 */
.rail-toggle,
.rail-head,
.rail-mask {
  display: none;
}

/* ---------- 左侧目录 ---------- */
.rail {
  padding: 10px;
  position: sticky;
  top: 20px;
  max-height: calc(100vh - 50px);
  overflow: auto;
}
.new-folder {
  width: 100%;
  padding: 6px;
  font-size: 12.5px;
  margin-bottom: 8px;
}
.rail-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  width: 100%;
  border: none;
  background: none;
  padding: 7px 9px;
  border-radius: var(--r-sm);
  cursor: pointer;
  color: var(--text);
  font-size: 13px;
  text-align: left;
}
.rail-item:hover {
  background: var(--hover);
}
.rail-item.on,
.rail-item-wrap.on .rail-item {
  background: var(--accent-soft);
  color: var(--accent);
}
.rail-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rail-count {
  color: var(--muted);
  font-size: 11.5px;
  flex-shrink: 0;
}
.rail-title {
  font-size: 11px;
  color: var(--muted);
  margin: 12px 9px 4px;
}
.rail-empty {
  margin: 6px 9px;
}
.rail-item-wrap {
  position: relative;
  display: flex;
  align-items: center;
}
/* 折叠箭头占一个固定槽位，名字排在它右边：绝对定位会把箭头压在分类名上 */
.twist {
  flex: 0 0 18px;
  width: 18px;
  border: none;
  background: none;
  cursor: pointer;
  color: var(--muted);
  padding: 4px 0;
  transition: transform 0.12s;
}
.rail-item-wrap .rail-item {
  flex: 1;
  min-width: 0;
}
/* 叶子行也留出同样宽度，层级缩进才对得齐 */
.rail-item-wrap:not(.has-twist) .rail-item {
  margin-left: 18px;
}
.twist.closed {
  transform: rotate(-90deg);
}
.rail-actions {
  display: none;
  position: absolute;
  right: 6px;
  top: 50%;
  transform: translateY(-50%);
  background: var(--surface);
  z-index: 2;
}
.rail-item-wrap:hover .rail-actions,
.rail-item-wrap.menu-open .rail-actions {
  display: flex;
}
.rail-item-wrap:hover .rail-count,
.rail-item-wrap.menu-open .rail-count {
  visibility: hidden;
}
.mini {
  border: none;
  background: none;
  font-size: 11px;
  color: var(--muted);
  cursor: pointer;
  padding: 2px 4px;
  border-radius: var(--r-sm);
}
.mini:hover {
  background: var(--hover);
  color: var(--accent);
}
/* 「⋯」触发器：单个按钮、点击才展开菜单，避免悬停并排按钮被误触 */
.mini.more {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  padding: 0;
  border-radius: var(--r-sm);
}
.mini.more:hover {
  color: var(--ink);
}
.menu-row {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.menu-row.danger {
  color: var(--danger);
}

/* ---------- 中间 ---------- */
.content {
  min-width: 0;
}
.head-actions {
  display: flex;
  gap: 6px;
  align-items: center;
  flex-shrink: 0;
}
.folder-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}
.folder-name {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  flex-wrap: wrap;
}
.folder-name .tiny {
  background: var(--surface-2);
  border-radius: var(--r-lg);
  padding: 1px 7px;
  font-weight: 400;
}
.crumb-sep {
  margin: 0 4px;
  color: var(--muted);
}
.view-toggle {
  display: flex;
  gap: 4px;
}
.icon-btn.on {
  background: var(--green-soft);
  border-color: var(--green);
  color: var(--green);
}
.lib-toolbar {
  display: flex;
  gap: 8px;
  margin-bottom: 10px;
  align-items: center;
  flex-wrap: wrap;
}
.lib-toolbar select {
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  padding: 8px 10px;
  background: var(--surface);
  color: var(--ink);
  font-size: 13px;
  font-family: inherit;
}
/* 上传按钮拆成「主按钮 + 小箭头」，日常一按就走解析，想跳过解析再从箭头选 */
.upload-split {
  display: inline-flex;
  align-items: stretch;
}
.upload-split .btn:first-child {
  border-top-right-radius: 0;
  border-bottom-right-radius: 0;
}
.upload-split .caret {
  margin-left: 1px;
  padding-inline: 8px;
  border-top-left-radius: 0;
  border-bottom-left-radius: 0;
}
.skeleton-wrap {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px 0;
}
.dropzone {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  border: 1px dashed var(--line-2);
  border-radius: var(--r-sm);
  padding: 9px;
  text-align: center;
  color: var(--muted);
  font-size: 11.5px;
  margin-bottom: 14px;
  transition: all 0.12s;
}
.dropzone.over {
  border-color: var(--green);
  background: var(--green-soft);
  color: var(--green);
}
.empty {
  padding: 44px 20px;
  gap: 4px;
}
.empty .btn {
  margin-top: 10px;
}

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(164px, 1fr));
  gap: 10px;
}
.file-card {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 5px;
  box-sizing: border-box;
  text-align: left;
  padding: 12px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--r);
  cursor: pointer;
  transition: all 0.12s;
  font-family: inherit;
  color: var(--ink);
}
.file-card:hover {
  border-color: var(--green);
  transform: translateY(-1px);
  box-shadow: var(--shadow);
}
.file-card:focus-visible {
  outline: 2px solid var(--green);
  outline-offset: 2px;
}
.file-card.sel {
  border-color: var(--green);
  box-shadow: 0 0 0 2px var(--green-soft);
}
.card-full,
.row-full {
  display: grid;
  place-items: center;
  width: 25px;
  height: 25px;
  padding: 0;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--muted);
  cursor: pointer;
  opacity: 0.42;
  pointer-events: auto;
  transition: opacity 0.12s ease, color 0.12s ease, border-color 0.12s ease;
}
.card-full {
  position: absolute;
  top: 8px;
  right: 8px;
  z-index: 1;
}
.card-full:hover,
.row-full:hover {
  border-color: var(--green);
  color: var(--green);
  background: var(--green-soft);
}
.file-card:hover .card-full,
.file-card:focus-within .card-full,
.file-card.sel .card-full,
.file-row:hover .row-full,
.file-row:focus-within .row-full,
.file-row.sel .row-full {
  opacity: 1;
  pointer-events: auto;
}
.file-name {
  font-size: 13px;
  font-weight: 500;
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  word-break: break-all;
}
.file-meta {
  font-size: 11.5px;
  color: var(--muted);
}
.file-status {
  font-size: 11.5px;
  color: var(--warn);
}
.file-status.bad {
  color: var(--danger);
}

.file-list {
  overflow: hidden;
}
.file-row {
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr) 76px 120px 68px 26px;
  gap: 10px;
  align-items: center;
  padding: 9px 14px;
  border-bottom: 1px solid var(--line);
  cursor: pointer;
  font-size: 13px;
  transition: background 0.12s;
}
.file-row:last-child {
  border-bottom: none;
}
.file-row:hover {
  background: var(--surface-2);
}
.file-row.sel {
  background: var(--green-soft);
}

.file-badge {
  width: 34px;
  height: 34px;
  border-radius: var(--r-sm);
  display: grid;
  place-items: center;
  font-size: 10px;
  font-weight: 600;
  color: #fff;
  background: #5b6470;
  flex-shrink: 0;
}
.file-badge.small {
  width: 26px;
  height: 26px;
  font-size: 9px;
  border-radius: var(--r-sm);
}
.file-badge.pdf { background: #b4453a; }
.file-badge.doc { background: #2f5fa8; }
.file-badge.xls { background: #2f7d4f; }
.file-badge.ppt { background: #b06a25; }
.file-badge.txt { background: #5b6470; }

/* ---------- 右侧预览 ---------- */
.preview-mask {
  position: fixed;
  inset: 0;
  z-index: 1014;
  background: var(--overlay);
  animation: preview-mask-in 0.16s ease-out;
}
@keyframes preview-mask-in {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}
.preview {
  position: fixed;
  top: 74px;
  right: 20px;
  bottom: 20px;
  z-index: 1015;
  width: 360px;
  max-height: none;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 14px;
  overflow: hidden;
  border-radius: var(--r);
  box-shadow: var(--control-shadow);
  animation: preview-in 0.16s ease-out;
}
@keyframes preview-in {
  from {
    opacity: 0;
    transform: translateX(10px);
  }
  to {
    opacity: 1;
    transform: translateX(0);
  }
}
.preview.preparing {
  opacity: 0;
  pointer-events: none;
  animation: none;
}
.preview-tabs {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 0 0 6px;
  border-bottom: 1px solid var(--line);
  flex-shrink: 0;
}
.preview-tabs-scroll {
  display: flex;
  align-items: center;
  gap: 3px;
  flex: 1;
  min-width: 0;
  overflow-x: auto;
  scrollbar-width: none;
}
.preview-tabs-scroll::-webkit-scrollbar {
  display: none;
}
.preview-tab {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: 0 0 auto;
  max-width: 138px;
  min-width: 70px;
  height: 27px;
  padding: 0 5px 0 6px;
  border: 1px solid transparent;
  border-radius: var(--r-sm);
  color: var(--muted);
  font-size: 10.5px;
  cursor: pointer;
  transition: background 0.12s ease, color 0.12s ease, border-color 0.12s ease;
}
.preview-tab:hover {
  background: var(--surface-2);
  color: var(--ink);
}
.preview-tab.on {
  border-color: color-mix(in srgb, var(--green) 28%, var(--line));
  background: var(--green-soft);
  color: var(--green);
}
.tab-ext {
  flex-shrink: 0;
  font-size: 8.5px;
  font-weight: 700;
  letter-spacing: 0.02em;
  opacity: 0.7;
}
.tab-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tab-close {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 16px;
  height: 16px;
  padding: 0;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: inherit;
  cursor: pointer;
  opacity: 0.55;
}
.tab-close:hover {
  background: color-mix(in srgb, currentColor 14%, transparent);
  opacity: 1;
}
.preview-pin {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  flex-shrink: 0;
  height: 25px;
  padding: 0 6px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--muted);
  font: inherit;
  font-size: 10px;
  cursor: pointer;
}
.preview-pin:hover {
  border-color: var(--green);
  color: var(--green);
}
.preview-pin.on {
  border-color: var(--green);
  background: var(--green-soft);
  color: var(--green);
}
.preview-head {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}
.preview-title {
  flex: 1;
  min-width: 0;
}
.preview-title .name {
  font-weight: 500;
  font-size: 13.5px;
  word-break: break-all;
}
.preview-actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  align-items: center;
}
.preview-actions select {
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  padding: 5px 8px;
  background: var(--surface);
  color: var(--ink);
  font-size: 12px;
  font-family: inherit;
}
.parse-error {
  background: var(--warn-soft);
  color: var(--warn);
  border-radius: var(--r-sm);
  padding: 8px 10px;
  font-size: 12px;
  line-height: 1.6;
}
.lib-pager {
  margin-top: 10px;
  border-top: 1px dashed var(--line);
}
.preview-body {
  flex: 1;
  overflow: auto;
  border-top: 1px dashed var(--line);
  padding-top: 8px;
  min-height: 120px;
}
.parsed-editor {
  display: flex;
  min-height: 360px;
  flex-direction: column;
  gap: 10px;
}
.parsed-editor textarea {
  flex: 1;
  min-height: 320px;
  width: 100%;
  resize: vertical;
  border: 1px solid var(--line);
  border-radius: var(--r);
  padding: 14px;
  background: var(--surface-2);
  color: var(--ink);
  font: 13px/1.8 ui-monospace, 'Cascadia Mono', Consolas, monospace;
}
.editor-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}
.editor-actions .muted {
  margin-right: auto;
}
.preview-body pre {
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  font-size: 12.5px;
  line-height: 1.8;
  margin: 0;
  color: var(--ink-2);
}
.preview-body :deep(.markdown) {
  font-size: 13px;
  line-height: 1.85;
}
/* Markdown 原文渲染：去掉组件默认外边距，和 <pre> 的阅读宽度对齐 */
.preview-body .original-md {
  margin: 0;
}

/* ---------- 全屏阅读 ---------- */
.reader-mask {
  position: fixed;
  inset: 0;
  background: var(--overlay);
  z-index: 1040;
}
.reader {
  width: 100vw;
  height: 100vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border-radius: 0;
  background: var(--surface);
}
.reader-topbar {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 44px;
  padding: 6px 22px 6px 12px;
  border-bottom: 1px solid var(--line);
  background: var(--surface-2);
  flex-shrink: 0;
  position: relative;
  z-index: 3;
}
.reader-topbar .preview-tabs {
  flex: 0 1 auto;
  min-width: 0;
  padding: 0;
  border-bottom: 0;
}
.reader-topbar-spacer {
  flex: 1;
  min-width: 8px;
}
.reader-tabs .preview-tab {
  height: 30px;
  max-width: 220px;
  padding: 0 8px;
  border-color: transparent;
  border-radius: var(--r-sm);
  background: color-mix(in srgb, var(--ink) 4%, transparent);
  color: var(--ink-2);
  font-size: 11px;
  font-weight: 500;
}
.reader-tabs .preview-tab:hover {
  background: color-mix(in srgb, var(--ink) 7%, transparent);
  color: var(--ink);
}
.reader-tabs .preview-tab.on {
  border-color: var(--line);
  background: var(--surface);
  color: var(--ink);
  font-weight: 600;
  box-shadow: inset 0 2px 0 var(--green), var(--control-shadow);
}
.reader-tabs .preview-tab.on .tab-ext {
  color: var(--green);
  opacity: 1;
}
.reader-tabs .tab-close {
  opacity: 0;
}
.reader-tabs .preview-tab:hover .tab-close,
.reader-tabs .preview-tab.on .tab-close {
  opacity: 0.7;
}
.reader-add-wrap {
  position: relative;
  flex-shrink: 0;
}
.reader-add-btn {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--muted);
  cursor: pointer;
}
.reader-add-btn:hover,
.reader-add-btn[aria-expanded='true'] {
  border-color: var(--green);
  background: var(--green-soft);
  color: var(--green);
}
.reader-add-pop {
  position: absolute;
  top: calc(100% + 7px);
  left: 0;
  right: auto;
  z-index: 20;
  display: flex;
  flex-direction: column;
  width: min(380px, calc(100vw - 24px));
  max-height: min(420px, 70vh);
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: var(--r);
  background: var(--surface);
  box-shadow: var(--control-shadow);
}
.reader-add-search {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 9px 10px;
  border-bottom: 1px solid var(--line);
  color: var(--muted);
}
.reader-add-search input {
  flex: 1;
  min-width: 0;
  border: 0;
  background: transparent;
  color: var(--ink);
  font: inherit;
  font-size: 12px;
  outline: none;
}
.reader-add-list {
  overflow: auto;
  padding: 4px;
  overscroll-behavior: contain;
}
.reader-add-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 7px 8px;
  border: 0;
  border-radius: var(--r-sm);
  background: none;
  color: var(--ink);
  text-align: left;
  cursor: pointer;
}
.reader-add-item:hover {
  background: var(--surface-2);
}
.reader-add-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.reader-add-empty {
  padding: 20px 10px;
  text-align: center;
}
.reader-add-mask {
  position: fixed;
  inset: 0;
  z-index: 2;
  background: transparent;
}
.reader-mode {
  flex-shrink: 0;
  height: 26px;
  padding: 2px;
  border-radius: var(--r-sm);
  background: var(--surface-2);
  gap: 2px;
}
.reader-topbar .reader-mode button {
  height: 22px;
  padding: 0 10px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
  font-size: 11px;
}
.reader-topbar .reader-mode button + button {
  border-left: 0;
}
.reader-topbar .reader-mode button.on {
  background: var(--surface);
  color: var(--ink);
  font-weight: 600;
  box-shadow: var(--control-shadow);
}
.reader-meta {
  flex-shrink: 0;
  font-size: 10.5px;
}
@media (max-width: 860px) {
  .reader-meta {
    display: none;
  }
  .reader-topbar {
    gap: 4px;
    padding: 5px 8px;
    min-height: 40px;
    flex-wrap: nowrap;
  }
  .reader-tabs .preview-tab {
    max-width: 96px;
    height: 28px;
    padding: 0 6px;
  }
  .reader-add-btn {
    width: 26px;
    height: 26px;
  }
  .reader-topbar-spacer {
    min-width: 4px;
  }
  .reader-add-pop {
    position: fixed;
    top: 46px;
    left: 8px;
    right: 8px;
    width: auto;
    max-height: 62vh;
  }
}
.reader-body {
  flex: 1;
  overflow: auto;
  padding: 30px clamp(24px, 8vw, 120px);
}
.reader-body :deep(.markdown) {
  max-width: 900px;
  margin: 0 auto;
  font-size: 15px;
  line-height: 2;
  color: var(--ink);
}
.reader-body :deep(.markdown a) {
  word-break: break-all;
}
.reader-body pre {
  max-width: 900px;
  margin: 0 auto;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--ink-2);
}
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.18s ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}

/* ---------- 原文 / 解析 切换 ---------- */
.mode-switch {
  display: inline-flex;
  flex-shrink: 0;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  overflow: hidden;
  background: var(--surface);
}
.mode-switch button {
  border: 0;
  background: transparent;
  padding: 4px 12px;
  font-size: 12px;
  font-family: inherit;
  color: var(--ink-2);
  cursor: pointer;
}
.mode-switch button + button {
  border-left: 1px solid var(--line);
}
.mode-switch button.on {
  background: var(--green);
  color: var(--on-primary);
}
.original-frame {
  display: block;
  width: 100%;
  height: 100%;
  min-height: 360px;
  border: 0;
  background: #fff;
}
.preview-body.plain,
.reader-body.plain {
  padding: 0;
  overflow: hidden;
}
.original-fallback {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  justify-content: center;
  padding: 32px 16px;
  text-align: center;
}

/* ---------- 整合抽屉 ---------- */
.summary-mask {
  position: fixed;
  inset: 0;
  background: var(--overlay);
  display: flex;
  justify-content: flex-end;
  z-index: 1050;
}
.summary-drawer {
  width: 440px;
  max-width: 92vw;
  height: 100%;
  border-radius: 0;
  display: flex;
  flex-direction: column;
  padding: 18px;
  gap: 12px;
  box-shadow: var(--control-shadow);
}
.summary-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.summary-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 15px;
  font-weight: 600;
  color: var(--ink);
}
.badge {
  font-size: 10.5px;
  padding: 2px 7px;
  border-radius: var(--r-lg);
}
.badge.stale {
  background: var(--warn-soft);
  color: var(--warn);
}
.summary-body {
  flex: 1;
  overflow: auto;
  min-height: 0;
}
.themes {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 12px;
}
.theme-chip {
  font-size: 12px;
  background: var(--accent-soft);
  color: var(--accent);
  border-radius: var(--r-lg);
  padding: 3px 10px;
}
.summary-foot {
  margin-top: 14px;
  border-top: 1px dashed var(--line);
  padding-top: 8px;
}
.summary-actions {
  display: flex;
  justify-content: flex-end;
}

.slide-enter-active,
.slide-leave-active {
  transition: opacity 0.18s;
}
.slide-enter-from,
.slide-leave-to {
  opacity: 0;
}

@media (max-width: 1180px) {
  .library.with-preview {
    grid-template-columns: 200px minmax(0, 1fr);
  }
  .preview {
    top: 70px;
    right: 14px;
    bottom: 14px;
    width: 340px;
  }
}
@media (max-width: 860px) {
  .library,
  .library.with-preview {
    grid-template-columns: 1fr;
  }

  /* ---------- 分类树：底部弹出层 ---------- */
  .rail {
    position: fixed;
    top: auto;
    left: 0;
    right: 0;
    bottom: 0;
    z-index: 1020;
    max-height: 78vh;
    padding: 8px 10px calc(10px + env(safe-area-inset-bottom, 0px));
    border-radius: var(--r-lg) var(--r-lg) 0 0;
    transform: translateY(100%);
    visibility: hidden;
    transition: transform 0.24s cubic-bezier(0.22, 0.61, 0.36, 1), visibility 0.24s;
  }
  .rail.open {
    transform: none;
    visibility: visible;
  }
  .rail-mask {
    display: block;
    position: fixed;
    inset: 0;
    z-index: 1010;
    background: var(--overlay);
    animation: rail-fade 0.18s ease-out;
  }
  @keyframes rail-fade {
    from {
      opacity: 0;
    }
  }
  .rail-head {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 4px 4px 10px;
  }
  .rail-head-title {
    font-size: 13px;
    font-weight: 600;
  }
  .rail-head .icon-btn {
    margin-left: auto;
  }
  /* 手指点按：行高加大，触屏没有 hover 所以「⋯」常显 */
  .rail-item,
  .rail-item-wrap .treenode {
    padding-top: 11px;
    padding-bottom: 11px;
  }
  .twist {
    flex: 0 0 20px;
    width: 20px;
    padding: 6px 2px;
  }
  .rail-item-wrap:not(.has-twist) .rail-item {
    margin-left: 20px;
  }
  .rail-actions {
    display: flex;
    position: static;
    transform: none;
    background: none;
    padding-right: 2px;
  }
  .rail-item-wrap .rail-count {
    visibility: visible;
  }
  .mini.more {
    width: 32px;
    height: 32px;
  }

  /* ---------- 文件区 ---------- */
  .folder-bar {
    gap: 8px;
  }
  .rail-toggle {
    display: flex;
    align-items: center;
    gap: 7px;
    flex: 1;
    min-width: 0;
    padding: 9px 11px;
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--ink);
    font-size: 13.5px;
  }
  .rail-toggle-text {
    flex: 1;
    min-width: 0;
    text-align: left;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  /* 分类名已经在「分类按钮」上，这行标题在手机上是重复信息 */
  .folder-name {
    display: none;
  }
  /* 手机上工具栏排成两行：搜索独占一行，类型 + 上传 + 选择同一行，
     不因为多一个按钮就把上传挤到下一行去。 */
  .lib-toolbar {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto auto;
    gap: 8px;
  }
  .lib-toolbar .search-inline {
    grid-column: 1 / -1;
  }
  .lib-toolbar select {
    grid-column: 1;
    min-width: 0;
    flex: none;
  }
  .lib-toolbar .upload-split {
    grid-column: 2;
  }
  .lib-toolbar .upload-split .btn {
    min-height: 44px;
    padding-inline: 12px;
  }
  .lib-toolbar .upload-split .caret {
    padding-inline: 8px;
  }
  .lib-toolbar .pick-toggle {
    grid-column: 3;
    min-height: 44px;
    padding-inline: 10px;
  }
  .batch-strip {
    flex-wrap: wrap;
    padding: 8px 10px;
  }
  .batch-strip .link {
    min-height: 40px;
    padding: 8px 10px;
  }
  .batch-text {
    white-space: normal;
  }
  /* 触屏没有拖拽上传，这条提示只是白占高度 */
  .dropzone {
    display: none;
  }

  /* 手机上卡片只占半屏会留大片空白，改成整行列表：徽标 + 标题 + 元信息 */
  .grid {
    grid-template-columns: 1fr;
    gap: 6px;
  }
  .file-card {
    display: grid;
    grid-template-columns: 38px minmax(0, 1fr);
    align-items: center;
    column-gap: 12px;
    row-gap: 2px;
    padding: 12px 58px 12px 12px;
  }
  .file-card .file-badge {
    grid-row: 1 / span 2;
    width: 38px;
    height: 38px;
    border-radius: var(--r);
  }
  .file-card .file-name {
    grid-column: 2;
    font-size: 14px;
    line-height: 1.45;
    -webkit-line-clamp: 1;
  }
  .file-card .file-meta {
    grid-column: 2;
    font-size: 11.5px;
  }
  .file-card .file-status {
    grid-column: 2;
    grid-row: 3;
    justify-self: start;
    font-size: 11px;
    text-align: left;
  }
  /* 触屏也想一点就全屏：常驻一个不透明的大按钮，不再依赖 hover。
     放在右侧垂直居中，卡片右侧留出 padding，避免压住文字。 */
  .file-card .card-full,
  .file-row .row-full {
    display: grid;
    position: absolute;
    right: 10px;
    top: 50%;
    transform: translateY(-50%);
    width: 40px;
    height: 40px;
    opacity: 1;
    pointer-events: auto;
    background: var(--surface);
    border-color: var(--line);
    box-shadow: var(--control-shadow);
  }
  .file-card .card-full:active,
  .file-row .row-full:active {
    background: var(--green-soft);
    color: var(--green);
    border-color: var(--green);
  }
  .file-row {
    position: relative;
    padding-right: 58px;
  }
  .file-name {
    padding-right: 0;
  }

  /* ---------- 预览：整屏浮层 ---------- */
  .preview {
    position: fixed;
    inset: 0;
    z-index: 1030;
    width: auto;
    height: 100vh;
    height: 100dvh;
    max-height: none;
    border-radius: 0;
    padding: calc(8px + env(safe-area-inset-top, 0px))
      max(12px, env(safe-area-inset-right, 0px))
      calc(12px + env(safe-area-inset-bottom, 0px))
      max(12px, env(safe-area-inset-left, 0px));
    gap: 8px;
    overflow: hidden;
    box-shadow: none;
  }
  .preview-head,
  .preview-meta,
  .preview-actions {
    flex-shrink: 0;
  }
  .preview-title .name,
  .preview-title .tiny {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  /* 7 个操作横排会把「删除/分类」挤出屏幕、还要横向滚动才发现得了。
     手机改成自然换行，所有操作直接可见；危险操作置后。 */
  .preview-actions {
    flex-wrap: wrap;
    overflow-x: visible;
    gap: 6px;
    padding: 4px 0;
  }
  .preview-actions > * {
    flex-shrink: 0;
  }
  .preview-actions .btn,
  .preview-actions .mode-switch {
    min-height: 40px;
  }
  .preview-actions select {
    width: auto;
    max-width: 100%;
    min-height: 40px;
    font-size: 16px;
  }
  /* 删除放到最后一行，避免误触 */
  .preview-actions .btn.danger {
    order: 1;
  }
  .preview .parse-error {
    flex-shrink: 0;
    max-height: 64px;
    overflow: auto;
    overflow-wrap: anywhere;
  }
  .preview-body {
    min-height: 0;
    min-width: 0;
    overflow: auto;
    overscroll-behavior: contain;
  }
  .preview-body.plain {
    overflow: hidden;
  }
  .parsed-editor textarea {
    font-size: 16px;
  }
  .editor-actions {
    flex-wrap: wrap;
  }
  .editor-actions .muted {
    flex-basis: 100%;
  }

  /* 状态另起一行，不为缺失的状态预留空列。 */
  .file-row {
    grid-template-columns: 30px minmax(0, 1fr);
    gap: 3px 10px;
    min-height: 58px;
    padding: 11px 58px 11px 12px;
  }
  .file-row .file-badge {
    grid-column: 1;
    grid-row: 1 / span 2;
    align-self: center;
  }
  .file-row .file-name,
  .file-row .file-status {
    grid-column: 2;
    min-width: 0;
  }
  .file-row .file-meta:nth-child(3),
  .file-row .file-meta:nth-child(4) {
    display: none;
  }

  .library .icon-btn,
  .reader .icon-btn,
  .mini.more {
    width: 44px;
    height: 44px;
    flex-shrink: 0;
  }
  .mode-switch button,
  .rail-toggle,
  .new-folder,
  .lib-toolbar select {
    min-height: 44px;
  }
  .lib-toolbar select,
  .search-inline input {
    font-size: 16px;
  }
  .folder-bar {
    flex-wrap: wrap;
  }
  .head-actions {
    order: 1;
    flex-basis: 100%;
  }
  .file-card {
    min-width: 0;
    box-shadow: none;
  }
  .file-card .file-meta {
    overflow-wrap: anywhere;
  }

  /* 文本阅读器与文件查看器各自管理滚动，不改查看器内部尺寸。 */
  .reader {
    width: 100%;
    height: 100vh;
    height: 100dvh;
    padding: env(safe-area-inset-top, 0px)
      env(safe-area-inset-right, 0px) env(safe-area-inset-bottom, 0px)
      env(safe-area-inset-left, 0px);
  }
  .reader-head {
    display: grid;
    grid-template-columns: 34px minmax(0, 1fr) 44px;
    gap: 6px 8px;
    padding: 8px 12px;
  }
  .reader-title {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: 14px;
  }
  .reader-head > .icon-btn {
    grid-column: 3;
    grid-row: 1;
  }
  .reader-head .mode-switch {
    grid-column: 1 / -1;
    justify-self: start;
  }
  .reader-meta {
    display: none;
  }
  .reader-body {
    min-height: 0;
    min-width: 0;
    padding: 16px;
    overscroll-behavior: contain;
  }
  .reader-body.plain {
    padding: 0;
  }
  .reader-body .original-frame,
  .preview-body .original-frame {
    min-height: 0;
  }
  .reader-body :deep(.markdown),
  .preview-body :deep(.markdown) {
    overflow-wrap: anywhere;
  }
  .reader-body :deep(.markdown pre),
  .preview-body :deep(.markdown pre) {
    max-width: 100%;
    overflow-x: auto;
  }
  .reader-body :deep(.markdown table),
  .preview-body :deep(.markdown table) {
    display: block;
    max-width: 100%;
    overflow-x: auto;
  }

  /* ---------- 整合抽屉：吃满屏宽 ---------- */
  .summary-drawer {
    width: 100%;
    max-width: none;
    padding: calc(14px + env(safe-area-inset-top, 0px)) 14px
      calc(14px + env(safe-area-inset-bottom, 0px));
  }
}

.filter-context {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 12px;
  color: var(--muted);
  font-size: 12px;
}
.reader-mobile-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14px;
  font-weight: 600;
}
.file-more-mask {
  position: fixed;
  inset: 0;
  z-index: 1060;
  display: flex;
  align-items: flex-end;
  background: var(--overlay);
}
.file-more {
  box-sizing: border-box;
  width: 100%;
  max-height: calc(100dvh - env(safe-area-inset-top, 0px) - 12px);
  overflow: auto;
  overscroll-behavior: contain;
  border-radius: var(--r-lg) var(--r-lg) 0 0;
  padding: 12px max(16px, env(safe-area-inset-right, 0px))
    calc(16px + env(safe-area-inset-bottom, 0px)) max(16px, env(safe-area-inset-left, 0px));
}
.more-file-name {
  margin-top: 8px;
  overflow-wrap: anywhere;
  font-weight: 600;
}
.file-more p { overflow-wrap: anywhere; }
.more-actions {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  margin: 14px 0;
}
.more-move {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 16px;
  font-size: 13px;
}
.more-move select {
  min-width: 0;
  width: 100%;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  padding: 8px;
  color: var(--ink);
  background: var(--surface);
}
.reader, .preview, .summary-drawer { box-sizing: border-box; }
.reader-body { min-height: 0; }

@media (max-width: 860px) {
  .library { padding-bottom: env(safe-area-inset-bottom, 0px); }
  .lib-toolbar { display: grid; grid-template-columns: minmax(0, 1fr) auto; }
  .lib-toolbar .search-inline {
    grid-column: 1 / -1;
    display: flex;
    align-items: center;
    min-width: 0;
    min-height: 48px;
  }
  .search-inline input { width: 100%; min-width: 0; }
  .lib-toolbar .btn, .head-actions .btn, .filter-context .btn,
  .empty .btn, .editor-actions .btn, .file-more .btn,
  .file-more select, .file-more .mode-switch button { min-height: 44px; }
  .file-more .icon-btn { width: 44px; height: 44px; }
  .file-more select { font-size: 16px; }
  .rail { max-height: calc(100dvh - env(safe-area-inset-top, 0px) - 24px); overscroll-behavior: contain; }
  .rail-item { min-height: 44px; }
  .rail-item-wrap { margin-left: min(calc(var(--tree-depth, 0) * 12px), 72px); }
  .twist { flex: 0 0 44px; width: 44px; min-height: 44px; }
  .rail-item-wrap:not(.has-twist) .rail-item { margin-left: 44px; }
  .rail-item-wrap .rail-count { visibility: visible; }
  .preview-head { align-items: center; gap: 4px; }
  .preview-head > .file-badge, .preview-title .tiny { display: none; }
  .preview-title .name { font-size: 15px; font-weight: 600; }
  .preview-actions { padding: 0; justify-content: space-between; }
  .preview .parse-error { display: none; }
  .preview-body.plain { border-top: 0; }
  .preview-body :deep(.markdown) { font-size: 15px; line-height: 1.85; }
  .preview-body pre { font-size: 14px; }
  .file-card { grid-template-columns: 38px minmax(0, 1fr); gap: 4px 12px; }
  .file-card .file-name { -webkit-line-clamp: 2; font-weight: 600; }
  .file-card .file-status { grid-column: 2; grid-row: auto; text-align: left; }
  .file-row { grid-template-columns: 38px minmax(0, 1fr) auto; }
  .file-row .file-badge { grid-row: 1 / span 3; width: 34px; height: 34px; }
  .file-row .file-name { grid-column: 2 / -1; font-size: 14px; font-weight: 600; }
  .file-row .file-meta:nth-child(3) { display: block; grid-column: 2; grid-row: 2; }
  .file-row .file-meta:nth-child(4) { display: block; grid-column: 3; grid-row: 2; }
  .file-row .file-status { grid-column: 2 / -1; }
  .reader-topbar { min-height: 52px; padding: 4px 8px; }
  .reader-topbar-spacer { display: none; }
  .summary-drawer { padding-left: max(14px, env(safe-area-inset-left, 0px)); padding-right: max(14px, env(safe-area-inset-right, 0px)); }
  .summary-body { overscroll-behavior: contain; }
  .summary-actions .btn { min-height: 44px; }
  .parsed-editor { min-height: 100%; }
  .parsed-editor textarea { box-sizing: border-box; min-height: 220px; }
  .editor-actions { position: sticky; bottom: 0; padding: 8px 0; background: var(--surface); }
}
@media (prefers-reduced-motion: reduce) {
  .preview, .preview-mask, .rail, .rail-mask { animation: none; transition: none; }
}
@media (max-width: 420px) {
  /* 右侧留出全屏按钮的位置，别压住标题 */
  .file-card { padding: 10px 58px 10px 10px; }
}

/* ---------------- 多选与批量操作 ---------------- */
.select-bar {
  position: sticky;
  top: 8px;
  z-index: 20;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
  padding: 8px 12px;
}
.select-count strong {
  color: var(--green);
}
.select-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.file-card,
.file-row {
  position: relative;
}
.pick {
  position: absolute;
  top: 8px;
  left: 8px;
  z-index: 2;
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border: 1.5px solid var(--line-2);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--on-primary);
}
.pick.on {
  border-color: var(--green);
  background: var(--green);
}
.grid.selecting .file-card {
  padding-left: 34px;
}
.file-list.selecting .file-row {
  padding-left: 40px;
}
.file-card.picked,
.file-row.picked {
  border-color: color-mix(in srgb, var(--green) 55%, var(--line));
  background: var(--green-soft);
}
.file-row.picked {
  box-shadow: inset 3px 0 0 var(--green);
}
.batch-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

/* 上传结果只占一行状态条；明细进弹窗，避免在文件列表上方堆一大块 */
.batch-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
  padding: 7px 12px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--ink-2);
  font-size: 12.5px;
}
.batch-strip.bad {
  border-color: var(--danger-soft);
  background: var(--danger-soft);
  color: var(--danger);
}
.batch-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.batch-strip .link {
  flex-shrink: 0;
  padding: 4px 8px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--green);
  font: inherit;
  font-size: 12.5px;
  cursor: pointer;
}
.batch-strip .link:hover {
  background: var(--surface-2);
}
.batch-strip .link.danger {
  color: var(--danger);
}
.batch-warn {
  color: var(--warn);
}
.batch-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 50vh;
  overflow: auto;
}
.batch-list li {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 2px 10px;
  padding: 8px 10px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface-2);
}
.batch-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  color: var(--ink);
}
.batch-chip {
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--surface);
  color: var(--muted);
  font-size: 11.5px;
}
.batch-chip.ok {
  color: var(--green);
  background: var(--green-soft);
}
.batch-chip.failed {
  color: var(--danger);
  background: var(--danger-soft);
}
.batch-msg {
  grid-column: 1 / -1;
  color: var(--muted);
  font-size: 12px;
}
.move-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 52vh;
  overflow: auto;
}
.move-item {
  min-height: 44px;
  padding: 8px 10px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--ink);
  font: inherit;
  font-size: 14px;
  text-align: left;
  cursor: pointer;
}
.move-item.on {
  border-color: var(--green);
  background: var(--green-soft);
  color: var(--green);
}
@media (max-width: 860px) {
  .select-bar {
    top: 4px;
  }
  .select-actions {
    flex: 1 1 100%;
  }
  .select-actions .btn {
    flex: 1 1 auto;
    min-height: 44px;
  }
}</style>
