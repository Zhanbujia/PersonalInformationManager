<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import ThemeArtwork from '@/components/ThemeArtwork.vue'
import { useThemeStore } from '@/stores/theme'
import { themeRegistry } from '@/theme'
import { useAuthStore } from '@/stores/auth'
import { useItemsStore } from '@/stores/items'
import { useOverviewStore } from '@/stores/overview'
import { captureTodosSession, isTodosSessionCurrent, useTodosStore } from '@/stores/todos'

const theme = useThemeStore()
const themeName = computed(() => themeRegistry.get(theme.themeId).name)
const auth = useAuthStore()
const overview = useOverviewStore()
const todos = useTodosStore()
const items = useItemsStore()
const router = useRouter()

const draft = ref('')
const saving = ref(false)
const composing = ref(false)
const busyTodos = ref(new Set<string>())
const todoError = ref('')

function onCaptureKeydown(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.isComposing || composing.value || event.keyCode === 229) return
  event.preventDefault()
  void quickCapture()
}

async function loadTodos() {
  todoError.value = ''
  await todos.fetchToday()
  if (todos.todayError) todoError.value = todos.todayError
}

const now = new Date()
const dateLine = `${now.getMonth() + 1} 月 ${now.getDate()} 日 · ${['周日', '周一', '周二', '周三', '周四', '周五', '周六'][now.getDay()]}`

const greeting = computed(() => {
  const h = new Date().getHours()
  if (h < 6) return '夜深了'
  if (h < 11) return '上午好'
  if (h < 14) return '中午好'
  if (h < 18) return '下午好'
  return '晚上好'
})

