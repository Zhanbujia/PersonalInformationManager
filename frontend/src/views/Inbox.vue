<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import type { Item } from '@/types'
import { pushBackLayer } from '@/native/back'
import { ElMessage, ElMessageBox } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import { useItemsStore } from '@/stores/items'
import ItemCard from '@/components/ItemCard.vue'
import Pager from '@/components/Pager.vue'

const store = useItemsStore()
const route = useRoute()
const router = useRouter()
const pageEl = ref<HTMLElement | null>(null)
const drawerEl = ref<HTMLElement | null>(null)
const closeButton = ref<HTMLButtonElement | null>(null)
const fetchedItem = ref<Item | null>(null)
const detailLoading = ref(false)
const loadError = ref('')
const searchingComposing = ref(false)
let detailRequest = 0
let disposed = false
let returnFocus: HTMLElement | null = null

const q = ref((route.query.q as string) || '')
const kind = ref('')
const focus = ref<string | null>(null)
const activeId = ref<string | null>(null)
const drawerCard = ref<InstanceType<typeof ItemCard> | null>(null)
const activeItem = computed(() =>
  (fetchedItem.value?.id === activeId.value ? fetchedItem.value : null) ||
  store.list.find((i) => i.id === activeId.value))
const DRAWER_KINDS: Record<string, string> = { note: '备忘录', idea: '想法', link: '链接', todo: '待办' }
const drawerKind = computed(() =>
  activeItem.value ? DRAWER_KINDS[activeItem.value.kind] || activeItem.value.kind : '',
)
const drawerTime = computed(() =>
  activeItem.value
    ? new Date(activeItem.value.capturedAt).toLocaleString('zh-CN', {
        month: 'numeric',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      })
    : '',
)
const view = ref<'sticky' | 'list'>('sticky')
const page = ref(1)
const pageSize = ref(20)
const VIEW_KEY = 'pim.notes.view'

const kinds = [
  { value: '', label: '全部' },
  { value: 'note', label: '备忘录' },
  { value: 'idea', label: '想法' },
  { value: 'link', label: '链接' },
  { value: 'todo', label: '待办' },
]

const empty = computed(() => !store.loading && !loadError.value && store.list.length === 0)
let loadingList = false
let reloadRequested = false

async function load() {
  window.clearTimeout(debounce)
  if (loadingList) {
    reloadRequested = true
    return
  }
  loadingList = true
  // 文件归资料库：笔记页永远排除 file，和侧栏徽记的 notesTotal 同一口径
  store.filters = {
    q: q.value || undefined,
    kind: kind.value || undefined,
    excludeKind: 'file',
  }
  loadError.value = ''
  try {
    await store.fetch(true, pageSize.value, (page.value - 1) * pageSize.value)
  } catch {
    loadError.value = '记录加载失败，请重试'
  } finally {
    loadingList = false
    if (reloadRequested && !disposed) {
      reloadRequested = false
      await load()
    }
  }
}

const mobile = window.matchMedia('(max-width: 860px)').matches
view.value = mobile ? 'list' : 'sticky'
onMounted(() => {
  try {
    const saved = window.localStorage.getItem(mobile ? `${VIEW_KEY}.mobile` : VIEW_KEY)
    if (saved === 'list' || saved === 'sticky') view.value = saved
  } catch { /* 存储不可用时仍允许切换视图 */ }
  void load()
  void resolveFocus(route.query.focus)
  timer = window.setInterval(() => { void store.pollPending(); void pollDetail() }, 3000)
  window.addEventListener('keydown', onDrawerKeydown)
  window.addEventListener('beforeunload', beforeUnload)
})

const removeBackLayer = pushBackLayer(() => {
  if (!activeId.value && !detailLoading.value) return false
  void closeDrawer()
  return true
})
let timer: number | undefined
onUnmounted(() => {
  disposed = true
  detailRequest += 1
  window.clearInterval(timer)
  window.clearTimeout(debounce)
  removeBackLayer()
  unlockScroll()
  window.removeEventListener('keydown', onDrawerKeydown)
  window.removeEventListener('beforeunload', beforeUnload)
})
watch(() => route.query.focus, (v) => { void resolveFocus(v) })

