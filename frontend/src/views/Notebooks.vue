<script setup lang="ts">
/**
 * 笔记：单栏目录树（搜索 → 快捷入口 → 笔记本树里直接挂笔记叶子）+ 右侧文档区。
 *
 * 为什么不再「笔记本树 + 笔记列表上下堆叠」：一列里塞两段独立滚动区，
 * 树最多占 42%、列表只剩一条缝，标题还会出现两次（「默认笔记」既是树行又是列表头）。
 * 改成一条滚动流之后，找笔记只走一条路径：展开笔记本 → 点笔记标题。
 *
 * 与「记一笔」的分工写进界面：
 * - 备忘录是碎片，丢进去后台自动整理；笔记是长文，结构由人定，后台不改写。
 * - 因此这里**没有**分析状态、没有入库进度、没有「问一句」入口。
 *
 * 保存策略（照抄 Capture.vue 已验证过的语义，不重新发明）：
 * - 输入 800ms 防抖自动保存，切笔记 / 离页 / 切后台立刻 flush；
 * - 带 `contentVersion` 乐观锁，409 时**不覆盖**，把服务器版本取回来让用户选。
 *
 * 空笔记会被清掉：每次新建都会先插一条空记录，切走时若标题与正文都空就删掉，
 * 否则左栏很快堆满「无标题笔记」。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import NoteEditor from '@/components/NoteEditor.vue'
import ThemeArtwork from '@/components/ThemeArtwork.vue'
import { ApiError } from '@/api/client'
import { getApiBase } from '@/api/endpoint'
import {
  notesApi,
  type NoteDetail,
  type NoteStats,
  type NoteSummary,
  type Notebook,
  type NoteRevision,
  type TagCount,
  type TrashedNote,
} from '@/api/notes'
import { countWords, displayTitle, shortTime } from '@/utils/noteText'
import { downloadText, markdownFilename, noteToMarkdown } from '@/utils/noteExport'
import { pickNotebookForNewNote } from '@/utils/noteTarget'

interface TreeItem extends Notebook {
  level: number
}

/**
 * 只保留三种落点：没有筛选（搜索结果 / 无选中）、回收站、某一本笔记本。
 *
 * 「全部 / 置顶 / 未分类」三个平铺入口已删；「未分类」这一组也删了——
 * 笔记现在**必须**属于某个笔记本（老数据由 0018 迁移收进「收件箱」，
 * 新建时后端也会兜底），所以树上不再需要这个特殊分组。
 */
type Filter = { type: 'all' } | { type: 'trash' } | { type: 'notebook'; id: string }
type SaveState = 'idle' | 'saving' | 'saved' | 'dirty' | 'error' | 'conflict'

const SAVE_DELAY = 800
const PAGE_SIZE = 30
/** 树里每个笔记本先给 40 条：够看，又不至于一次拉全库 */
const CHILD_SIZE = 40
/** 回收站不分页：真删的笔记本就不该堆到上千条，一次取满更省事 */
const TRASH_SIZE = 100
/** 大纲开关：记住上次选择，比每次进来重新点一遍省事 */
const OUTLINE_KEY = 'pim.notes.outline'

const notebooks = ref<Notebook[]>([])
const expanded = ref<Set<string>>(new Set())
const filter = ref<Filter>({ type: 'all' })
const notes = ref<NoteSummary[]>([])
const notesTotal = ref(0)
const offset = ref(0)
const q = ref('')
const sort = ref<'updated' | 'created'>('updated')
const loadingList = ref(false)
const loadingMore = ref(false)

/** 树上每个笔记本下挂的笔记：懒加载按 id 缓存，展开才请求 */
const childNotes = ref<Record<string, NoteSummary[]>>({})
const childTotal = ref<Record<string, number>>({})
const childLoading = ref<Record<string, boolean>>({})
const childToken: Record<string, number> = {}

/** 左栏徽记：一次请求取齐，不用四个 limit=1 的列表查询 */
const stats = ref<NoteStats>({ total: 0, pinned: 0, uncategorized: 0, trash: 0 })

/** 标签筛选与笔记本筛选正交：可以「在某本里看某标签」，所以不塞进 Filter */
const tagFilter = ref<string | null>(null)
const tagList = ref<TagCount[]>([])

/** 回收站视图：条目本身只在这个视图里拉，徽记数字走 stats 接口 */
const trash = ref<TrashedNote[]>([])
const trashTotal = ref(0)
/** 保留期由服务端给，前端不写死天数——两边不一致会变成「说 30 天却 15 天就没了」 */
const trashRetention = ref(30)

const current = ref<NoteDetail | null>(null)
const title = ref('')
const html = ref('')
const savedVersion = ref(1)
const saveState = ref<SaveState>('idle')
const lastSavedAt = ref('')
const conflict = ref<{ bodyHtml: string; title: string; contentVersion: number } | null>(null)
const editorRef = ref<InstanceType<typeof NoteEditor> | null>(null)

const drawerOpen = ref(false)
const menuFor = ref<string | null>(null)
/** 最后一两行的菜单要向上翻，否则会被 aside-scroll 的底边裁掉 */
const menuUp = ref(false)

/** 行内新建草稿：draftParent=null 表示建在根级，否则建在该笔记本下面 */
const draftOpen = ref(false)
const draftParent = ref<string | null>(null)
const draftName = ref('')
const draftError = ref('')
const draftBusy = ref(false)
/** 行内改名：哪一行正在编辑 */
const renamingId = ref<string | null>(null)
const renameName = ref('')
/** v-for 里的模板 ref 会变成数组，改用函数 ref 拿到当前那个 input */
let draftEl: HTMLInputElement | null = null
let renameEl: HTMLInputElement | null = null
/** 草稿代次：新建请求在飞时用户又开了新草稿，回来的旧结果不许再关输入框 */
let draftSeq = 0
function setDraftEl(el: unknown) {
  draftEl = el instanceof HTMLInputElement ? el : null
}
function setRenameEl(el: unknown) {
  renameEl = el instanceof HTMLInputElement ? el : null
}

const moveMenuOpen = ref(false)
const moreMenuOpen = ref(false)
/** 大纲默认开：长文离不开它；窄屏由编辑器自己按断点隐藏 */
const outlineOn = ref(localStorage.getItem(OUTLINE_KEY) !== '0')

/** 反向链接：谁在正文里链到了当前这篇（点一下直接跳过去） */
const backlinks = ref<NoteSummary[]>([])

/**
 * 拖拽整理。
 *
 * 两条不同的拖动：笔记拖到笔记本行 = 换本；笔记本拖到同级另一行 = 排序。
 * 用两套状态而不是一个 `dragItem`，是因为拖笔记时落到笔记本行上要整行高亮，
 * 拖笔记本时只在上下半区画一条插入线——两种反馈不能混。
 */
const dragNote = ref<{ id: string; notebookId: string | null } | null>(null)
const dragNb = ref<Notebook | null>(null)
/** 'nb:<id>' 落在某一本里 / 'nbpos:<id>:before|after' 排序插入位 */
const dropKey = ref('')

/**
 * 拖动经过一个收起的笔记本，停一下自动展开。
 * 不展开的话「拖进某本」只有落点高亮，看不到里面有什么，
 * 松手后还得自己去点开确认——这是拖拽换分类最常被抱怨的一步。
 */
const HOVER_EXPAND_MS = 550
let hoverExpandTimer: number | null = null
let hoverExpandId: string | null = null

/** 叶子行尾菜单：置顶 / 移动 / 删除，不用先打开笔记再操作 */
const noteMenuFor = ref<string | null>(null)
const noteMenuUp = ref(false)

/** 版本历史抽屉 */
const historyOpen = ref(false)
const revisions = ref<NoteRevision[]>([])
const loadingHistory = ref(false)
const revisionPreview = ref<{ id: string; title: string; bodyHtml: string; createdAt: string } | null>(
  null,
)

let saveTimer: number | null = null
let searchTimer: number | null = null
let saving = false
let saveAgain = false
let dirty = false
let loadingNote = 0

const route = useRoute()
const router = useRouter()

/**
 * 把「当前打开哪篇」写进地址栏。
 *
 * 这是笔记互链的落地条件：正文里的链接是 `/notebooks?note=<id>`，
 * 从别处（分享、书签、Markdown 导出后再点回来）进来必须能直接打开那篇。
 * 用 replace 而不是 push：在左栏连点十篇不该在浏览器历史里留十条记录。
 */
function syncNoteQuery(id: string | null) {
  const currentQuery = route.query.note
  const want = id ?? undefined
  if ((currentQuery ?? undefined) === want) return
  const query = { ...route.query }
  if (want) query.note = want
  else delete query.note
  void router.replace({ query })
}

const wordCount = computed(() => countWords(html.value))
const hasMore = computed(() => notes.value.length < notesTotal.value)
const activeNotebookId = computed(() =>
  filter.value.type === 'notebook' ? filter.value.id : null,
)

/**
 * 在「浏览目录」还是在「看结果」。
 *
 * 搜索和标签筛选共用顶部那块结果区：一列里只允许一套列表在滚，
 * 所以这两种状态下笔记本树整块让开，清掉条件就回到目录。
 */
const browsing = computed(() => !q.value.trim() && !tagFilter.value)

/** 面包屑第二段：当前停在哪一层；「全部笔记」这个入口已经没了，退回「笔记」本身 */
const crumbNotebook = computed(() => {
  if (filter.value.type === 'notebook') return notebookNameOf(filter.value.id) ?? '笔记本'
  if (filter.value.type === 'trash') return '最近删除'
  return '全部笔记'
})

function notebookNameOf(id: string | null | undefined): string | null {
  if (!id) return null
  return notebooks.value.find((n) => n.id === id)?.name ?? null
}

/**
 * 新建笔记该落到哪本。
 *
 * 顶部那个「新建笔记」按钮已经删掉（它固定落到未分类，而「未分类」是个
 * 用户看不懂的特殊分组）。现在新建只有一个原则：**必须有归属**。
 * 优先级写在 `pickNotebookForNewNote` 里并有单测：显式指定 → 当前选中 →
 * 当前打开笔记所在本 → 树里第一本。一本都没有时返回 null，由调用方引导先建笔记本。
 */
function defaultNotebookId(): string | null {
  return pickNotebookForNewNote({
    activeId: filter.value.type === 'notebook' ? filter.value.id : null,
    openNoteNotebookId: current.value?.notebookId,
    notebooks: flatTree.value,
  })
}

const saveLabel = computed(() => {
  switch (saveState.value) {
    case 'saving':
      return '保存中…'
    case 'dirty':
      return '未保存'
    case 'error':
      return '保存失败，点此重试'
    case 'conflict':
      return '已在别处更新'
    case 'saved':
      return lastSavedAt.value ? `已保存 ${lastSavedAt.value}` : '已保存'
    default:
      return '已保存'
  }
})

// ---------------------------------------------------------------- 树与列表

const flatTree = computed<TreeItem[]>(() => {
  const out: TreeItem[] = []
  const childrenOf = (pid: string | null) =>
    notebooks.value
      .filter((n) => (n.parentId ?? null) === pid)
      .sort((a, b) => a.sortOrder - b.sortOrder || a.name.localeCompare(b.name, 'zh'))
  const walk = (pid: string | null, level: number) => {
    for (const n of childrenOf(pid)) {
      out.push({ ...n, level })
      if (expanded.value.has(n.id)) walk(n.id, level + 1)
    }
  }
  walk(null, 0)
  return out
})

function toggleExpand(id: string) {
  clearHoverExpand()
  const next = new Set(expanded.value)
  if (next.has(id)) next.delete(id)
  else {
    next.add(id)
    // 展开就把叶子拉回来：目录里空着一个展开的文件夹等于什么都没发生
    if (!childNotes.value[id]) void loadChildNotes(id)
  }
  expanded.value = next
}

async function loadNotebooks() {
  try {
    const res = await notesApi.listNotebooks()
    notebooks.value = res.notebooks
  } catch (e) {
    ElMessage.error(errText(e, '笔记本加载失败'))
  }
}

/** 结果区列表（搜索 / 标签）：只在 `browsing` 为假时有意义 */
async function loadNotes(reset = true) {
  if (filter.value.type === 'trash' || filter.value.type === 'notebook') return
  if (reset) {
    offset.value = 0
    loadingList.value = true
  } else {
    loadingMore.value = true
  }
  try {
    const res = await notesApi.listNotes({
      tag: tagFilter.value ?? undefined,
      q: q.value.trim() || undefined,
      sort: sort.value,
      limit: PAGE_SIZE,
      offset: offset.value,
    })
    notes.value = reset ? res.items : [...notes.value, ...res.items]
    notesTotal.value = res.total
  } catch (e) {
    ElMessage.error(errText(e, '笔记列表加载失败'))
  } finally {
    loadingList.value = false
    loadingMore.value = false
  }
}