const who = computed(() => auth.user?.displayName || auth.user?.email?.split('@')[0] || '')
const stats = computed(() => overview.data)
/** 首页只显示今天到期与已逾期，不再拿全部未完成项的前五条充数。 */
const todayTodos = computed(() => todos.today.slice(0, 8))
const overdueCount = computed(() => {
  const today = new Date()
  const key = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`
  return todos.today.filter((t) => t.dueDate && t.dueDate < key).length
})

const KIND_META: Record<string, { label: string; icon: string }> = {
  note: { label: '备忘录', icon: 'pen' },
  idea: { label: '想法', icon: 'spark' },
  link: { label: '链接', icon: 'link' },
  file: { label: '文件', icon: 'file' },
  todo: { label: '待办', icon: 'todo' },
}

function kindMeta(kind: string) {
  return KIND_META[kind] ?? { label: kind, icon: 'dot' }
}

function relTime(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime()
  const min = Math.floor(diff / 60000)
  if (min < 1) return '刚刚'
  if (min < 60) return `${min} 分钟前`
  const h = Math.floor(min / 60)
  if (h < 24) return `${h} 小时前`
  const d = Math.floor(h / 24)
  if (d < 30) return `${d} 天前`
  return new Date(iso).toLocaleDateString('zh-CN')
}

async function quickCapture() {
  const text = draft.value.trim()
  if (!text || saving.value) return
  saving.value = true
  try {
    const created = await items.create(text, 'note')
    draft.value = ''
    if (created) {
      ElMessage.success('已收下，正在后台整理')
    } else {
      ElMessage.warning('这条之前记过了')
    }
    await overview.fetch()
  } catch (err) {
    ElMessage.error((err as Error).message)
  } finally {
    saving.value = false
  }
}

async function toggleTodo(id: string) {
  const todo = todos.today.find((t) => t.id === id) ?? todos.open.find((t) => t.id === id)
  if (!todo || busyTodos.value.has(id) || todos.busy[id]) return
  busyTodos.value.add(id)
  const session = captureTodosSession()
  try {
    await todos.toggle(todo)
    if (!isTodosSessionCurrent(session)) return
    ElMessage.success('已完成')
    todoError.value = todos.refreshError
    try {
      await overview.fetch()
    } catch {
      if (isTodosSessionCurrent(session)) todoError.value = '待办已完成，但今日统计刷新失败，请重新加载'
    }
  } catch {
    if (isTodosSessionCurrent(session)) {
      ElMessage.error('待办更新失败，请重试')
      todoError.value = '待办更新失败，请重试'
    }
  } finally {
    busyTodos.value.delete(id)
  }
}

onMounted(() => {
  void overview.fetch().catch(() => ElMessage.error('最近记录加载失败，请稍后刷新'))
  void loadTodos()
})
</script>

<template>
  <div class="page today">
    <!-- Hero -->
    <section class="card card-pad hero workspace-hero">
      <div class="hero-illustration" aria-hidden="true"><ThemeArtwork /></div>
      <div class="hero-top">
        <div>
          <div class="tiny muted">{{ dateLine }}</div>
          <h2 class="hero-title"><span>{{ greeting }}</span><template v-if="who">，{{ who }}</template></h2>
          <span class="hero-stamp" aria-hidden="true">{{ themeName }}</span>
          <p>把今天想到的、看到的先收进来，整理是后台的事。</p>
        </div>
        <button class="btn primary" @click="router.push({ name: 'capture' })">
          <AppIcon name="plus" :size="16" /> 记一笔
        </button>
      </div>

      <div class="quick journal-slot">
        <span class="journal-tape" aria-hidden="true"></span>
        <input
          v-model="draft"
          class="input"
          type="text"
          placeholder="一句话、一个链接、一段摘录…"
          aria-label="快速记录"
          :disabled="saving"
          enterkeyhint="send"
          @compositionstart="composing = true"
          @compositionend="composing = false"
          @keydown="onCaptureKeydown"
        />
        <button class="btn" :disabled="!draft.trim() || saving" @click="quickCapture">
          {{ saving ? '收下中…' : '收下' }}
        </button>
      </div>
      <div class="quick-hint">
        <AppIcon name="clip" :size="13" />
        也可以到「记一笔」上传文档，或直接拖文件到资料库
      </div>
    </section>

    <!-- 统计 -->
    <section class="stats">
      <div class="card stat">
        <div class="lbl">本周备忘录</div>
        <div class="num tabular">{{ stats?.notesWeek ?? '—' }}</div>
        <div class="delta muted">共 {{ stats?.notesTotal ?? 0 }} 条</div>
      </div>
      <div class="card stat">
        <div class="lbl">资料库文件</div>
        <div class="num tabular">{{ stats?.filesTotal ?? '—' }}</div>
        <div class="delta" :class="{ warn: (stats?.filesPending ?? 0) > 0 }">
          {{ stats?.filesPending ? `${stats.filesPending} 个待解析` : '全部解析完成' }}
        </div>
      </div>
      <div class="card stat">
        <div class="lbl">未完成待办</div>
        <div class="num tabular">{{ stats?.todosOpen ?? '—' }}</div>
        <div class="delta" :class="{ warn: (stats?.todosDue ?? 0) > 0 }">
          {{ stats?.todosDue ? `${stats.todosDue} 项已到期` : '暂无到期项' }}
        </div>
      </div>
    </section>

    <!-- 两栏 -->
    <div class="dash-grid">
      <section class="card card-pad">
        <div class="section-head">
          <h2>今日与逾期</h2>
          <button class="more" @click="router.push({ name: 'todos' })">全部待办 →</button>
        </div>

        <div v-if="overdueCount" class="todo-overdue-note" role="status">
          有 {{ overdueCount }} 项已逾期，优先处理。
        </div>

        <div v-if="todoError" class="todo-error" role="alert">
          <span>{{ todoError }}</span>
          <button class="btn sm" :disabled="todos.todayLoading" @click="loadTodos">重新加载</button>
        </div>
        <div v-if="todos.todayLoading && !todayTodos.length" class="mini-skeleton">
          <div class="skeleton" style="width: 70%" />
          <div class="skeleton" style="width: 55%" />
        </div>

        <div v-else-if="!todayTodos.length && !todoError" class="empty small">
          <AppIcon name="check" :size="22" />
          <span>今天没有到期待办。新建一条带截止日期的待办，或处理「以后」里的事项。</span>
        </div>

        <ul v-else class="todo-list">
          <li v-for="t in todayTodos" :key="t.id" class="todo">
            <button class="check" :disabled="busyTodos.has(t.id)" :aria-busy="busyTodos.has(t.id)" :aria-label="busyTodos.has(t.id) ? '正在完成' : `标记完成：${t.text}`" @click="toggleTodo(t.id)">
              <span v-if="busyTodos.has(t.id)">…</span>
              <AppIcon v-else name="check" :size="12" :stroke="2.2" />
            </button>
            <div class="todo-main">
              <div class="t-title">{{ t.text }}</div>
              <div class="t-meta">
                <span class="pri" :class="{ low: t.priority > 1 }" />
                <span :class="{ late: t.dueDate && t.dueDate < new Date().toISOString().slice(0, 10) }">
                  {{ t.dueDate ? `截止 ${t.dueDate}` : '今天' }}
                </span>
              </div>
            </div>
          </li>
        </ul>
      </section>

      <section class="card card-pad">
        <div class="section-head">
          <h2>最近记录</h2>
          <button class="more" @click="router.push({ name: 'inbox' })">备忘录 →</button>
        </div>

        <div v-if="overview.loading && !stats?.recent?.length" class="mini-skeleton">
          <div class="skeleton" style="width: 80%" />
          <div class="skeleton" style="width: 60%" />
        </div>

        <div v-else-if="!stats?.recent?.length" class="empty small">
          <AppIcon name="inbox" :size="22" />
          <span>还没有记录。上面输入一句话试试。</span>
        </div>

        <ul v-else class="rec-list">
          <li v-for="r in stats.recent" :key="r.id">
            <RouterLink class="rec" :to="{ name: r.kind === 'file' ? 'library' : 'inbox', query: r.kind === 'file' ? { open: r.id } : { focus: r.id } }">
            <span class="rec-ico"><AppIcon :name="kindMeta(r.kind).icon" :size="15" /></span>
            <div class="rec-main">
              <div class="rec-title">{{ r.title || kindMeta(r.kind).label + '（待整理）' }}</div>
              <div class="rec-meta">
                <span>{{ kindMeta(r.kind).label }}</span>
                <span>·</span>
                <span>{{ relTime(r.capturedAt) }}</span>
                <span v-if="r.analysisStatus === 'pending' || r.analysisStatus === 'running'" class="dot warn" />
                <span v-else-if="r.analysisStatus === 'failed'" class="dot bad" />
              </div>
            </div>
            </RouterLink>
          </li>
        </ul>
      </section>
    </div>

    <!-- 回顾摘要 -->
    <section class="card card-pad review-teaser">
      <div class="section-head">
        <h2>本周回顾</h2>
        <button class="more" @click="router.push({ name: 'digest' })">查看完整回顾 →</button>
      </div>
      <template v-if="stats?.latestDigest">
        <p class="clamp-2">{{ stats.latestDigest.excerpt.replace(/[#*`>]/g, '') }}</p>
        <div class="tiny muted">
          {{ stats.latestDigest.periodStart }} 至 {{ stats.latestDigest.periodEnd }} · {{ relTime(stats.latestDigest.createdAt) }}
        </div>
      </template>
      <template v-else>
        <p class="muted small">还没有生成过阶段总结。积累一些记录后，去「回顾」点一次生成。</p>
        <button class="btn sm" @click="router.push({ name: 'digest' })">去生成</button>
      </template>
    </section>
  </div>