async function resolveFocus(value: unknown) {
  const id = typeof value === 'string' ? value : null
  const request = ++detailRequest
  focus.value = id
  activeId.value = id
  fetchedItem.value = store.list.find((item) => item.id === id) || null
  detailLoading.value = false
  if (!id) return
  if (fetchedItem.value?.kind === 'file') {
    await router.replace({ name: 'library', query: { open: id } })
    return
  }
  if (fetchedItem.value) return
  detailLoading.value = true
  try {
    const item = await store.get(id)
    if (request !== detailRequest || disposed) return
    if (item.kind === 'file') {
      await router.replace({ name: 'library', query: { open: id } })
      return
    }
    fetchedItem.value = item
  } catch {
    if (request === detailRequest && !disposed) {
      ElMessage.error('无法打开记录，可能已删除或暂时无法连接')
      await router.replace({ query: { ...route.query, focus: undefined } })
    }
  } finally {
    if (request === detailRequest) detailLoading.value = false
  }
}

let confirmation: Promise<boolean> | null = null
function canDiscard(): Promise<boolean> {
  if (drawerCard.value?.isConfirming()) return Promise.resolve(false)
  if (drawerCard.value?.isSaving()) {
    ElMessage.info('正在保存，请稍候')
    return Promise.resolve(false)
  }
  if (!drawerCard.value?.isDirty()) return Promise.resolve(true)
  if (!confirmation) {
    confirmation = ElMessageBox.confirm('放弃本次修改？未保存的内容不会保留。', '放弃编辑', {
      confirmButtonText: '放弃修改', cancelButtonText: '继续编辑',
      closeOnClickModal: false,
    }).then(() => true, () => false).finally(() => { confirmation = null })
  }
  return confirmation
}
onBeforeRouteLeave(() => canDiscard())
onBeforeRouteUpdate((to, from) => to.query.focus !== from.query.focus ? canDiscard() : true)
function beforeUnload(event: BeforeUnloadEvent) {
  if (!drawerCard.value?.isDirty() && !drawerCard.value?.isSaving()) return
  event.preventDefault()
  event.returnValue = ''
}

let scrollHost: HTMLElement | null = null
let oldOverflow = ''
function unlockScroll() {
  if (scrollHost) scrollHost.style.overflow = oldOverflow
  scrollHost = null
}
watch(activeItem, async (item, previous) => {
  if (item && !previous) {
    returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    scrollHost = pageEl.value?.closest<HTMLElement>('.viewport') || null
    if (scrollHost) {
      oldOverflow = scrollHost.style.overflow
      scrollHost.style.overflow = 'hidden'
    }
    await nextTick()
    closeButton.value?.focus({ preventScroll: true })
  } else if (!item && previous) {
    unlockScroll()
    returnFocus?.focus({ preventScroll: true })
  }
})

function onDrawerKeydown(e: KeyboardEvent): void {
  if (!activeItem.value || confirmation || drawerCard.value?.isConfirming() || e.isComposing || e.keyCode === 229) return
  if (e.key === 'Escape') {
    e.preventDefault()
    void closeDrawer()
  }
  if (e.key === 'Tab') {
    const nodes = drawerEl.value?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), a[href]')
    if (!nodes?.length) return
    const first = nodes[0]!
    const last = nodes[nodes.length - 1]!
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault()
      last.focus()
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault()
      first.focus()
    }
  }
}

function onOpen(id: string): void {
  void router.push({ query: { ...route.query, focus: id } })
}

async function closeDrawer(): Promise<void> {
  await router.replace({ query: { ...route.query, focus: undefined } })
}

function setView(next: 'sticky' | 'list') {
  view.value = next
  try {
    window.localStorage.setItem(mobile ? `${VIEW_KEY}.mobile` : VIEW_KEY, next)
  } catch { /* 视图切换不依赖持久化 */ }
}

let debounce: number | undefined
function scheduleSearch() {
  window.clearTimeout(debounce)
  if (searchingComposing.value) return
  page.value = 1
  debounce = window.setTimeout(() => void load(), 320)
}
watch(q, scheduleSearch)

function scrollToTop() {
  const host = pageEl.value?.closest<HTMLElement>('.viewport')
  const behavior = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'
  if (host) host.scrollTo({ top: 0, behavior })
  else window.scrollTo({ top: 0, behavior })
}

function setKind(value: string): void {
  kind.value = value
  page.value = 1
  void load()
}

async function onPage(next: number): Promise<void> {
  page.value = next
  await load()
  await nextTick()
  scrollToTop()
}