async function loadTrash() {
  loadingList.value = true
  try {
    const res = await notesApi.listTrash({ limit: TRASH_SIZE })
    trash.value = res.items
    trashTotal.value = res.total
    trashRetention.value = res.retentionDays || 30
  } catch (e) {
    ElMessage.error(errText(e, '回收站加载失败'))
  } finally {
    loadingList.value = false
  }
}

/**
 * 某个笔记本下的笔记叶子。
 *
 * 每本单独请求、单独缓存：展开三本只拉三份 40 条，而不是为了画树把全库拉一遍。
 * `token` 防连点：先发的请求回来得比后发的晚时，不能覆盖新结果。
 */
async function loadChildNotes(id: string, more = false) {
  const token = (childToken[id] ?? 0) + 1
  childToken[id] = token
  childLoading.value = { ...childLoading.value, [id]: true }
  try {
    const res = await notesApi.listNotes({
      notebookId: id,
      sort: sort.value,
      limit: CHILD_SIZE,
      offset: more ? (childNotes.value[id]?.length ?? 0) : 0,
    })
    if (childToken[id] !== token) return
    childNotes.value = {
      ...childNotes.value,
      [id]: more ? [...(childNotes.value[id] ?? []), ...res.items] : res.items,
    }
    childTotal.value = { ...childTotal.value, [id]: res.total }
  } catch (e) {
    if (childToken[id] === token) ElMessage.error(errText(e, '笔记本内容加载失败'))
  } finally {
    if (childToken[id] === token) childLoading.value = { ...childLoading.value, [id]: false }
  }
}

/** 从所有笔记本的叶子里摘掉一篇笔记，并同步计数（否则「加载更多」的阈值会越来越偏） */
function dropFromChildren(id: string) {
  for (const key of Object.keys(childNotes.value)) {
    const before = childNotes.value[key]
    const after = before.filter((n) => n.id !== id)
    if (after.length === before.length) continue
    childNotes.value[key] = after
    childTotal.value = {
      ...childTotal.value,
      [key]: Math.max(0, (childTotal.value[key] ?? 0) - 1),
    }
  }
}

/** 结构变了（新建 / 移动 / 删除 / 置顶）就重拉已展开的分支和徽记 */
async function reloadTree() {
  const ids = Object.keys(childNotes.value).filter((id) => expanded.value.has(id))
  await Promise.all(ids.map((id) => loadChildNotes(id)))
  void loadStats()
}

/** 徽记：不打开某个入口也要知道里面有几条，否则删完就没处找了 */
async function loadStats() {
  try {
    const s = await notesApi.stats()
    stats.value = s
  } catch {
    // 徽记失败不值得打扰用户
  }
}

async function loadTags() {
  try {
    const res = await notesApi.listTags()
    tagList.value = res.items
  } catch {
    // 标签聚合失败不影响写笔记
  }
}

function toggleTagFilter(tag: string) {
  tagFilter.value = tagFilter.value === tag ? null : tag
  if (filter.value.type !== 'all') filter.value = { type: 'all' }
  // 标签视图是「全库这个标签」，不该叠着上一条搜索词
  if (tagFilter.value) q.value = ''
  reloadResults()
}

function loadMore() {
  if (loadingMore.value || !hasMore.value) return
  offset.value = notes.value.length
  loadNotes(false)
}

function loadMoreChild(id: string) {
  if ((childNotes.value[id]?.length ?? 0) >= (childTotal.value[id] ?? 0)) return
  void loadChildNotes(id, true)
}

async function selectFilter(next: Filter) {
  if (next.type === 'trash') {
    // 进回收站前必须把在写的正文落盘：否则它会在列表里「消失」一次再回来
    const saved = await flushNow()
    if (!saved) {
      ElMessage.error('当前笔记还没保存成功，先处理保存问题再切换')
      return
    }
    tagFilter.value = null
    await dropIfBlank()
    historyOpen.value = false
    revisionPreview.value = null
  }
  // 从当前笔记本跳到另一本时，上一次的搜索结果不该跟着过来
  if (next.type !== 'notebook') {
    q.value = ''
    if (next.type === 'trash') tagFilter.value = null
  }
  filter.value = next
  menuFor.value = null
  drawerOpen.value = false
  moreMenuOpen.value = false
  if (next.type === 'trash') {
    await loadTrash()
  } else if (next.type === 'notebook') {
    expanded.value = new Set([...expanded.value, next.id])
    await loadChildNotes(next.id)
  } else {
    reloadResults()
  }
}

/** 结果区的唯一刷新入口：没有搜索词也没有标签时，它只负责清空，不发请求 */
function reloadResults() {
  if (browsing.value) {
    notes.value = []
    notesTotal.value = 0
    return
  }
  void loadNotes(true)
}

watch(q, () => {
  if (searchTimer) window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => {
    // 搜索是全库的：在某一本里搜会把范围缩到那一本，这里统一回到无筛选
    if (q.value.trim()) {
      tagFilter.value = null
      if (filter.value.type !== 'all') filter.value = { type: 'all' }
    }
    reloadResults()
  }, 300)
})

function clearResults() {
  q.value = ''
  tagFilter.value = null
  reloadResults()
}

function toggleSort() {
  sort.value = sort.value === 'updated' ? 'created' : 'updated'
  if (!browsing.value) void loadNotes(true)
  void reloadTree()
}

function toggleOutline() {
  outlineOn.value = !outlineOn.value
  localStorage.setItem(OUTLINE_KEY, outlineOn.value ? '1' : '0')
}

/**
 * 点笔记本行：没选中 → 选中并展开；已选中 → 折叠 / 展开。
 *
 * 旧版点整行只做筛选、展开必须精确点那个 12px 的小箭头，
 * 手指和触控板上都很难命中，这是「折叠很难用」的根因。
 * 现在整行 30px 都是热区，选中与展开合成一个动作：选它就是看它里面。
 */
function selectNotebook(id: string) {
  const isActive = filter.value.type === 'notebook' && filter.value.id === id
  if (!isActive) {
    void selectFilter({ type: 'notebook', id })
    return
  }
  toggleExpand(id)
}

/** 面包屑第二段：先看当前笔记在哪本，没有笔记时看左栏停在哪 */
const noteNotebookName = computed(() => {
  if (current.value) return notebookNameOf(current.value.notebookId) ?? '笔记'
  return crumbNotebook.value
})

/**
 * 面包屑点第二段：定位到这一篇所属的笔记本。
 * 笔记现在一定有归属（老数据由迁移收进「收件箱」），没有归属时什么也不做，
 * 不再往一个已经删掉的「未分类」入口跳。
 */
function gotoNoteNotebook() {
  const id = current.value?.notebookId
  if (id) void selectFilter({ type: 'notebook', id })
}

/** 元信息行：更新时间 + 字数（保存状态单独放右上角，避免同一句话出现两遍） */
const metaLine = computed(() => {
  const n = current.value
  if (!n) return ''
  return `更新于 ${shortTime(n.updatedAt)}`
})

// ---------------------------------------------------------------- 笔记本操作

/**
 * 新建笔记本走**行内输入**，不用弹窗：
 * 弹窗会盖住整棵树、打断视线，而且新建完还得再找一遍它在哪。
 *
 * `parentId` 必须由调用方显式给出。旧版是「按当前筛选猜父级」——
 * 在某一本里点那个小加号会静默变成它的子分类，用户完全看不出来，
 * 这正是「新建分类 / 新建子分类」难用的根因。
 */
/**
 * 打开/关闭某行的菜单。
 * 打开后量一次真实位置：贴着容器底部就改成向上弹，不然菜单下半截看不见。
 */
async function toggleMenu(id: string) {
  closeNoteMenu()
  if (menuFor.value === id) {
    menuFor.value = null
    return
  }
  menuFor.value = id
  menuUp.value = false
  await nextTick()
  const menu = document.querySelector('.nb-aside .row-menu') as HTMLElement | null
  const scroller = document.querySelector('.nb-aside .aside-scroll') as HTMLElement | null
  if (!menu || !scroller) return
  menuUp.value = menu.getBoundingClientRect().bottom > scroller.getBoundingClientRect().bottom - 4
}

/** 叶子行尾的「⋯」：置顶 / 移动 / 删除，不用先打开这篇笔记 */
async function toggleNoteMenu(id: string) {
  menuFor.value = null
  if (noteMenuFor.value === id) {
    closeNoteMenu()
    return
  }
  noteMenuFor.value = id
  noteMenuUp.value = false
  await nextTick()
  const menu = document.querySelector('.nb-aside .note-menu') as HTMLElement | null
  const scroller = document.querySelector('.nb-aside .aside-scroll') as HTMLElement | null
  if (!menu || !scroller) return
  noteMenuUp.value = menu.getBoundingClientRect().bottom > scroller.getBoundingClientRect().bottom - 4
}

function closeNoteMenu() {
  noteMenuFor.value = null
}

const noteMenuNote = computed(() => {
  const id = noteMenuFor.value
  if (!id) return null
  return listOfNote(id).find((n) => n.id === id) ?? null
})

async function togglePinById(n: NoteSummary) {
  noteMenuFor.value = null
  try {
    await notesApi.updateNote(n.id, { pinned: !n.pinned })
    await Promise.all([reloadTree(), loadNotebooks(), loadStats()])
  } catch (e) {
    ElMessage.error(errText(e, '置顶失败'))
  }
}

async function startCreate(parentId: string | null) {
  menuFor.value = null
  // 加一代：上一次提交还没回来时，不能再让它把这次的输入框关掉
  draftSeq++
  draftParent.value = parentId
  draftName.value = ''
  draftError.value = ''
  draftOpen.value = true
  if (parentId) expanded.value = new Set([...expanded.value, parentId])
  await nextTick()
  draftEl?.focus()
  draftEl?.scrollIntoView({ block: 'nearest' })
}

function cancelDraft() {
  draftSeq++
  draftOpen.value = false
  draftName.value = ''
  draftError.value = ''
}

async function commitDraft() {
  if (!draftOpen.value || draftBusy.value) return
  const name = draftName.value.trim()
  // 名字空着就按「放弃」处理：新建笔记本不该因为误触弹一个错误提示
  if (!name) {
    cancelDraft()
    return
  }
  const parentId = draftParent.value
  const seq = ++draftSeq
  draftBusy.value = true
  draftError.value = ''
  try {
    const nb = await notesApi.createNotebook(name, parentId)
    // 期间用户可能又开了新的草稿，那就别动它
    if (seq === draftSeq) {
      draftOpen.value = false
      draftName.value = ''
    }
    if (parentId) expanded.value = new Set([...expanded.value, parentId])
    await loadNotebooks()
    await selectFilter({ type: 'notebook', id: nb.id })
    ElMessage.success(parentId ? `已新建子分类「${nb.name}」` : `已新建笔记本「${nb.name}」`)
    await nextTick()
    document.querySelector(`[data-nb-id="${nb.id}"]`)?.scrollIntoView({ block: 'nearest' })
  } catch (e) {
    // 失败时把输入留住并回填错误，不要把人输的字丢掉
    if (seq !== draftSeq) return
    draftError.value = errText(e, '新建失败')
    await nextTick()
    draftEl?.focus()
  } finally {
    draftBusy.value = false
  }
}

/**
 * 输入框的键盘处理。
 * 中文输入法里回车是「选候选词」，`isComposing`/keyCode 229 就是这种状态；
 * 不挡的话打「产品」按回车会直接建出一个叫「产」的笔记本。
 */
function onDraftKey(e: KeyboardEvent) {
  if (e.isComposing || e.keyCode === 229) return
  if (e.key === 'Enter') {
    e.preventDefault()
    void commitDraft()
  } else if (e.key === 'Escape') {
    e.preventDefault()
    cancelDraft()
  }
}

function onRenameKey(e: KeyboardEvent, nb: Notebook) {
  if (e.isComposing || e.keyCode === 229) return
  if (e.key === 'Enter') {
    e.preventDefault()
    void commitRename(nb)
  } else if (e.key === 'Escape') {
    e.preventDefault()
    cancelRename()
  }
}

/** 输入到一半点了别处：有字就当确认，没字就当放弃——两种情况都不该弹提示 */
function onDraftBlur() {
  if (draftOpen.value) void commitDraft()
}