</template>

<style scoped>
.today {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

/* hero */
.hero {
  position: relative;
  overflow: hidden;
  background: linear-gradient(135deg, var(--surface), var(--surface-2));
}
.hero::after {
  content: '';
  position: absolute;
  right: -50px;
  top: -70px;
  width: 240px;
  height: 240px;
  border-radius: 50%;
  background: radial-gradient(circle, var(--green-soft), transparent 70%);
}
.hero-top {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}
.hero-title {
  margin: 3px 0 4px;
  font-size: 22px;
  letter-spacing: -0.2px;
}
.hero p {
  margin: 0;
  font-size: 12.5px;
  color: var(--muted);
}
.quick {
  position: relative;
  z-index: 1;
  display: flex;
  gap: 10px;
  align-items: center;
  margin-top: 18px;
}
.quick .input {
  flex: 1;
}
.quick-hint {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: 5px;
  margin-top: 9px;
  font-size: 11.5px;
  color: var(--muted);
}

/* stats */
.stats {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
}
.stat {
  padding: 15px 18px;
}
.stat .lbl {
  font-size: 12px;
  color: var(--muted);
}
.stat .num {
  font-size: 26px;
  font-weight: 600;
  letter-spacing: -0.6px;
  margin-top: 2px;
}
.stat .delta {
  font-size: 11.5px;
  color: var(--green);
  margin-top: 2px;
}
.stat .delta.warn {
  color: var(--warn);
}

/* 两栏 */
.dash-grid {
  display: grid;
  grid-template-columns: 1.3fr 1fr;
  gap: 14px;
  /* grid item 默认 min-width:auto，长标题会把列撑破到超出屏幕 */
  min-width: 0;
}
.dash-grid > * {
  min-width: 0;
}
.todo-list,
.rec-list {
  min-width: 0;
}
.todo-list,
.rec-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.todo {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 9px 0;
  border-bottom: 1px solid var(--line);
}
.todo:last-child,
.rec-list > li:last-child .rec {
  border-bottom: none;
}
.check {
  width: 18px;
  height: 18px;
  border-radius: var(--r-sm);
  border: 1.5px solid var(--line-2);
  margin-top: 3px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  color: transparent;
  background: transparent;
  transition: all 0.12s;
}
.check:hover {
  border-color: var(--green);
  color: var(--green);
  background: var(--green-soft);
}
.t-title {
  font-size: 13px;
  line-height: 1.55;
}
.t-meta {
  font-size: 11.5px;
  color: var(--muted);
  margin-top: 2px;
  display: flex;
  align-items: center;
  gap: 6px;
}
.pri {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--warn);
  display: inline-block;
}
.pri.low {
  background: var(--line-2);
}