async function onPageSize(size: number): Promise<void> {
  pageSize.value = size
  page.value = 1
  await load()
  await nextTick()
  scrollToTop()
}

async function onDelete(id: string) {
  try {
    await ElMessageBox.confirm('删除后记录会从备忘录消失（原文保留在库里，便于恢复）。', '确认删除', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await store.remove(id)
    if (activeId.value === id) await closeDrawer()
    if (!store.list.length && page.value > 1) {
      page.value -= 1
      await load()
    }
    ElMessage.success('已删除')
  } catch {
    ElMessage.error('删除失败，请重试')
  }
}

let pollingDetail = false
async function pollDetail() {
  const item = activeItem.value
  if (pollingDetail || !item || !['pending', 'running'].includes(item.analysisStatus)) return
  pollingDetail = true
  const request = detailRequest
  try {
    const updated = await store.get(item.id)
    if (!disposed && request === detailRequest && activeId.value === item.id) fetchedItem.value = updated
  } catch { /* 下轮继续，不影响编辑中的本地稿 */ }
  finally { pollingDetail = false }
}

async function onSaved(item: Item) {
  fetchedItem.value = item
  await load()
  const lastPage = Math.max(1, Math.ceil(store.total / pageSize.value))
  if (!loadError.value && page.value > lastPage) {
    page.value = lastPage
    await load()
  }
}

async function onReanalyze(id: string) {
  try {
    await store.reanalyze(id)
    if (fetchedItem.value?.id === id) fetchedItem.value.analysisStatus = 'pending'
    ElMessage.info('已重新排队整理')
  } catch {
    ElMessage.error('重新整理失败，请重试')
  }
}
</script>

<template>
  <div ref="pageEl" class="page notes-page" :aria-busy="store.loading">
    <div class="notes-toolbar">
      <label class="search-inline notes-search">
        <AppIcon name="search" :size="16" />
        <input v-model="q" type="search" enterkeyhint="search" placeholder="搜标题和正文…" aria-label="搜索备忘录"
          @compositionstart="searchingComposing = true"
          @compositionend="searchingComposing = false; scheduleSearch()"
        />
      </label>
      <div class="toolbar-right">
        <span class="tiny muted count tabular">共 {{ store.total }} 条</span>
        <div class="view-switch" role="group" aria-label="展示方式">
          <button
            class="view-btn"
            :class="{ active: view === 'sticky' }"
            :aria-pressed="view === 'sticky'"
            title="便签视图"
            @click="setView('sticky')"
          >
            <AppIcon name="grid" :size="15" />
          </button>
          <button
            class="view-btn"
            :class="{ active: view === 'list' }"
            :aria-pressed="view === 'list'"
            title="列表视图"
            @click="setView('list')"
          >
            <AppIcon name="list" :size="15" />
          </button>
        </div>
      </div>
    </div>

    <div class="kinds" role="group" aria-label="按类型筛选">
      <button
        v-for="k in kinds"
        :key="k.value"
        class="chip"
        :class="{ active: kind === k.value }"
        :aria-pressed="kind === k.value"
        @click="setKind(k.value)"
      >
        {{ k.label }}
      </button>
      <span class="scope-tip tiny muted">文件请到「资料库」查看</span>
    </div>

    <div v-if="loadError" class="load-error" role="alert">
      {{ loadError }} <button class="btn sm" :disabled="store.loading" @click="load">重试</button>
    </div>
    <div v-if="detailLoading" class="detail-loading" role="status">
      正在打开记录… <button class="btn sm" @click="closeDrawer">取消</button>
    </div>
    <div v-if="empty" class="card empty">
      <div class="empty-ico"><AppIcon name="pen" :size="22" /></div>
      <div class="empty-title">{{ q || kind ? '没有匹配的备忘录' : '还没有备忘录' }}</div>
      <div class="empty-hint">
        {{
          q || kind
            ? '换个关键词或类型看看。'
            : '在「记一笔」写下想法、摘录或链接，整理后就会出现在这里。'
        }}
      </div>
      <RouterLink v-if="!q && !kind" to="/capture" class="btn primary">去记一笔</RouterLink>
    </div>

    <div v-else-if="store.loading && !store.list.length" class="sticky-grid">
      <div v-for="n in 6" :key="n" class="card skeleton-card">
        <div class="skeleton" style="width: 40%" />
        <div class="skeleton" style="width: 80%" />
        <div class="skeleton" style="width: 60%" />
      </div>
    </div>

    <div v-else-if="view === 'sticky'" class="sticky-grid">
      <ItemCard
        v-for="item in store.list"
        :key="item.id"
        :item="item"
        :active="item.id === activeId"
        drawer
        view="sticky"
        @open="onOpen"
        @delete="onDelete"
        @reanalyze="onReanalyze"
      />
    </div>

    <div v-else class="card flush note-list">
      <ItemCard
        v-for="item in store.list"
        :key="item.id"
        :item="item"
        :active="item.id === activeId"
        drawer
        view="list"
        @open="onOpen"
        @delete="onDelete"
        @reanalyze="onReanalyze"
      />
    </div>

    <Pager
      v-if="store.total > 0"
      :total="store.total"
      :page="page"
      :page-size="pageSize"
      :page-sizes="[10, 20, 40, 80]"
      unit="条"
      @update:page="onPage"
      @update:page-size="onPageSize"
    />

    <Teleport to="body">
      <Transition name="drawer">
        <div v-if="activeItem" class="note-drawer-mask" @click.self="closeDrawer">
          <aside ref="drawerEl" class="note-drawer" role="dialog" aria-modal="true" aria-label="备忘录详情">
            <header class="note-drawer-head">
              <div class="note-drawer-title">
                <div class="note-drawer-kicker">
                  <span class="drawer-kind" :class="`kind-${activeItem.kind}`">{{ drawerKind }}</span>
                  <span class="drawer-sep">·</span>
                  <time>{{ drawerTime }}</time>
                </div>
                <h2>{{ activeItem.title || activeItem.bodyMd.slice(0, 40) || '（无标题）' }}</h2>
              </div>
              <button ref="closeButton" class="icon-btn sm" aria-label="关闭备忘录详情" @click="closeDrawer">
                <AppIcon name="x" :size="15" />
              </button>
            </header>
            <div class="note-drawer-body">
              <ItemCard
                ref="drawerCard"
                :key="activeItem.id"
                :item="activeItem"
                @saved="onSaved"
                mode="detail"
                @delete="onDelete"
                @reanalyze="onReanalyze"
              />
            </div>
          </aside>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<style scoped>
.notes-page {
  min-width: 0;
}
.notes-toolbar {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 12px;
}
.notes-search {
  flex: 1;
  min-width: 0;
}
.toolbar-right {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}
.count {
  white-space: nowrap;
}
.view-switch {
  display: flex;
  gap: 2px;
  padding: 3px;
  border: 1px solid var(--line);
  border-radius: var(--r);
  background: var(--surface);
}
.view-btn {
  display: grid;
  place-items: center;
  width: 30px;
  height: 28px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
}
.view-btn:hover {
  background: var(--surface-2);
  color: var(--green);
}
.view-btn.active {
  background: var(--green-soft);
  color: var(--green);
}
.kinds {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 18px;
}
.scope-tip {
  margin-left: auto;
  white-space: nowrap;
}
.sticky-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(266px, 1fr));
  gap: 16px;
  align-items: start;
}
.skeleton-card {
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-height: 150px;
}
.empty {
  padding: 52px 20px;
  gap: 4px;
}
.empty .btn {
  margin-top: 12px;
}
.note-list {
  padding: 4px 16px;
}