async function startRename(nb: Notebook) {
  menuFor.value = null
  renamingId.value = nb.id
  renameName.value = nb.name
  await nextTick()
  renameEl?.focus()
  renameEl?.select()
}

function cancelRename() {
  renamingId.value = null
  renameName.value = ''
}

async function commitRename(nb: Notebook) {
  if (renamingId.value !== nb.id) return
  const name = renameName.value.trim()
  renamingId.value = null
  renameName.value = ''
  if (!name || name === nb.name) return
  try {
    await notesApi.renameNotebook(nb.id, name)
    await loadNotebooks()
  } catch (e) {
    ElMessage.error(errText(e, '重命名失败'))
  }
}

async function removeNotebook(nb: Notebook) {
  menuFor.value = null
  try {
    await ElMessageBox.confirm(
      `删除「${nb.name}」？里面的笔记会移到「收件箱」，不会一起删掉。`,
      '删除笔记本',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await notesApi.deleteNotebook(nb.id)
    if (filter.value.type === 'notebook' && filter.value.id === nb.id) {
      filter.value = { type: 'all' }
    }
    // 子笔记本级联删除、笔记移进收件箱：缓存全失效，直接清掉重拉
    childNotes.value = {}
    childTotal.value = {}
    await loadNotebooks()
    if (!browsing.value) await loadNotes(true)
    await reloadTree()
  } catch (e) {
    ElMessage.error(errText(e, '删除失败'))
  }
}

// ---------------------------------------------------------------- 编辑器

function errText(e: unknown, fallback: string): string {
  if (e instanceof ApiError) return e.message || fallback
  return (e as Error)?.message || fallback
}

function markDirty() {
  dirty = true
  if (saveState.value === 'conflict') return
  saveState.value = 'dirty'
  scheduleSave()
}

function scheduleSave() {
  if (saveTimer) window.clearTimeout(saveTimer)
  saveTimer = window.setTimeout(() => {
    saveTimer = null
    void save()
  }, SAVE_DELAY)
}

async function save(force = false): Promise<boolean> {
  const note = current.value
  if (!note) return true
  if (saving) {
    saveAgain = true
    return false
  }
  if (!dirty && !force) return true

  saving = true
  saveState.value = 'saving'
  try {
    const res = await notesApi.updateNote(note.id, {
      title: title.value,
      bodyHtml: html.value,
      contentVersion: savedVersion.value,
    })
    current.value = res
    savedVersion.value = res.contentVersion
    dirty = false
    conflict.value = null
    saveState.value = 'saved'
    lastSavedAt.value = new Date().toLocaleTimeString('zh-CN', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    })
    patchListItem(res)
    return true
  } catch (e) {
    if (e instanceof ApiError && e.code === 'version_conflict') {
      const detail = (e.detail ?? {}) as {
        bodyHtml?: string
        title?: string
        contentVersion?: number
        updatedAt?: string
      }
      if (detail.contentVersion && detail.updatedAt !== undefined) {
        conflict.value = {
          bodyHtml: detail.bodyHtml ?? '',
          title: detail.title ?? '',
          contentVersion: detail.contentVersion,
        }
        // 保留本地内容，只记录服务器版本号，等用户选择
        savedVersion.value = detail.contentVersion
        saveState.value = 'conflict'
        return false
      }
    }
    saveState.value = 'error'
    ElMessage.error(errText(e, '保存失败'))
    return false
  } finally {
    saving = false
    if (saveAgain) {
      saveAgain = false
      void save()
    }
  }
}

function patchListItem(res: NoteDetail) {
  patchIn(notes.value, res)
  for (const id of Object.keys(childNotes.value)) patchIn(childNotes.value[id], res)
}

function patchIn(list: NoteSummary[], res: NoteDetail) {
  const i = list.findIndex((n) => n.id === res.id)
  if (i < 0) return
  // 只就地更新内容，不把条目提到最前：列表在打字时突然重排会造成误点。
  // 真正的排序在下一次加载时生效（切笔记本、搜索、刷新）。
  list[i] = {
    ...list[i],
    title: res.title,
    excerpt: res.excerpt,
    wordCount: res.wordCount,
    contentVersion: res.contentVersion,
    updatedAt: res.updatedAt,
    notebookId: res.notebookId,
    pinned: res.pinned,
    tags: res.tags,
  }
}

async function flushNow(): Promise<boolean> {
  if (saveTimer) {
    window.clearTimeout(saveTimer)
    saveTimer = null
  }
  // 正在保存时不能直接判失败：否则用户点得快一点，切笔记就会看到
  // "还没保存成功"的错误提示，其实只是上一笔还在路上。
  if (saving) {
    for (let i = 0; i < 40 && saving; i++) {
      await new Promise((resolve) => setTimeout(resolve, 100))
    }
  }
  if (!dirty) return true
  return save()
}

async function openNote(id: string) {
  if (id === current.value?.id) {
    drawerOpen.value = false
    return
  }
  const saved = await flushNow()
  if (!saved) {
    // 保存没成功就切走会丢内容，宁可停在这里
    ElMessage.error('当前笔记还没保存成功，先处理保存问题再切换')
    return
  }
  await dropIfBlank()

  const token = ++loadingNote
  try {
    const note = await notesApi.getNote(id)
    if (token !== loadingNote) return
    current.value = note
    title.value = note.title
    html.value = note.bodyHtml
    savedVersion.value = note.contentVersion
    dirty = false
    conflict.value = null
    saveState.value = 'saved'
    lastSavedAt.value = ''
    drawerOpen.value = false
    moveMenuOpen.value = false
    moreMenuOpen.value = false
    historyOpen.value = false
    revisionPreview.value = null
    syncNoteQuery(note.id)
    void loadBacklinks()
    await nextTick()
  } catch (e) {
    ElMessage.error(errText(e, '笔记打开失败'))
  }
}

/** 空白笔记不留档：新建后没写任何东西就切走，直接删掉 */
async function dropIfBlank() {
  const note = current.value
  if (!note) return
  if (title.value.trim() || countWords(html.value) > 0) return
  current.value = null
  notes.value = notes.value.filter((n) => n.id !== note.id)
  notesTotal.value = Math.max(0, notesTotal.value - 1)
  dropFromChildren(note.id)
  try {
    await notesApi.deleteNote(note.id, { purge: true })
  } catch {
    // 删空笔记失败无所谓：下次进列表还能看到，不影响数据
  }
  void loadStats()
}

/**
 * 新建笔记：**必须落进某个笔记本**。
 *
 * 入口有三处：笔记本行上的 ＋、空笔记本里的「新建笔记」、Ctrl / ⌘ + N。
 * 顶部那个固定落到「未分类」的按钮已经删掉——它是「新建」体验里最奇怪的一环：
 * 建完落进一个用户没主动选过的分组，还得先找到它。
 *
 * 一本笔记本都没有时不静默失败：提示一句并直接打开「新建笔记本」的输入框，
 * 让下一步就落在眼前。
 */
async function createNote(target?: string | null) {
  const notebookId = target ?? defaultNotebookId()
  if (!notebookId) {
    ElMessage.info('先新建一个笔记本，笔记需要有归属')
    await startCreate(null)
    return
  }
  const saved = await flushNow()
  if (!saved) {
    ElMessage.error('当前笔记还没保存成功，先处理保存问题再新建')
    return
  }
  await dropIfBlank()
  try {
    const note = await notesApi.createNote({ title: '', bodyHtml: '', notebookId })
    // 从搜索结果里新建也要能看见它：先退出筛选，再切到目标本
    q.value = ''
    tagFilter.value = null
    filter.value = { type: 'notebook', id: notebookId }
    expanded.value = new Set([...expanded.value, notebookId])
    // 重拉而不是本地插一条：计数（childTotal）也要对，否则「加载更多」会算错
    await loadChildNotes(notebookId)
    current.value = note
    title.value = ''
    html.value = ''
    savedVersion.value = note.contentVersion
    dirty = false
    saveState.value = 'saved'
    conflict.value = null
    drawerOpen.value = false
    backlinks.value = []
    syncNoteQuery(note.id)
    await nextTick()
    editorRef.value?.focus()
    document.querySelector(`[data-note-id="${note.id}"]`)?.scrollIntoView({ block: 'nearest' })
    void loadNotebooks()
    void loadStats()
  } catch (e) {
    ElMessage.error(errText(e, '新建笔记失败'))
  }
}

/** 某篇笔记所在的当前可见列表：叶子在 childNotes 里，结果区在 notes 里 */
function listOfNote(id: string): NoteSummary[] {
  if (notes.value.some((n) => n.id === id)) return notes.value
  for (const key of Object.keys(childNotes.value)) {
    if (childNotes.value[key].some((n) => n.id === id)) return childNotes.value[key]
  }
  return []
}

/** 删完接着看下一篇：没有下一篇就退回上一篇，别让右栏直接空掉 */
function neighbourOf(id: string): NoteSummary | null {
  const list = listOfNote(id)
  const i = list.findIndex((n) => n.id === id)
  if (i < 0) return null
  return list[i + 1] ?? list[i - 1] ?? null
}

/**
 * 删除一篇笔记。
 *
 * 两处入口共用：右栏「⋯ → 删除笔记」和左栏叶子行尾的「⋯」。
 * 叶子入口的意义是不用先打开它——旧版想删一篇得先点开、再点右上角菜单，
 * 删完右栏还直接空掉，用户得重新在树里找刚才看到的那一篇。
 */