.rec {
  display: flex;
  gap: 11px;
  padding: 9px 0;
  border-bottom: 1px solid var(--line);
  cursor: pointer;
  border-radius: var(--r-sm);
}
.rec:hover .rec-title {
  color: var(--green);
}
.rec-ico {
  width: 30px;
  height: 30px;
  border-radius: var(--r-sm);
  flex-shrink: 0;
  background: var(--green-soft);
  color: var(--green);
  display: grid;
  place-items: center;
}
.rec-main {
  min-width: 0;
}
.rec-title {
  font-size: 12.5px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  transition: color 0.12s;
}
.rec-meta {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 11.5px;
  color: var(--muted);
  margin-top: 1px;
}

/* 回顾 */
.review-teaser p {
  margin: 0 0 10px;
  font-size: 13px;
  line-height: 1.85;
  color: var(--ink-2);
}

.mini-skeleton {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 8px 0;
}

@media (max-width: 1020px) {
  .dash-grid {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 860px) {
  /* 三个数字卡在手机上竖排会把首屏占满，改成一行三个紧凑格 */
  .stats {
    grid-template-columns: repeat(3, 1fr);
    gap: 8px;
  }
  .stat {
    padding: 11px 12px;
  }
  .stat .lbl {
    font-size: 11px;
  }
  .stat .num {
    font-size: 21px;
    letter-spacing: -0.3px;
  }
  .stat .delta {
    font-size: 10.5px;
  }
  .today {
    gap: 12px;
  }
  .hero {
    background: var(--surface);
  }
  .hero::after,
  .hero-top > .btn,
  .hero p,
  .quick-hint {
    display: none;
  }
  .hero-top {
    gap: 0;
  }
  .hero-top > div {
    min-width: 0;
  }
  .hero-title {
    font-size: 19px;
    overflow-wrap: anywhere;
  }
  .quick {
    margin-top: 12px;
    gap: 8px;
  }
  .quick .input {
    min-width: 0;
    font-size: 16px;
  }
  .quick .btn {
    flex-shrink: 0;
  }
  .stats {
    gap: 0;
    border-block: 1px solid var(--line);
  }
  .stat {
    min-width: 0;
    padding: 10px 8px;
    border: 0;
    border-radius: 0;
    background: transparent;
    box-shadow: none;
  }
  .stat + .stat {
    border-left: 1px solid var(--line);
  }
  .stat .delta {
    overflow-wrap: anywhere;
  }
  .dash-grid {
    gap: 12px;
  }
  .todo {
    gap: 8px;
    padding: 6px 0;
  }
  .check {
    width: 44px;
    height: 44px;
    margin-top: 0;
    border-radius: var(--r-sm);
  }
  .todo-main {
    min-width: 0;
    padding-top: 3px;
    overflow-wrap: anywhere;
  }
  .t-meta,
  .rec-meta {
    flex-wrap: wrap;
  }
  .rec {
    min-height: 52px;
  }
}

.rec { color: inherit; text-decoration: none; }
.todo-error { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; color: var(--warn); }
.todo-overdue-note {
  margin: 0 16px 10px;
  padding: 7px 10px;
  border-radius: var(--r-sm);
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 12px;
}
.t-meta .late { color: var(--danger); font-weight: 500; }
.check:disabled { color: var(--muted); cursor: wait; }
.rec:focus-visible, .check:focus-visible, .more:focus-visible { outline: 2px solid var(--green); outline-offset: 3px; }
@media (max-width: 860px) {
  .hero { order: 0; }
  .dash-grid { order: 1; }
  .stats { order: 2; }
  .review-teaser { order: 3; }
  .stat .num { font-size: 18px; }
  .quick .input, .quick .btn, .more, .todo-error .btn { min-height: 44px; }
  .hero-top > .btn { display: inline-flex; min-height: 44px; white-space: nowrap; }
  .hero-top { gap: 10px; }
  .t-title, .rec-title { font-size: 15px; }
  .rec-title { white-space: normal; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
  .rec { align-items: center; padding-block: 12px; }
}
</style>