/* ---------- 笔记详情抽屉 ---------- */
.note-drawer-mask {
  position: fixed;
  inset: 0;
  z-index: 1040;
  display: flex;
  align-items: flex-start;
  justify-content: flex-end;
  padding: 78px 24px 24px;
  background: var(--overlay);
}
.note-drawer {
  display: flex;
  flex-direction: column;
  width: min(480px, calc(100vw - 48px));
  height: auto;
  max-height: calc(100vh - 102px);
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: var(--r-lg);
  background: var(--surface);
  box-shadow: var(--control-shadow);
}
.note-drawer-head {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 18px 20px 15px;
  border-bottom: 1px solid var(--line);
  flex-shrink: 0;
}
.note-drawer-title {
  flex: 1;
  min-width: 0;
}
.note-drawer-kicker {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--muted);
  font-size: 11px;
}
.drawer-kind {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 7px;
  border-radius: 999px;
  background: var(--green-soft);
  color: var(--green);
  font-size: 10.5px;
  font-weight: 650;
  letter-spacing: 0.02em;
}
.drawer-kind.kind-idea {
  background: var(--gold-soft);
  color: var(--gold);
}
.drawer-kind.kind-link {
  background: var(--kind-link-soft);
  color: var(--kind-link);
}
.drawer-kind.kind-todo {
  background: var(--warn-soft);
  color: var(--warn);
}
.drawer-sep {
  opacity: 0.5;
}
.note-drawer-title h2 {
  margin: 7px 0 0;
  font-size: 17px;
  font-weight: 650;
  line-height: 1.45;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  overflow-wrap: anywhere;
}
.note-drawer-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 16px 20px 20px;
  overscroll-behavior: contain;
}
:global([data-theme='dark']) .drawer-kind.kind-link {
  background: var(--kind-link-soft);
}
.drawer-enter-active,
.drawer-leave-active {
  transition: opacity 0.18s ease;
}
.drawer-enter-active .note-drawer,
.drawer-leave-active .note-drawer {
  transition: transform 0.2s ease;
}
.drawer-enter-from,
.drawer-leave-to {
  opacity: 0;
}
.drawer-enter-from .note-drawer,
.drawer-leave-to .note-drawer {
  transform: translateX(28px);
}
@media (max-width: 640px) {
  .note-drawer-mask {
    padding: 0;
  }
  .note-drawer {
    width: 100vw;
    height: 100%;
    max-height: none;
    border: 0;
    border-radius: 0;
  }
  .note-drawer-head {
    padding: 14px 16px 12px;
  }
  .note-drawer-body {
    padding: 14px 16px 20px;
  }
}