async function removeNoteById(id: string, label: string) {
  const fallback = neighbourOf(id)
  try {
    await ElMessageBox.confirm(
      `删除「${label}」？会移到「最近删除」，可以恢复。`,
      '删除笔记',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await notesApi.deleteNote(id)
    notes.value = notes.value.filter((n) => n.id !== id)
    notesTotal.value = Math.max(0, notesTotal.value - 1)
    dropFromChildren(id)
    noteMenuFor.value = null
    if (current.value?.id === id) {
      current.value = null
      title.value = ''
      html.value = ''
      dirty = false
      saveState.value = 'idle'
      historyOpen.value = false
      backlinks.value = []
      syncNoteQuery(null)
      if (fallback) await openNote(fallback.id)
    }
    void loadNotebooks()
    void loadTags()
    void loadStats()
  } catch (e) {
    ElMessage.error(errText(e, '删除失败'))
  }
}

function removeNote() {
  const note = current.value
  if (!note) return
  return removeNoteById(note.id, displayTitle(title.value))
}

/**
 * 把任意一篇笔记移到某本。
 *
 * 不传 `contentVersion`：换本不改正文，没有覆盖风险；带上版本号反而会让
 * 「在两个窗口里开着同一篇」的场景无谓地撞 409。当前正在编辑的那篇仍先 flush，
 * 否则移动后保存回的是旧的 notebookId。
 */
async function moveNoteTo(
  note: { id: string; notebookId: string | null },
  target: string,
) {
  if ((note.notebookId ?? null) === target) return
  if (current.value?.id === note.id) {
    const saved = await flushNow()
    if (!saved) return
  }
  try {
    const res = await notesApi.updateNote(note.id, { notebookId: target })
    if (current.value?.id === note.id) {
      current.value = res
      savedVersion.value = res.contentVersion
    }
    // 本地先摘掉，再按需拉目标本：整树重拉在弱网下会闪一下，而且顺序会跳
    dropFromChildren(note.id)
    const row = notes.value.find((n) => n.id === note.id)
    if (row) row.notebookId = target
    expanded.value = new Set([...expanded.value, target])
    await loadChildNotes(target)
    await Promise.all([loadNotebooks(), loadStats()])
    if (filter.value.type === 'notebook') await loadChildNotes(filter.value.id)
    ElMessage.success(`已移到「${notebookNameOf(target) ?? '笔记本'}」`)
  } catch (e) {
    ElMessage.error(errText(e, '移动失败'))
  }
}

function moveTo(notebookId: string) {
  moveMenuOpen.value = false
  const note = current.value
  if (!note) return
  void moveNoteTo(note, notebookId)
}

// ---------------------------------------------------------------- 拖拽整理

function clearDrag() {
  dragNote.value = null
  dragNb.value = null
  dropKey.value = ''
  clearHoverExpand()
}

function clearHoverExpand() {
  if (hoverExpandTimer) window.clearTimeout(hoverExpandTimer)
  hoverExpandTimer = null
  hoverExpandId = null
}

/** 拖动经过收起的笔记本：停 550ms 自动展开，省掉「松手后再点开确认」那一步 */
function scheduleHoverExpand(id: string) {
  if (expanded.value.has(id)) {
    clearHoverExpand()
    return
  }
  if (hoverExpandId === id) return
  clearHoverExpand()
  hoverExpandId = id
  hoverExpandTimer = window.setTimeout(() => {
    hoverExpandTimer = null
    hoverExpandId = null
    if (!expanded.value.has(id)) toggleExpand(id)
  }, HOVER_EXPAND_MS)
}

function onNoteDragStart(e: DragEvent, n: NoteSummary) {
  dragNote.value = { id: n.id, notebookId: n.notebookId ?? null }
  dragNb.value = null
  dropKey.value = ''
  if (e.dataTransfer) {
    e.dataTransfer.effectAllowed = 'move'
    // 有些 WebView 不给 setData 就不启动拖拽，内容本身不重要
    e.dataTransfer.setData('text/plain', n.id)
  }
}

function onNotebookDragStart(e: DragEvent, nb: Notebook) {
  dragNb.value = nb
  dragNote.value = null
  dropKey.value = ''
  if (e.dataTransfer) {
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('text/plain', nb.id)
  }
}

/** 只有真的在拖东西时才允许放下，否则会出现「拖个文件进来也高亮」 */
function allowDrop(e: DragEvent) {
  if (!dragNote.value && !dragNb.value) return false
  e.preventDefault()
  if (e.dataTransfer) e.dataTransfer.dropEffect = 'move'
  return true
}

function overNotebook(e: DragEvent, nb: Notebook) {
  if (!allowDrop(e)) return
  if (dragNote.value) {
    dropKey.value = `nb:${nb.id}`
    scheduleHoverExpand(nb.id)
    return
  }
  if (!dragNb.value) return
  // 拖笔记本时按鼠标在行的上/下半区分「插到前面」还是「插到后面」，
  // 这是列表排序最省解释成本的交互（不用再给每两行之间留一道缝）
  const row = e.currentTarget as HTMLElement
  const rect = row.getBoundingClientRect()
  const after = e.clientY > rect.top + rect.height / 2
  dropKey.value = `nbpos:${nb.id}:${after ? 'after' : 'before'}`
}

async function dropOnNotebook(nb: Notebook) {
  const note = dragNote.value
  const book = dragNb.value
  const key = dropKey.value
  clearDrag()
  if (note) {
    await moveNoteTo(note, nb.id)
    return
  }
  if (!book) return
  await reorderAround(book, nb, key.endsWith(':after'))
}

/**
 * 同一层内把 `book` 挪到 `target` 前/后。
 *
 * 跨层直接拒绝并说明原因：让笔记本「拖进另一本变成子分类」看着顺手，
 * 实则会把两层笔记混在一起，事后很难解释。新建子分类已有明确入口，不靠拖拽猜。
 */
async function reorderAround(book: Notebook, target: Notebook, after: boolean) {
  if (book.id === target.id) return
  const parent = target.parentId ?? null
  if ((book.parentId ?? null) !== parent) {
    ElMessage.info('只能在同一个笔记本里排序；换成子分类请用「⋯ → 新建子分类」')
    return
  }
  const siblings = flatTree.value
    .filter((n) => (n.parentId ?? null) === parent)
    .map((n) => n.id)
  const from = siblings.indexOf(book.id)
  if (from < 0) return
  siblings.splice(from, 1)
  const to = siblings.indexOf(target.id)
  if (to < 0) return
  siblings.splice(after ? to + 1 : to, 0, book.id)
  try {
    await notesApi.reorderNotebooks(parent, siblings)
    await loadNotebooks()
  } catch (e) {
    ElMessage.error(errText(e, '排序失败'))
  }
}

// ---------------------------------------------------------------- 反向链接

async function loadBacklinks() {
  const id = current.value?.id
  if (!id) {
    backlinks.value = []
    return
  }
  try {
    const res = await notesApi.backlinks(id)
    // 请求在飞时用户可能已经切走，别把上一篇的反向链接贴到这一篇上
    if (current.value?.id === id) backlinks.value = res.items
  } catch {
    backlinks.value = []
  }
}

// ------------------------------------------------------------ 置顶与标签

async function togglePin() {
  const note = current.value
  if (!note) return
  const saved = await flushNow()
  if (!saved) return
  try {
    const res = await notesApi.updateNote(note.id, {
      pinned: !note.pinned,
      contentVersion: savedVersion.value,
    })
    current.value = res
    savedVersion.value = res.contentVersion
    patchListItem(res)
    // 置顶会改变叶子在列表里的位置：有结果区在显示时刷新它，然后重拉已展开的分支
    if (!browsing.value) await loadNotes(true)
    await reloadTree()
  } catch (e) {
    ElMessage.error(errText(e, '置顶失败'))
  }
}

/** 写标签：标签不递增内容版本，所以乐观锁用当前版本号即可 */
async function setTags(next: string[]) {
  const note = current.value
  if (!note) return
  try {
    const res = await notesApi.updateNote(note.id, { tags: next })
    current.value = res
    patchListItem(res)
    void loadTags()
    if (tagFilter.value) await loadNotes(true)
  } catch (e) {
    ElMessage.error(errText(e, '标签保存失败'))
  }
}
async function addTag() {
  if (!current.value) return
  let name = ''
  try {
    const res = await ElMessageBox.prompt('标签名，例如「读书」「项目A」', '添加标签', {
      confirmButtonText: '添加',
      cancelButtonText: '取消',
      inputPattern: /\S/,
      inputErrorMessage: '标签不能为空',
      inputPlaceholder: tagList.value[0]?.tag ? `已有：${tagList.value[0].tag}` : '',
    })
    name = (res.value || '').trim()
  } catch {
    return
  }
  if (!name) return
  if (current.value.tags.includes(name)) {
    ElMessage.info('这篇已经有这个标签了')
    return
  }
  await setTags([...current.value.tags, name])
}

async function removeTag(tag: string) {
  if (!current.value) return
  await setTags(current.value.tags.filter((t) => t !== tag))
}

// ------------------------------------------------------------ 版本历史

async function openHistory() {
  const note = current.value
  if (!note) return
  moreMenuOpen.value = false
  historyOpen.value = true
  revisionPreview.value = null
  loadingHistory.value = true
  try {
    const res = await notesApi.listRevisions(note.id)
    revisions.value = res.items
  } catch (e) {
    ElMessage.error(errText(e, '版本历史加载失败'))
  } finally {
    loadingHistory.value = false
  }
}

async function previewRevision(id: string) {
  const note = current.value
  if (!note) return
  try {
    const rev = await notesApi.getRevision(note.id, id)
    revisionPreview.value = {
      id: rev.id,
      title: rev.title,
      bodyHtml: rev.bodyHtml,
      createdAt: rev.createdAt,
    }
  } catch (e) {
    ElMessage.error(errText(e, '版本内容加载失败'))
  }
}

async function restoreRevision(id: string) {
  const note = current.value
  if (!note) return
  try {
    await ElMessageBox.confirm(
      '用这个版本覆盖当前正文？当前内容会先作为新版本保留下来，不会直接丢失。',
      '恢复历史版本',
      { confirmButtonText: '恢复', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  const saved = await flushNow()
  if (!saved) return
  try {
    const res = await notesApi.restoreRevision(note.id, id)
    current.value = res
    title.value = res.title
    html.value = res.bodyHtml
    savedVersion.value = res.contentVersion
    dirty = false
    saveState.value = 'saved'
    historyOpen.value = false
    revisionPreview.value = null
    patchListItem(res)
    ElMessage.success('已恢复到该版本')
  } catch (e) {
    ElMessage.error(errText(e, '恢复失败'))
  }
}

// ------------------------------------------------------------ 导出

function currentMarkdown(): string {
  const note = current.value
  return noteToMarkdown(html.value, {
    title: title.value,
    notebook: notebookNameOf(note?.notebookId),
    tags: note?.tags ?? [],
    createdAt: note?.createdAt,
    updatedAt: note?.updatedAt,
    // 插图在正文里是 `/notes/images/…` 相对路径；导出后离开本站就取不到了
    baseUrl: getApiBase(),
  })
}

function exportMarkdown() {
  if (!current.value) return
  moreMenuOpen.value = false
  const md = currentMarkdown()
  const name = markdownFilename(title.value)
  if (downloadText(name, md)) {
    ElMessage.success(`已导出 ${name}`)
  } else {
    // WebView 里 a[download] 可能被拦，兜底走剪贴板，别让用户点了没反应
    void copyMarkdown()
  }
}

async function copyMarkdown() {
  if (!current.value) return
  moreMenuOpen.value = false
  const md = currentMarkdown()
  try {
    await navigator.clipboard.writeText(md)
    ElMessage.success('Markdown 已复制到剪贴板')
  } catch {
    ElMessage.error('复制失败，请改用「导出 Markdown」')
  }
}

// ------------------------------------------------------------ 回收站

async function restoreFromTrash(note: TrashedNote) {
  try {
    await notesApi.restoreNote(note.id)
    trash.value = trash.value.filter((n) => n.id !== note.id)
    trashTotal.value = Math.max(0, trashTotal.value - 1)
    await Promise.all([loadNotebooks(), loadTags(), reloadTree()])
    if (!browsing.value) await loadNotes(true)
    void loadStats()
    ElMessage.success('已恢复到原来的笔记本')
  } catch (e) {
    ElMessage.error(errText(e, '恢复失败'))
  }
}

async function purgeFromTrash(note: TrashedNote) {
  try {
    await ElMessageBox.confirm(
      `彻底删除「${displayTitle(note.title)}」？正文与全部历史版本都会被销毁，无法恢复。`,
      '彻底删除',
      { confirmButtonText: '彻底删除', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await notesApi.purgeNote(note.id)
    trash.value = trash.value.filter((n) => n.id !== note.id)
    trashTotal.value = Math.max(0, trashTotal.value - 1)
    void loadStats()
  } catch (e) {
    ElMessage.error(errText(e, '彻底删除失败'))
  }
}

async function emptyTrash() {
  try {
    await ElMessageBox.confirm(
      `清空回收站里的 ${trashTotal.value} 篇笔记？这会销毁正文与全部历史版本，无法恢复。`,
      '清空回收站',
      { confirmButtonText: '清空', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  try {
    const res = await notesApi.emptyTrash()
    trash.value = []
    trashTotal.value = 0
    ElMessage.success(`已清空 ${res.deleted} 篇`)
    // 「最近删除」这一行只在有内容时显示，清空后要连同徽记一起消失；
    // 还停在回收站视图里会看到一块没有入口的空页，所以顺手退回目录
    void loadStats()
    filter.value = { type: 'all' }
  } catch (e) {
    ElMessage.error(errText(e, '清空失败'))
  }
}

// 冲突：载入服务器版本（放弃本地）或保留本地覆盖
async function takeServerVersion() {
  const c = conflict.value
  if (!c || !current.value) return
  title.value = c.title
  html.value = c.bodyHtml
  savedVersion.value = c.contentVersion
  dirty = false
  conflict.value = null
  saveState.value = 'saved'
  // 顺手把完整正文取回来（冲突响应里只带了服务器版本的关键字段）
  const note = await notesApi.getNote(current.value.id).catch(() => null)
  if (note) {
    current.value = note
    title.value = note.title
    html.value = note.bodyHtml
    savedVersion.value = note.contentVersion
  }
  if (current.value) patchListItem(current.value)
}

async function keepMine() {
  conflict.value = null
  dirty = true
  await save(true)
}

// ---------------------------------------------------------------- 生命周期

async function onBeforeUnload(e: BeforeUnloadEvent) {
  if (!dirty) return
  e.preventDefault()
  e.returnValue = ''
}

function onVisibility() {
  if (document.visibilityState === 'hidden') void save()
}

function onKeydown(e: KeyboardEvent) {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
    e.preventDefault()
    void save(true)
  }
  // 顶部「新建笔记」删掉后，快捷键是主要的「随手新建」入口：
  // 落到当前选中的笔记本，没有选中就落到第一本
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'n') {
    e.preventDefault()
    void createNote()
  }
  if (e.key === 'Escape') {
    if (draftOpen.value) {
      cancelDraft()
      return
    }
    if (renamingId.value) {
      cancelRename()
      return
    }
    closeMenus()
    historyOpen.value = false
    revisionPreview.value = null
  }
}

function closeMenus() {
  menuFor.value = null
  noteMenuFor.value = null
  moveMenuOpen.value = false
  moreMenuOpen.value = false
}

onMounted(async () => {
  // 首屏不需要结果列表：没有搜索词也没有标签时，左栏就是一棵树
  await Promise.all([loadNotebooks(), loadTags(), loadStats()])
  // 深链 `/notebooks?note=<id>`：正文里的互链、书签、外部跳转都用这个形态进来
  const deep = typeof route.query.note === 'string' ? route.query.note : ''
  if (deep) {
    await openNote(deep)
    // id 已经不存在（删了或不是自己的）就把地址清干净，别让人反复刷新一篇空的
    if (!current.value) syncNoteQuery(null)
    // 打开的那篇在哪本，就把那本展开并滚进视野：否则右栏有内容、左栏一片折叠
    const nbId = current.value?.notebookId
    if (nbId) {
      expanded.value = new Set([...expanded.value, nbId])
      void loadChildNotes(nbId).then(() => {
        document.querySelector(`[data-note-id="${deep}"]`)?.scrollIntoView({ block: 'nearest' })
      })
    }
  }
  // 首屏展开第一本有笔记的笔记本：一进来就能看到「笔记本 → 笔记」这层关系，
  // 而不是对上排文件夹发呆。全是空本时展开第一本，让「新建笔记」的落点在眼前。
  const first = notebooks.value.find((n) => n.noteCount > 0) ?? notebooks.value[0]
  if (first) {
    expanded.value = new Set([...expanded.value, first.id])
    void loadChildNotes(first.id)
  }
  window.addEventListener('beforeunload', onBeforeUnload)
  document.addEventListener('visibilitychange', onVisibility)
  document.addEventListener('keydown', onKeydown)
  document.addEventListener('click', closeMenus)
})

onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', onBeforeUnload)
  document.removeEventListener('visibilitychange', onVisibility)
  document.removeEventListener('keydown', onKeydown)
  document.removeEventListener('click', closeMenus)
  if (saveTimer) window.clearTimeout(saveTimer)
  if (searchTimer) window.clearTimeout(searchTimer)
  clearHoverExpand()
})

onBeforeRouteLeave(async () => {
  await flushNow()
  return true
})
</script>

<template>
  <div class="nb">
    <!--
      左栏是一条滚动流：搜索 → 笔记本树 → 标签 → 最近删除。
      笔记不再是「树下面另开一段列表」，而是直接挂在所属笔记本下面当叶子，
      这样找笔记只有一条路径：展开哪本就点哪本下面的标题。
      新建笔记不再有顶部常驻按钮：它挂在每个笔记本行上（选中行常显），
      因为「新建」必须先回答「建到哪本」——一个不知道落到哪的按钮是噪音。
    -->
    <aside class="nb-aside" :class="{ open: drawerOpen }">
      <div class="aside-head">
        <div class="aside-search">
          <AppIcon name="search" :size="15" />
          <input v-model="q" type="search" placeholder="搜索笔记" aria-label="搜索笔记" />
          <button v-if="q" type="button" class="clear" aria-label="清空搜索" @click="q = ''">
            <AppIcon name="x" :size="13" />
          </button>
        </div>
      </div>

      <div class="aside-scroll">
        <!--
          结果区：搜索与标签筛选共用这一块。
          此时笔记本树整块让开——一列里只允许一套列表在滚，这是「不乱」的前提。
        -->
        <section v-if="!browsing" class="results">
          <div class="results-head">
            <span class="results-label">
              <AppIcon :name="tagFilter ? 'tag' : 'search'" :size="12" />
              <template v-if="tagFilter">#{{ tagFilter }}</template>
              <template v-else>「{{ q.trim() }}」</template>
            </span>
            <span class="results-count">{{ notesTotal }}</span>
            <button
              type="button"
              class="results-clear"
              title="退出筛选，回到笔记本"
              @click="clearResults"
            >
              清除
            </button>
          </div>

          <div v-if="loadingList && !notes.length" class="hint">加载中…</div>
          <button
            v-for="n in notes"
            :key="n.id"
            :data-note-id="n.id"
            type="button"
            class="leaf"
            :class="{ on: n.id === current?.id }"
            :title="n.excerpt || displayTitle(n.title)"
            @click="openNote(n.id)"
          >
            <AppIcon v-if="n.pinned" name="pin" :size="11" class="pin" />
            <span class="leaf-text">{{ displayTitle(n.title) }}</span>
            <!-- 跨本搜索时所属笔记本才有信息量；树里的叶子不重复这一串灰字 -->
            <span v-if="notebookNameOf(n.notebookId)" class="leaf-sub">
              {{ notebookNameOf(n.notebookId) }}
            </span>
          </button>
          <div v-if="!loadingList && !notes.length" class="hint">
            {{ tagFilter ? `没有标着 #${tagFilter} 的笔记` : '没有匹配的笔记' }}
          </div>
          <button v-if="hasMore" type="button" class="more" @click="loadMore">
            加载更多（{{ notes.length }} / {{ notesTotal }}）
          </button>
        </section>

        <template v-else>
        <div class="sec-head"><span>笔记本</span></div>

        <div v-for="nb in flatTree" :key="nb.id" class="nb-branch">
          <div
            class="nb-row-wrap"
            :data-nb-id="nb.id"
            :class="{
              'drop-into': dropKey === `nb:${nb.id}`,
              'drop-before': dropKey === `nbpos:${nb.id}:before`,
              'drop-after': dropKey === `nbpos:${nb.id}:after`,
              'drag-live': !!dragNote,
            }"
            @contextmenu.prevent.stop="toggleMenu(nb.id)"
            @dragover="overNotebook($event, nb)"
            @dragleave="clearHoverExpand"
            @drop.prevent="dropOnNotebook(nb)"
          >
            <!-- 落点直接说人话：整行高亮之外再给一句「移到「X」」 -->
            <span v-if="dropKey === `nb:${nb.id}`" class="drop-label" aria-hidden="true">
              移到「{{ nb.name }}」
            </span>
            <!-- 改名也走行内输入：不弹窗，视线不离开树 -->
            <div
              v-if="renamingId === nb.id"
              class="draft-row"
              :style="{ marginLeft: `${6 + nb.level * 12}px` }"
            >
              <AppIcon name="book" :size="15" class="draft-icon" />
              <input
                :ref="setRenameEl"
                v-model="renameName"
                class="draft-input"
                aria-label="笔记本名称"
                @keydown="onRenameKey($event, nb)"
                @blur="commitRename(nb)"
              />
              <span class="draft-tip" title="回车保存">↵ 保存</span>
            </div>

            <template v-else>
            <button
              type="button"
              class="nav-row nb-row"
              draggable="true"
              :class="{ on: activeNotebookId === nb.id }"
              :style="{ paddingLeft: `${6 + nb.level * 12}px` }"
              @click="selectNotebook(nb.id)"
              @dragstart="onNotebookDragStart($event, nb)"
              @dragend="clearDrag"
            >
              <span
                class="caret"
                role="button"
                tabindex="0"
                :aria-label="expanded.has(nb.id) ? '折叠' : '展开'"
                :aria-expanded="expanded.has(nb.id)"
                @click.stop="toggleExpand(nb.id)"
                @keydown.enter.stop="toggleExpand(nb.id)"
              >
                <AppIcon :name="expanded.has(nb.id) ? 'down' : 'right'" :size="12" />
              </span>
              <AppIcon name="book" :size="15" />
              <span class="nav-name">{{ nb.name }}</span>
              <span class="nav-count">{{ nb.noteCount || '' }}</span>
            </button>
            <!-- 选中行的 ＋ 常显：这就是「在这本里新建」的唯一入口，不该靠悬停才发现 -->
            <div class="row-acts" :class="{ always: activeNotebookId === nb.id }">
              <button
                class="row-act"
                type="button"
                title="在此笔记本中新建笔记"
                aria-label="在此笔记本中新建笔记"
                @click.stop="createNote(nb.id)"
              >
                <AppIcon name="plus" :size="13" />
              </button>
              <button
                class="row-act"
                type="button"
                title="更多：新建子分类 / 重命名 / 删除"
                aria-label="笔记本操作"
                :aria-expanded="menuFor === nb.id"
                @click.stop="toggleMenu(nb.id)"
              >
                <AppIcon name="more" :size="14" />
              </button>
            </div>
            </template>

            <div v-if="menuFor === nb.id" class="row-menu" :class="{ up: menuUp }" @click.stop>
              <button type="button" @click="createNote(nb.id)">
                <AppIcon name="plus" :size="13" />新建笔记
              </button>
              <button type="button" @click="startCreate(nb.id)">
                <AppIcon name="plus" :size="13" />新建子分类
              </button>
              <div class="menu-sep" />
              <button type="button" @click="startRename(nb)">重命名</button>
              <button type="button" class="danger" @click="removeNotebook(nb)">删除</button>
            </div>
          </div>

          <template v-if="expanded.has(nb.id)">
            <!-- 子分类的输入框紧贴父行、缩进一级：在哪一层新建一目了然 -->
            <template v-if="draftOpen && draftParent === nb.id">
              <div class="draft-row" :style="{ marginLeft: `${18 + nb.level * 12}px` }">
                <AppIcon name="book" :size="15" class="draft-icon" />
                <input
                  :ref="setDraftEl"
                  v-model="draftName"
                  class="draft-input"
                  placeholder="子分类名称"
                  aria-label="新建子分类名称"
                  @keydown="onDraftKey"
                  @blur="onDraftBlur"
                />
                <span class="draft-tip">↵</span>
              </div>
              <div v-if="draftError" class="draft-error">{{ draftError }}</div>
            </template>

            <div v-if="childLoading[nb.id]" class="hint">加载中…</div>
            <div
              v-for="n in childNotes[nb.id] || []"
              :key="n.id"
              :data-note-id="n.id"
              class="leaf-row"
              :class="{ on: n.id === current?.id }"
              :style="{ paddingLeft: `${51 + nb.level * 12}px` }"
              draggable="true"
              @dragstart="onNoteDragStart($event, n)"
              @dragend="clearDrag"
            >
              <button
                type="button"
                class="leaf"
                :title="n.excerpt || displayTitle(n.title)"
                @click="openNote(n.id)"
              >
                <AppIcon v-if="n.pinned" name="pin" :size="11" class="pin" />
                <span class="leaf-text">{{ displayTitle(n.title) }}</span>
              </button>
              <!-- 行尾「⋯」：置顶 / 移动 / 删除都不用先打开这篇 -->
              <button
                type="button"
                class="leaf-act"
                title="更多：置顶 / 移动到 / 删除"
                aria-label="笔记操作"
                :aria-expanded="noteMenuFor === n.id"
                @click.stop="toggleNoteMenu(n.id)"
              >
                <AppIcon name="more" :size="13" />
              </button>

              <div
                v-if="noteMenuFor === n.id"
                class="note-menu"
                :class="{ up: noteMenuUp }"
                @click.stop
              >
                <button type="button" @click="togglePinById(n)">
                  <AppIcon name="pin" :size="13" />{{ n.pinned ? '取消置顶' : '置顶' }}
                </button>
                <div class="menu-sep" />
                <div class="menu-label">移动到</div>
                <button
                  v-for="t in flatTree"
                  :key="t.id"
                  type="button"
                  :disabled="t.id === n.notebookId"
                  :style="{ paddingLeft: `${12 + t.level * 12}px` }"
                  @click="moveNoteTo(n, t.id)"
                >
                  <AppIcon name="book" :size="12" />{{ t.name }}
                </button>
                <div class="menu-sep" />
                <button
                  type="button"
                  class="danger"
                  @click="removeNoteById(n.id, displayTitle(n.title))"
                >
                  <AppIcon name="trash" :size="13" />删除
                </button>
              </div>
            </div>
            <!-- 空笔记本给一个能点的下一步，而不是一句「还没有笔记」 -->
            <button
              v-if="!childLoading[nb.id] && !(childNotes[nb.id] || []).length"
              type="button"
              class="empty-cta"
              :style="{ paddingLeft: `${51 + nb.level * 12}px` }"
              @click="createNote(nb.id)"
            >
              <AppIcon name="plus" :size="12" />新建笔记
            </button>
            <button
              v-if="(childNotes[nb.id] || []).length < (childTotal[nb.id] || 0)"
              type="button"
              class="more"
              :style="{ paddingLeft: `${51 + nb.level * 12}px` }"
              @click="loadMoreChild(nb.id)"
            >
              加载更多（{{ (childNotes[nb.id] || []).length }} / {{ childTotal[nb.id] }}）
            </button>
          </template>
        </div>

        <!-- 根级草稿落在树尾：新笔记本就出现在这个位置，不用再找 -->
        <template v-if="draftOpen && draftParent === null">
          <div class="draft-row root">
            <AppIcon name="book" :size="15" class="draft-icon" />
            <input
              :ref="setDraftEl"
              v-model="draftName"
              class="draft-input"
              placeholder="笔记本名称"
              aria-label="新建笔记本名称"
              @keydown="onDraftKey"
              @blur="onDraftBlur"
            />
            <span class="draft-tip" title="回车创建">↵</span>
          </div>
          <div v-if="draftError" class="draft-error">{{ draftError }}</div>
        </template>

        <button
          v-if="!(draftOpen && draftParent === null)"
          type="button"
          class="new-nb"
          :class="{ first: !flatTree.length }"
          @click="startCreate(null)"
        >
          <AppIcon name="plus" :size="13" />
          <span>{{ flatTree.length ? '新建笔记本' : '先新建一个笔记本' }}</span>
        </button>

        <template v-if="tagList.length">
          <div class="sec-head"><span>标签</span></div>
          <div class="tag-cloud">
            <button
              v-for="t in tagList"
              :key="t.tag"
              type="button"
              class="tag-chip"
              :class="{ on: tagFilter === t.tag }"
              @click="toggleTagFilter(t.tag)"
            >
              #{{ t.tag }}<span>{{ t.count }}</span>
            </button>
          </div>
        </template>

        <!-- 回收站是低频入口：放最后，并且只在真有东西时出现。空的回收站不需要一行常驻导航 -->
        <div v-if="stats.trash || filter.type === 'trash'" class="trash-block">
          <button
            type="button"
            class="nav-row trash-entry"
            :class="{ on: filter.type === 'trash' }"
            @click="selectFilter({ type: 'trash' })"
          >
            <span class="caret-space" />
            <AppIcon name="trash" :size="14" />
            <span class="nav-name">最近删除</span>
            <span class="nav-count">{{ stats.trash }}</span>
          </button>

          <template v-if="filter.type === 'trash'">
            <div class="trash-tip">
              保留 {{ trashRetention }} 天，到期自动清理；图片跟着笔记一起删。
            </div>
            <div v-for="n in trash" :key="n.id" class="trash-row">
              <div class="trash-main">
                <span class="leaf-text">{{ displayTitle(n.title) }}</span>
                <span class="trash-sub">删除于 {{ shortTime(n.deletedAt) }}</span>
              </div>
              <div class="trash-acts">
                <button type="button" @click="restoreFromTrash(n)">恢复</button>
                <button type="button" class="danger" @click="purgeFromTrash(n)">彻底删除</button>
              </div>
            </div>
            <div v-if="loadingList" class="hint">加载中…</div>
            <div v-else-if="!trash.length" class="hint">回收站是空的</div>
            <div v-else-if="trashTotal > trash.length" class="hint">
              只显示最近 {{ trash.length }} 篇（共 {{ trashTotal }} 篇）
            </div>
            <button v-if="trashTotal" type="button" class="more danger" @click="emptyTrash">
              清空回收站
            </button>
          </template>
        </div>
        </template>
      </div>

      <div class="aside-foot">
        <button
          type="button"
          class="sort-btn"
          :title="sort === 'updated' ? '当前按更新时间，点一下改成按创建时间' : '当前按创建时间，点一下改成按更新时间'"
          @click="toggleSort"
        >
          {{ sort === 'updated' ? '按更新' : '按创建' }}
          <AppIcon name="down" :size="12" />
        </button>
      </div>
    </aside>

    <button
      v-if="drawerOpen"
      class="nb-scrim"
      type="button"
      aria-label="关闭目录"
      @click="drawerOpen = false"
    />

    <!-- 右栏：文档区。面包屑 → 标题 → 元信息 → 标签 → 工具栏 → 正文 → 状态条 -->
    <section class="nb-body">
      <header class="doc-head">
        <div class="doc-bar">
          <button class="m-aside-btn" type="button" aria-label="打开目录" @click="drawerOpen = true">
            <AppIcon name="menu" :size="17" />
          </button>

          <nav class="crumb" aria-label="当前位置">
            <span class="crumb-root">笔记</span>
            <template v-if="current || filter.type !== 'all'">
              <span class="crumb-sep" aria-hidden="true">/</span>
              <button type="button" class="crumb-link" @click="gotoNoteNotebook">
                {{ noteNotebookName }}
              </button>
            </template>
            <template v-if="current && filter.type !== 'trash'">
              <span class="crumb-sep" aria-hidden="true">/</span>
              <span class="crumb-now">{{ displayTitle(title) }}</span>
            </template>
          </nav>

          <div v-if="current && filter.type !== 'trash'" class="doc-actions">
            <span
              class="save"
              :class="saveState"
              role="button"
              tabindex="0"
              :title="saveLabel"
              @click="saveState === 'error' ? save(true) : undefined"
              @keydown.enter="saveState === 'error' ? save(true) : undefined"
            >
              <span class="dot" aria-hidden="true" />
              {{ saveLabel }}
            </span>

            <button
              class="icon-btn pin-btn"
              type="button"
              :class="{ on: current.pinned }"
              :title="current.pinned ? '取消置顶' : '置顶'"
              :aria-pressed="current.pinned"
              @click="togglePin"
            >
              <AppIcon name="pin" :size="16" />
            </button>

            <div class="move-wrap">
              <button
                class="icon-btn"
                type="button"
                title="移动到笔记本"
                aria-label="移动到笔记本"
                @click.stop="moveMenuOpen = !moveMenuOpen"
              >
                <AppIcon name="move" :size="16" />
              </button>
              <div v-if="moveMenuOpen" class="move-menu" @click.stop>
                <button
                  v-for="nb in flatTree"
                  :key="nb.id"
                  type="button"
                  :class="{ on: current.notebookId === nb.id }"
                  :style="{ paddingLeft: `${10 + nb.level * 12}px` }"
                  @click="moveTo(nb.id)"
                >
                  {{ nb.name }}
                </button>
                <div v-if="!flatTree.length" class="menu-empty">还没有笔记本</div>
              </div>
            </div>

            <button
              class="icon-btn outline-btn"
              type="button"
              :class="{ on: outlineOn }"
              title="显示 / 收起大纲"
              aria-label="显示或收起大纲"
              :aria-pressed="outlineOn"
              @click="toggleOutline"
            >
              <AppIcon name="list" :size="16" />
            </button>

            <div class="more-wrap">
              <button
                class="icon-btn"
                type="button"
                title="更多操作"
                aria-label="更多操作"
                :aria-expanded="moreMenuOpen"
                @click.stop="moreMenuOpen = !moreMenuOpen"
              >
                <AppIcon name="more" :size="16" />
              </button>
              <div v-if="moreMenuOpen" class="more-menu" @click.stop>
                <button type="button" class="m-only" @click="togglePin">
                  <AppIcon name="pin" :size="14" />
                  <span>{{ current.pinned ? '取消置顶' : '置顶笔记' }}</span>
                </button>
                <button type="button" class="m-only" @click="toggleOutline">
                  <AppIcon name="list" :size="14" />
                  <span>{{ outlineOn ? '收起大纲' : '显示大纲' }}</span>
                </button>
                <button type="button" @click="openHistory">
                  <AppIcon name="clock" :size="14" />
                  <span>版本历史</span>
                </button>
                <button type="button" @click="addTag">
                  <AppIcon name="tag" :size="14" />
                  <span>添加标签</span>
                </button>
                <button type="button" @click="exportMarkdown">
                  <AppIcon name="download" :size="14" />
                  <span>导出 Markdown</span>
                </button>
                <button type="button" @click="copyMarkdown">
                  <AppIcon name="copy" :size="14" />
                  <span>复制 Markdown</span>
                </button>
                <button type="button" class="danger" @click="removeNote">
                  <AppIcon name="trash" :size="14" />
                  <span>删除笔记</span>
                </button>
              </div>
            </div>
          </div>
        </div>

        <template v-if="current && filter.type !== 'trash'">
          <input
            v-model="title"
            class="doc-title"
            type="text"
            placeholder="无标题笔记"
            aria-label="笔记标题"
            maxlength="200"
            @input="markDirty"
          />
          <!-- 元信息与标签并成一行：标签常显但不再单独占一整行高度 -->
          <div class="doc-meta">
            <span>{{ metaLine }}</span>
            <span class="meta-dot" aria-hidden="true">·</span>
            <span>{{ wordCount }} 字</span>
            <span v-if="tagFilter" class="meta-tag">筛选 #{{ tagFilter }}</span>
            <span class="tag-line">
              <span v-for="t in current.tags" :key="t" class="chip">
                <span class="chip-text">#{{ t }}</span>
                <button type="button" class="chip-x" :aria-label="`移除标签 ${t}`" @click="removeTag(t)">
                  <AppIcon name="x" :size="10" />
                </button>
              </span>
              <button type="button" class="chip add" @click="addTag">
                <AppIcon name="tag" :size="11" />
                <span>{{ current.tags.length ? '添加' : '添加标签' }}</span>
              </button>
            </span>
          </div>
        </template>

        <div v-else class="doc-meta">
          <span>{{ filter.type === 'trash' ? `回收站里有 ${trashTotal} 篇笔记` : '选一篇笔记，或新建' }}</span>
        </div>
      </header>

      <div v-if="conflict && filter.type !== 'trash'" class="conflict">
        <span>这篇笔记在别处更新过，当前显示的是你本地的内容。</span>
        <button type="button" @click="takeServerVersion">载入服务器版本</button>
        <button type="button" class="primary" @click="keepMine">保留我的</button>
      </div>

      <NoteEditor
        v-if="current && filter.type !== 'trash'"
        ref="editorRef"
        v-model="html"
        :outline="outlineOn"
        :self-id="current.id"
        placeholder="从这里开始写。支持标题、列表、引用、代码块与插图。"
        @dirty="markDirty"
        @open-note="openNote"
      />

      <!-- 反向链接：谁引用了这一篇。写在正文里的链接是唯一真值，这里只是它的视图 -->
      <div v-if="current && filter.type !== 'trash' && backlinks.length" class="backlinks">
        <span class="bl-label">
          <AppIcon name="link" :size="13" />
          {{ backlinks.length }} 篇笔记链到这里
        </span>
        <div class="bl-list">
          <button
            v-for="b in backlinks.slice(0, 6)"
            :key="b.id"
            type="button"
            class="bl-chip"
            :title="b.excerpt"
            @click="openNote(b.id)"
          >
            {{ displayTitle(b.title) }}
          </button>
          <span v-if="backlinks.length > 6" class="bl-more">等 {{ backlinks.length }} 篇</span>
        </div>
      </div>

      <!--
        空态只属于「没有打开任何笔记」：必须自己起一条 v-if 链。
        之前它挂在反向链接的 v-else 上，结果是「打开一篇没有反向链接的笔记」
        也会在正文下面顶出一块大空态，看着像两页内容叠在一起。
      -->
      <div v-if="filter.type === 'trash'" class="nb-placeholder">
        <div class="ph-mark">拾</div>
        <p class="ph-title">回收站里的笔记只能恢复或彻底删除</p>
        <p class="ph-sub">
          恢复后会回到原来的笔记本，标签与历史版本都还在；彻底删除会连历史版本一起销毁，无法撤销。
        </p>
      </div>

      <div v-else-if="!current" class="nb-placeholder">
        <div class="empty-art" aria-hidden="true"><ThemeArtwork /></div>
        <div class="ph-mark">拾</div>
        <p class="ph-title">笔记是系统的长文，备忘录是零散的碎片</p>
        <p class="ph-sub">
          按笔记本组织，写的时候自动保存；这里的内容不进「问一句」，也不会被模型改写。
        </p>
        <button v-if="flatTree.length" type="button" class="ph-btn" @click="createNote()">
          <AppIcon name="plus" :size="15" />
          新建笔记
        </button>
        <button v-else type="button" class="ph-btn" @click="startCreate(null)">
          <AppIcon name="plus" :size="15" />
          新建第一个笔记本
        </button>
      </div>

    </section>

    <!-- 版本历史：右侧抽屉，选一版预览后可恢复 -->
    <aside v-if="historyOpen" class="history">
      <header class="history-head">
        <span>版本历史</span>
        <button type="button" aria-label="关闭版本历史" @click="historyOpen = false">
          <AppIcon name="x" :size="14" />
        </button>
      </header>

      <div class="history-body">
        <div class="history-list">
          <div v-if="loadingHistory" class="list-hint">加载中…</div>
          <div v-else-if="!revisions.length" class="list-hint">
            还没有历史版本。同一篇里间隔不足 5 分钟的改动会合并成一条。
          </div>
          <button
            v-for="r in revisions"
            :key="r.id"
            type="button"
            class="rev-item"
            :class="{ on: revisionPreview?.id === r.id }"
            @click="previewRevision(r.id)"
          >
            <div class="rev-time">{{ shortTime(r.createdAt) }}</div>
            <div class="rev-title">{{ displayTitle(r.title) }} · v{{ r.contentVersion }}</div>
            <div class="rev-excerpt">{{ r.excerpt || '（空白）' }}</div>
          </button>
        </div>

        <div v-if="revisionPreview" class="rev-preview">
          <div class="rp-head">
            <span>预览 · {{ shortTime(revisionPreview.createdAt) }}</span>
            <button type="button" class="rp-restore" @click="restoreRevision(revisionPreview.id)">
              恢复此版本
            </button>
          </div>
          <div class="rp-body">
            <NoteEditor
              :model-value="revisionPreview.bodyHtml"
              :editable="false"
              :toolbar="false"
              placeholder=""
            />
          </div>
        </div>
      </div>
    </aside>
  </div>
</template>

<style scoped>
.nb {
  position: relative;
  display: grid;
  grid-template-columns: 288px minmax(0, 1fr);
  height: 100%;
  min-height: 0;
  background: var(--surface);
}

/* ---------------- 左栏：一条滚动流 ---------------- */
.nb-aside {
  display: flex;
  flex-direction: column;
  min-height: 0;
  border-right: 1px solid var(--line);
  background: var(--surface-2);
}

.aside-head {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 11px 10px 9px;
  border-bottom: 1px solid var(--line);
}

.aside-search {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 9px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--muted);
}
.aside-search input {
  flex: 1;
  min-width: 0;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--ink);
  font-size: 13px;
}
.aside-search .clear {
  display: grid;
  place-items: center;
  width: 18px;
  height: 18px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
}

/* 新建笔记不再是顶部常驻按钮：入口挂在每个笔记本行上（选中行常显） */
.aside-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 6px 8px 14px;
}

/* 结果区（搜索 / 标签）：一张独立的卡，和下面的树明确分层 */
.results {
  margin: 2px 0 6px;
  padding: 8px 6px 6px;
  border: 1px solid var(--line);
  border-radius: var(--r);
  background: var(--surface);
}
.results-head {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 0 4px 6px;
}
.results-label {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  overflow: hidden;
  color: var(--ink);
  font-size: 12px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.results-count {
  flex: none;
  color: var(--muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
.results-clear {
  flex: none;
  margin-left: auto;
  padding: 2px 7px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
  font-size: 11.5px;
}
.results-clear:hover {
  background: var(--green-soft);
  color: var(--green);
}

/* 树行：笔记本、未分类共用一套，保证同一列的点击热区与基线一致 */
.nav-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: 7px;
  width: 100%;
  min-height: 30px;
  padding: 0 8px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--ink-2);
  font-size: 13px;
  line-height: 1.2;
  text-align: left;
}
.nav-row:hover {
  background: var(--green-soft);
  color: var(--ink);
}
/* 选中：浅绿底 + 左侧 2px 竖条。比整块深绿更克制，也不会把一列切成色块 */
.nav-row.on {
  background: var(--green-soft);
  box-shadow: inset 2px 0 0 var(--green);
  color: var(--green);
  font-weight: 600;
}
.nav-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.nav-count {
  flex: none;
  padding-right: 2px;
  color: var(--muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  letter-spacing: 0;
}
.nav-row.on .nav-count {
  color: var(--green);
}
.caret-space {
  width: 12px;
  flex: none;
}
.caret {
  display: grid;
  place-items: center;
  width: 20px;
  height: 24px;
  flex: none;
  border-radius: var(--r-sm);
  color: var(--muted);
  cursor: pointer;
}
.caret:hover {
  background: var(--surface-2);
  color: var(--ink);
}

.nb-row-wrap {
  position: relative;
  display: flex;
  align-items: center;
}
.nb-row {
  padding-right: 48px;
}
/* 行尾两个动作：＋（在此新建笔记）和 ⋯（更多）。
   平时淡出，悬停/聚焦/选中这一行时露出；触摸设备上没有 hover，一律常显。 */
.row-acts {
  position: absolute;
  right: 2px;
  display: flex;
  align-items: center;
  gap: 1px;
  opacity: 0;
  transition: opacity 0.12s;
}
/* 悬停时数字让位给动作按钮：一列里「数字＋＋＋⋯」并排太挤 */
.nb-row-wrap:hover .nav-count {
  opacity: 0;
}
.nav-count {
  transition: opacity 0.12s;
}
.nb-row-wrap:hover .row-acts,
.nb-row-wrap:focus-within .row-acts,
.nb-row-wrap:has(.nb-row.on) .row-acts,
.nb-row-wrap:has(.row-menu) .row-acts,
.row-acts.always {
  opacity: 1;
}
.row-act {
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
}
.row-act:hover {
  background: var(--surface-2);
  color: var(--green);
}
.row-act:focus-visible {
  outline: 2px solid var(--gold);
  outline-offset: 1px;
}

/* ---------------- 拖拽整理 ----------------
   拖笔记 = 换本（整行染色 + 一句「移到 X」），拖笔记本 = 同级排序（两行之间画插入线）。
   两种反馈刻意不一样：一个说「放进去」，一个说「插在这里」。 */
.leaf-row[draggable='true'],
.nb-row[draggable='true'] {
  cursor: grab;
}
.leaf-row:active,
.nb-row:active {
  cursor: grabbing;
}
/* 正在拖笔记时，所有笔记本行都轻微描边：先让人看见「这些地方都能放」 */
.nb-row-wrap.drag-live .nb-row {
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--green) 16%, transparent);
}
.nb-row-wrap.drag-live:hover .nb-row {
  background: var(--green-soft);
}
.nb-row-wrap.drop-into .nb-row,
.nav-row.drop-into {
  background: var(--green-soft);
  box-shadow: inset 0 0 0 1px var(--green);
}
/* 落点说明：整行高亮之外再给一句人话，避免「放下去到底去哪本」要靠猜 */
.drop-label {
  position: absolute;
  right: 6px;
  top: 50%;
  z-index: 4;
  transform: translateY(-50%);
  max-width: 55%;
  overflow: hidden;
  padding: 2px 7px;
  border-radius: 999px;
  background: var(--green);
  color: var(--on-primary);
  font-size: 10.5px;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
  pointer-events: none;
}
.nb-row-wrap.drop-before::before,
.nb-row-wrap.drop-after::after {
  content: '';
  position: absolute;
  left: 10px;
  right: 8px;
  z-index: 3;
  height: 2px;
  border-radius: 1px;
  background: var(--green);
}
.nb-row-wrap.drop-before::before {
  top: -1px;
}
.nb-row-wrap.drop-after::after {
  bottom: -1px;
}

/* 触摸设备没有 hover：动作必须常显，热区也要撑到 30px 才好点 */
@media (hover: none), (pointer: coarse) {
  .row-acts,
  .leaf-act {
    opacity: 1;
  }
  /* 手指比鼠标粗：行高统一抬到 36，叶子和动作按钮一起放大 */
  .nav-row,
  .leaf-row {
    min-height: 36px;
  }
  .nb-row {
    padding-right: 62px;
  }
  .row-act,
  .leaf-act {
    width: 30px;
    height: 30px;
  }
  .new-nb,
  .empty-cta {
    min-height: 40px;
  }
}
.row-menu,
.note-menu {
  position: absolute;
  right: 4px;
  top: 100%;
  z-index: 20;
  min-width: 148px;
  padding: 4px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  box-shadow: var(--shadow);
}
/* 叶子菜单里要列所有笔记本：本多的时候限高滚动，别顶出屏幕 */
.note-menu {
  min-width: 168px;
  max-height: 300px;
  overflow-y: auto;
}
.row-menu button,
.note-menu button {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 7px 9px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--ink);
  font-size: 13px;
  text-align: left;
}
.row-menu button:hover,
.note-menu button:hover {
  background: var(--surface-2);
}
.row-menu button.danger,
.note-menu button.danger {
  color: var(--danger);
}
.note-menu button:disabled {
  color: var(--muted);
  opacity: 0.55;
}
.note-menu .menu-label {
  padding: 5px 9px 3px;
  color: var(--muted);
  font-size: 10.5px;
  letter-spacing: 0.06em;
}
/* 贴着容器底的行：菜单向上弹，否则下半截被 aside-scroll 裁掉 */
.row-menu.up,
.note-menu.up {
  top: auto;
  bottom: 100%;
}
.menu-sep {
  height: 1px;
  margin: 4px 6px;
  background: var(--line);
}

