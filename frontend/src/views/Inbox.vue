<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import { useItemsStore } from '@/stores/items'
import ItemCard from '@/components/ItemCard.vue'
import Pager from '@/components/Pager.vue'

const store = useItemsStore()
const route = useRoute()

const q = ref((route.query.q as string) || '')
const kind = ref('')
const focus = ref<string | null>(null)
const activeId = ref<string | null>(null)
const drawerCard = ref<InstanceType<typeof ItemCard> | null>(null)
const activeItem = computed(() => store.list.find((i) => i.id === activeId.value) || null)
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

const empty = computed(() => !store.loading && store.list.length === 0)

async function load() {
  // 文件归资料库：笔记页永远排除 file，和侧栏徽记的 notesTotal 同一口径
  store.filters = {
    q: q.value || undefined,
    kind: kind.value || undefined,
    excludeKind: 'file',
  }
  await store.fetch(true, pageSize.value, (page.value - 1) * pageSize.value)
  if (focus.value) {
    if (store.list.some((i) => i.id === focus.value)) {
      activeId.value = focus.value
    } else if (!q.value && !kind.value) {
      // 深链指向的记录不在当前列表（已删除或翻页之外）：清空焦点，避免"看起来没反应"
      focus.value = null
    }
  }
}

onMounted(async () => {
  const saved = window.localStorage.getItem(VIEW_KEY)
  if (saved === 'list' || saved === 'sticky') view.value = saved
  focus.value = (route.query.focus as string) || null
  await load()
  // 只轮询还在整理中的记录，避免整页刷新造成闪烁
  timer = window.setInterval(() => store.pollPending(), 3000)
  window.addEventListener('keydown', onDrawerKeydown)
})

let timer: number | undefined
onUnmounted(() => {
  window.clearInterval(timer)
  window.removeEventListener('keydown', onDrawerKeydown)
})
watch(() => route.query.focus, (v) => {
  focus.value = (v as string) || null
  if (focus.value) activeId.value = focus.value
})

function onDrawerKeydown(e: KeyboardEvent): void {
  if (e.key === 'Escape' && activeId.value) {
    e.preventDefault()
    void closeDrawer()
  }
}

function onOpen(id: string): void {
  activeId.value = id
}

async function closeDrawer(): Promise<void> {
  if (drawerCard.value?.isDirty()) {
    try {
      await ElMessageBox.confirm('放弃本次修改？未保存的内容不会保留。', '放弃编辑', {
        confirmButtonText: '放弃修改',
        cancelButtonText: '继续编辑',
      })
    } catch {
      return
    }
  }
  activeId.value = null
  focus.value = null
}

function setView(next: 'sticky' | 'list') {
  view.value = next
  window.localStorage.setItem(VIEW_KEY, next)
}

let debounce: number | undefined
watch(q, () => {
  window.clearTimeout(debounce)
  page.value = 1
  debounce = window.setTimeout(load, 320)
})

function setKind(value: string): void {
  kind.value = value
  page.value = 1
  void load()
}

async function onPage(next: number): Promise<void> {
  page.value = next
  await load()
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

async function onPageSize(size: number): Promise<void> {
  pageSize.value = size
  page.value = 1
  await load()
  window.scrollTo({ top: 0, behavior: 'smooth' })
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
  await store.remove(id)
  if (activeId.value === id) activeId.value = null
  if (!store.list.length && page.value > 1) {
    page.value -= 1
    await load()
  }
  ElMessage.success('已删除')
}

async function onReanalyze(id: string) {
  await store.reanalyze(id)
  ElMessage.info('已重新排队整理')
}
</script>

<template>
  <div class="page notes-page">
    <div class="notes-toolbar">
      <label class="search-inline notes-search">
        <AppIcon name="search" :size="16" />
        <input v-model="q" type="search" placeholder="搜标题和正文…" aria-label="搜索备忘录" />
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
          <aside class="note-drawer" role="dialog" aria-modal="true" aria-label="备忘录详情">
            <header class="note-drawer-head">
              <div class="note-drawer-title">
                <div class="note-drawer-kicker">
                  <span class="drawer-kind" :class="`kind-${activeItem.kind}`">{{ drawerKind }}</span>
                  <span class="drawer-sep">·</span>
                  <time>{{ drawerTime }}</time>
                </div>
                <h2>{{ activeItem.title || activeItem.bodyMd.slice(0, 40) || '（无标题）' }}</h2>
              </div>
              <button class="icon-btn sm" aria-label="关闭备忘录详情" @click="closeDrawer">
                <AppIcon name="x" :size="15" />
              </button>
            </header>
            <div class="note-drawer-body">
              <ItemCard
                ref="drawerCard"
                :item="activeItem"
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
  border-radius: 10px;
  background: var(--surface);
}
.view-btn {
  display: grid;
  place-items: center;
  width: 30px;
  height: 28px;
  border: 0;
  border-radius: 7px;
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
  background: rgba(15, 23, 42, 0.34);
}
.note-drawer {
  display: flex;
  flex-direction: column;
  width: min(480px, calc(100vw - 48px));
  height: auto;
  max-height: calc(100vh - 102px);
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 16px;
  background: var(--surface);
  box-shadow: 0 24px 64px -24px rgba(15, 23, 42, 0.42);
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
  background: #eaf0f7;
  color: #5578a3;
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
  background: #1e2c3a;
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
</style>