@media (max-width: 860px) {
  .notes-toolbar {
    gap: 8px;
  }
  .count {
    display: none;
  }
  .view-btn {
    width: 44px;
    height: 44px;
  }
  .kinds .chip {
    min-height: 40px;
  }
  .scope-tip {
    margin-left: 0;
    width: 100%;
  }
  .sticky-grid {
    grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
    gap: 12px;
  }
  .note-list {
    padding: 4px 10px;
  }
}
@media (max-width: 520px) {
  .sticky-grid {
    grid-template-columns: 1fr;
  }
}
.load-error, .detail-loading { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 12px; margin-bottom: 12px; background: var(--surface-2); border-radius: var(--r); }
.load-error { color: var(--warn); }
.note-drawer-mask { overscroll-behavior: contain; }
.note-drawer-head .icon-btn { flex-shrink: 0; }
.view-btn:focus-visible, .chip:focus-visible { outline: 2px solid var(--green); outline-offset: 2px; }
@media (max-width: 860px) {
  .notes-toolbar { flex-wrap: wrap; }
  .notes-search { min-height: 48px; width: 100%; flex-basis: 100%; }
  .notes-search input { font-size: 16px; min-width: 0; min-height: 44px; }
  .toolbar-right { width: 100%; justify-content: space-between; }
  .count { display: inline; font-size: 12px; }
  .view-btn { width: 44px; height: 38px; min-height: 44px; }
  .kinds { flex-wrap: nowrap; overflow-x: auto; overscroll-behavior-x: contain; padding: 3px 2px 8px; margin-bottom: 10px; }
  .kinds .chip { flex-shrink: 0; min-height: 44px; padding-inline: 14px; }
  .scope-tip { display: none; }
  .note-list { padding-inline: 12px; }
  .note-drawer-mask { padding: 0; height: 100dvh; }
  .note-drawer { width: 100%; height: 100%; max-height: 100%; border: 0; border-radius: 0; }
  .note-drawer-head {
    padding: calc(12px + env(safe-area-inset-top, 0px)) max(16px, env(safe-area-inset-right, 0px)) 12px max(16px, env(safe-area-inset-left, 0px));
  }
  .note-drawer-head .icon-btn { width: 44px; height: 44px; }
  .note-drawer-body {
    padding: 16px max(16px, env(safe-area-inset-right, 0px)) calc(24px + env(safe-area-inset-bottom, 0px)) max(16px, env(safe-area-inset-left, 0px));
  }
}
@media (prefers-reduced-motion: reduce) {
  .drawer-enter-active, .drawer-leave-active, .drawer-enter-active .note-drawer, .drawer-leave-active .note-drawer { transition: none; }
}
</style>