/* 笔记叶子：整行是容器（缩进与选中态画在容器上），里面才是标题按钮 + 行尾 ⋯。
   这样「点标题打开」和「点 ⋯ 管理」是两个独立热区，不会互相抢。 */
.leaf-row {
  position: relative;
  display: flex;
  align-items: center;
  min-height: 28px;
  padding-right: 3px;
  border-radius: var(--r-sm);
  color: var(--ink-2);
  font-size: 12.5px;
}
.leaf-row:hover {
  background: var(--green-soft);
  color: var(--ink);
}
.leaf-row.on {
  background: var(--green-soft);
  box-shadow: inset 2px 0 0 var(--green);
  color: var(--green);
  font-weight: 600;
}
.leaf {
  display: flex;
  align-items: center;
  gap: 5px;
  flex: 1;
  min-width: 0;
  min-height: 28px;
  padding: 0 2px 0 4px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: inherit;
  font-size: inherit;
  font-weight: inherit;
  text-align: left;
}
/* 行尾 ⋯：平时淡出，悬停/选中/菜单打开时露出；触摸端常显 */
.leaf-act {
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  flex: none;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
  opacity: 0;
  transition: opacity 0.12s;
}
.leaf-row:hover .leaf-act,
.leaf-row:focus-within .leaf-act,
.leaf-row.on .leaf-act,
.leaf-row:has(.note-menu) .leaf-act {
  opacity: 1;
}
.leaf-act:hover {
  background: var(--surface-2);
  color: var(--green);
}
.leaf-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* 图钉用负外边距吃进左侧缩进区：有置顶的叶子文字不会比别的叶子右移 16px */
.leaf .pin {
  flex: none;
  margin-left: -16px;
  color: var(--gold);
}
.leaf-sub {
  flex: none;
  max-width: 88px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--muted);
  font-size: 10.5px;
  font-weight: 400;
}

.hint {
  padding: 4px 10px 4px 26px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.55;
}
.more {
  display: block;
  width: 100%;
  padding: 5px 8px 5px 26px;
  border: 0;
  background: transparent;
  color: var(--green);
  font-size: 11.5px;
  text-align: left;
}
.more:hover {
  text-decoration: underline;
}
.more.danger {
  color: var(--danger);
}

/* 分组标题：只做一次呼吸，不加按钮——新建入口在树尾，两个入口只会让人犹豫 */
.sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 13px 8px 5px;
  color: var(--muted);
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 0.08em;
}

/* 行内新建 / 改名：一个带绿边的输入行，位置就是新条目将来出现的位置 */
.draft-row {
  display: flex;
  align-items: center;
  gap: 7px;
  min-height: 30px;
  padding: 0 8px 0 4px;
  border-radius: var(--r-sm);
  background: var(--surface);
  box-shadow: inset 0 0 0 1px var(--green);
}
.draft-row.root {
  margin: 2px 0;
}
.nb-row-wrap .draft-row {
  flex: 1;
  min-width: 0;
}
.draft-icon {
  flex: none;
  color: var(--green);
}
.draft-input {
  flex: 1;
  min-width: 0;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--ink);
  font-family: inherit;
  font-size: 13px;
}
.draft-input::placeholder {
  color: var(--muted);
}
.draft-tip {
  flex: none;
  color: var(--muted);
  font-size: 10.5px;
  white-space: nowrap;
}
.draft-error {
  padding: 2px 10px 4px 30px;
  color: var(--danger);
  font-size: 11.5px;
  line-height: 1.4;
}

/* 树尾的常驻入口：与树行同高同缩进，读起来是「树里的下一步」而不是一个表单 */
.new-nb {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  min-height: 30px;
  margin-top: 2px;
  padding: 0 8px 0 26px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
  font-size: 12.5px;
  text-align: left;
}
.new-nb:hover {
  background: var(--green-soft);
  color: var(--green);
}
/* 一本笔记本都没有时，这是唯一的下一步：给主操作的分量，别让人找 */
.new-nb.first {
  min-height: 34px;
  padding-left: 10px;
  border: 1px solid var(--green);
  background: var(--green-soft);
  color: var(--green);
  font-weight: 600;
}
.new-nb:focus-visible {
  outline: 2px solid var(--gold);
  outline-offset: 1px;
}

/* 空笔记本 / 空列表里的下一步：能点的按钮，不是一句灰字 */
.empty-cta {
  display: flex;
  align-items: center;
  gap: 5px;
  width: 100%;
  min-height: 28px;
  padding: 0 8px 0 22px;
  border: 0;
  background: transparent;
  color: var(--green);
  font-size: 12px;
  text-align: left;
}
.empty-cta:hover {
  text-decoration: underline;
}

/* 回收站：低频入口，用一条分隔线和上面区分开，不再和笔记本混成一列 */
.trash-block {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px solid var(--line);
}
.trash-entry {
  color: var(--muted);
  font-size: 12.5px;
}
.trash-entry:hover {
  color: var(--ink);
}

.trash-tip {
  margin: 4px 4px 8px;
  padding: 7px 9px;
  border: 1px dashed var(--line-2);
  border-radius: var(--r-sm);
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.55;
}
.trash-row {
  padding: 6px 8px 8px 18px;
  border-radius: var(--r-sm);
}
.trash-row:hover {
  background: var(--surface);
}
.trash-main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.trash-sub {
  color: var(--muted);
  font-size: 11px;
}
.trash-acts {
  display: flex;
  gap: 6px;
  margin-top: 5px;
}
.trash-acts button {
  min-height: 24px;
  padding: 0 9px;
  border: 1px solid var(--line-2);
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--ink-2);
  font-size: 11.5px;
}
.trash-acts button:hover {
  border-color: var(--green);
  color: var(--green);
}
.trash-acts button.danger {
  color: var(--danger);
  border-color: color-mix(in srgb, var(--danger) 30%, transparent);
}

.tag-cloud {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 0 8px 6px;
}
.tag-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-height: 24px;
  padding: 0 8px;
  border: 1px solid var(--line);
  border-radius: var(--r);
  background: var(--surface);
  color: var(--ink-2);
  font-size: 11.5px;
}
.tag-chip span {
  color: var(--muted);
  font-size: 10.5px;
}
.tag-chip:hover {
  border-color: var(--green);
  color: var(--green);
}
.tag-chip.on {
  border-color: var(--green);
  background: var(--green-soft);
  color: var(--green);
}

.aside-foot {
  flex: none;
  display: flex;
  justify-content: flex-end;
  padding: 6px 12px;
  border-top: 1px solid var(--line);
}
.sort-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  border: 0;
  background: transparent;
  color: var(--muted);
  font-size: 11.5px;
}
.sort-btn:hover {
  color: var(--green);
}

/* ---------------- 右栏：文档区 ---------------- */
.nb-body {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  background: var(--surface);
}

.m-only {
  display: none;
}
.doc-head {
  flex: none;
  padding: 8px 0 0;
  border-bottom: 1px solid var(--line);
}
.doc-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 32px;
  padding: 0 22px;
}
.m-aside-btn {
  display: none;
}

.crumb {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 1;
  min-width: 0;
  font-size: 12.5px;
  color: var(--muted);
}
.crumb-root {
  color: var(--muted);
  font-size: 12.5px;
  white-space: nowrap;
}
.crumb-link {
  border: 0;
  padding: 0;
  background: transparent;
  color: var(--muted);
  font-size: 12.5px;
  white-space: nowrap;
}
.crumb-link:hover {
  color: var(--green);
}
.crumb-sep {
  color: var(--line-2);
}
.crumb-now {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--ink-2);
}

.doc-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: none;
}

.doc-title {
  display: block;
  width: 100%;
  max-width: 900px;
  padding: 0 22px;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--ink);
  font-size: 23px;
  font-weight: 650;
  line-height: 1.3;
  letter-spacing: -0.01em;
}
.doc-title::placeholder {
  color: var(--muted);
  font-weight: 550;
}

.doc-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
  padding: 2px 22px 8px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
  font-variant-numeric: tabular-nums;
}
.meta-dot {
  color: var(--line-2);
}
.meta-tag {
  padding: 1px 7px;
  border-radius: var(--r);
  background: var(--green-soft);
  color: var(--green);
  font-size: 11px;
}

.save {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding-right: 4px;
  color: var(--muted);
  font-size: 11.5px;
  white-space: nowrap;
  cursor: default;
}
.save .dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--line-2);
}
.save.saved .dot {
  background: var(--green-2);
}
.save.dirty .dot {
  background: var(--gold);
}
.save.saving .dot {
  background: var(--gold);
  animation: pulse 1s ease-in-out infinite;
}
.save.error {
  color: var(--danger);
  cursor: pointer;
}
.save.error .dot {
  background: var(--danger);
}
.save.conflict {
  color: var(--warn);
}
.save.conflict .dot {
  background: var(--warn);
}
@keyframes pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.3;
  }
}

.icon-btn {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
}
.icon-btn:hover {
  background: var(--surface-2);
  color: var(--ink);
}
.icon-btn.on {
  color: var(--gold);
  background: var(--gold-soft);
}

.move-wrap,
.more-wrap {
  position: relative;
}
.move-menu,
.more-menu {
  position: absolute;
  right: 0;
  top: 34px;
  z-index: 22;
  min-width: 168px;
  padding: 4px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  box-shadow: var(--shadow);
}
.move-menu {
  width: 190px;
  max-height: 280px;
  overflow-y: auto;
}
.move-menu button,
.more-menu button {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 7px 10px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--ink);
  font-size: 13px;
  text-align: left;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.move-menu button:hover,
.more-menu button:hover {
  background: var(--surface-2);
}
.move-menu button.on {
  color: var(--green);
  font-weight: 600;
}
.move-menu .menu-empty {
  padding: 8px 10px;
  color: var(--muted);
  font-size: 12px;
}
.more-menu button.danger {
  color: var(--danger);
}

.conflict {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding: 9px 22px;
  background: var(--warn-soft);
  color: var(--warn);
  font-size: 12.5px;
}
.conflict span {
  flex: 1;
  min-width: 200px;
}
.conflict button {
  min-height: 28px;
  padding: 0 10px;
  border: 1px solid color-mix(in srgb, var(--warn) 40%, transparent);
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--warn);
  font-size: 12px;
}
.conflict button.primary {
  background: var(--warn);
  border-color: var(--warn);
  color: var(--on-primary);
}

.tag-line {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  margin-left: 2px;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  min-height: 22px;
  padding: 0 4px 0 7px;
  border: 0;
  border-radius: 999px;
  background: var(--surface-2);
  color: var(--ink-2);
  font-size: 11px;
  line-height: 1;
}
.chip-text {
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chip-x {
  display: grid;
  place-items: center;
  width: 16px;
  height: 16px;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: var(--muted);
}
.chip-x:hover {
  background: var(--surface-2);
  color: var(--ink);
}
.chip.add {
  padding: 0 9px;
  border-style: dashed;
  background: transparent;
  color: var(--muted);
}
.chip.add:hover {
  border-color: var(--green);
  color: var(--green);
}

.doc-foot {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 7px 22px;
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
}

/* 反向链接条：压在正文和状态条之间，最多两行（多的折进「等 N 篇」） */
.backlinks {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  max-height: 74px;
  padding: 8px 22px;
  overflow: hidden;
  border-top: 1px solid var(--line);
  background: var(--surface);
}
.bl-label {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--muted);
  font-size: 11.5px;
}
.bl-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
}
.bl-chip {
  max-width: 190px;
  padding: 3px 9px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--surface-2);
  color: var(--ink-2);
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.bl-chip:hover {
  border-color: var(--green);
  color: var(--green);
}
.bl-more {
  align-self: center;
  color: var(--muted);
  font-size: 11.5px;
}

.nb-placeholder {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 40px 24px;
  text-align: center;
}
.empty-art {
  display: none;
}
.ph-mark {
  display: grid;
  place-items: center;
  width: 46px;
  height: 46px;
  margin-bottom: 8px;
  border-radius: var(--r);
  background: var(--green-soft);
  color: var(--green);
  font-size: 20px;
  font-weight: 600;
}
.ph-title {
  color: var(--ink);
  font-size: 15px;
  font-weight: 600;
}
.ph-sub {
  max-width: 420px;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.7;
}
.ph-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 36px;
  padding: 0 16px;
  margin-top: 12px;
  border: 0;
  border-radius: var(--r-sm);
  background: var(--green);
  color: var(--on-primary);
  font-size: 13px;
}
.ph-btn:hover {
  background: var(--green-2);
}

.nb-scrim {
  display: none;
}

/* ---------------- 版本历史 ---------------- */
.history {
  position: absolute;
  top: 0;
  right: 0;
  bottom: 0;
  z-index: 45;
  display: flex;
  flex-direction: column;
  width: min(420px, 92vw);
  border-left: 1px solid var(--line);
  background: var(--surface);
  box-shadow: var(--shadow-lg);
}
.history-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px;
  border-bottom: 1px solid var(--line);
  color: var(--ink);
  font-size: 13.5px;
  font-weight: 600;
}
.history-head button {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
}
.history-head button:hover {
  background: var(--surface-2);
  color: var(--ink);
}
.history-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.history-list {
  flex: 0 0 auto;
  max-height: 40%;
  overflow-y: auto;
  padding: 8px;
  border-bottom: 1px solid var(--line);
}
.list-hint {
  padding: 18px 10px;
  color: var(--muted);
  font-size: 12.5px;
  text-align: center;
}
.rev-item {
  display: block;
  width: 100%;
  padding: 8px 10px;
  margin-bottom: 2px;
  border: 1px solid transparent;
  border-radius: var(--r-sm);
  background: transparent;
  text-align: left;
}
.rev-item:hover {
  background: var(--surface-2);
}
.rev-item.on {
  background: var(--green-soft);
  border-color: color-mix(in srgb, var(--green) 20%, transparent);
}
.rev-time {
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 550;
}
.rev-title {
  margin-top: 2px;
  color: var(--ink-2);
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rev-excerpt {
  margin-top: 3px;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.rev-preview {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.rp-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 9px 14px;
  border-bottom: 1px solid var(--line);
  color: var(--muted);
  font-size: 12px;
}
.rp-restore {
  min-height: 28px;
  padding: 0 12px;
  border: 0;
  border-radius: var(--r-sm);
  background: var(--green);
  color: var(--on-primary);
  font-size: 12px;
}
.rp-restore:hover {
  background: var(--green-2);
}
.rp-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
  padding: 12px 16px;
  overflow: hidden;
}

/* ---------------- 响应式 ---------------- */
@media (max-width: 1180px) {
  .nb {
    grid-template-columns: 268px minmax(0, 1fr);
  }
}

@media (max-width: 860px) {
  .nb {
    grid-template-columns: minmax(0, 1fr);
  }
  .nb-aside {
    position: fixed;
    z-index: 40;
    top: 0;
    bottom: 0;
    left: 0;
    width: min(86vw, 320px);
    transform: translateX(-102%);
    transition: transform 0.2s cubic-bezier(0.22, 0.61, 0.36, 1);
    box-shadow: var(--shadow-lg);
    background: var(--surface);
  }
  .nb-aside.open {
    transform: translateX(0);
  }
  .nb-scrim {
    display: block;
    position: fixed;
    inset: 0;
    z-index: 30;
    border: 0;
    background: var(--overlay);
  }
  .m-aside-btn {
    display: grid;
    place-items: center;
    width: 32px;
    height: 32px;
    flex-shrink: 0;
    border: 0;
    border-radius: var(--r-sm);
    background: transparent;
    color: var(--muted);
  }
  .doc-bar {
    padding: 0 12px;
    gap: 8px;
  }
  .doc-title {
    padding: 0 12px;
    font-size: 17.5px;
    line-height: 1.35;
  }
  .doc-meta {
    padding: 1px 12px 4px;
    font-size: 11.5px;
    gap: 4px 6px;
  }
  .tag-line {
    gap: 4px;
    margin-left: 0;
  }
  .tag-line .chip {
    min-height: 24px;
    padding: 0 6px;
    font-size: 11px;
  }
  /* 手机上「已保存」已在头部、快捷键提示也无意义，底部状态条整块去掉，给正文让高度。 */
  .doc-foot {
    display: none;
  }
  .m-only {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .more-menu .m-only {
    display: flex;
    width: 100%;
  }
  .history {
    width: 100%;
  }
  .history-list {
    max-height: 34%;
  }
  /* 底部标签栏是文档流内的固定高度块，再补 padding 等于白白少掉一屏正文。 */
  .nb-body {
    padding-bottom: 0;
  }
}
</style>
