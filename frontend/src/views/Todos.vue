<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import { useItemsStore } from '@/stores/items'
import { captureTodosSession, isTodosSessionCurrent, useTodosStore } from '@/stores/todos'
import type { Todo } from '@/types'

const store = useTodosStore()
const items = useItemsStore()
const router = useRouter()
const text = ref('')
const due = ref('')

const composing = ref(false)
const draftVersion = ref(0)
const view = ref<'open' | 'done'>('open')
const menuId = ref<string | null>(null)
const editingId = ref<string | null>(null)
const editText = ref('')
const editDue = ref('')
const editPriority = ref(2)
const editComposing = ref(false)
const sourceBusy = ref('')

const visibleGroups = computed(() => store.groups.filter((group) => group.todos.length > 0))
const showOpenPager = computed(() => store.offset > 0 || store.total > store.pageSize || store.hasMore)
const showCompletedPager = computed(() => store.completedOffset > 0 || store.completedTotal > store.completedPageSize)
const pageNo = computed(() => Math.floor(store.offset / store.pageSize) + 1)
const pageCount = computed(() => Math.max(1, Math.ceil(store.total / store.pageSize)))
const completedPageNo = computed(() =>
  Math.floor(store.completedOffset / store.completedPageSize) + 1,
)
const completedPageCount = computed(() =>
  Math.max(1, Math.ceil(store.completedTotal / store.completedPageSize)),
)
// 列表缩短后，上一页直接回到有效页；不额外触发自动请求。
const previousOpenOffset = computed(() =>
  Math.max(0, Math.min(store.offset - store.pageSize, (pageCount.value - 1) * store.pageSize)),
)
const previousCompletedOffset = computed(() =>
  Math.max(0, Math.min(store.completedOffset - store.completedPageSize, (completedPageCount.value - 1) * store.completedPageSize)),
)

function load(offset = store.offset) {
  void store.fetch(offset).catch(() => void 0)
}
function loadCompleted(offset = 0) {
  void store.fetchCompleted(offset)
}
onMounted(() => {
  load(0)
  // 让「已完成」页签一开始就有真实数量，而不是等切换后才加载
  loadCompleted(0)
})

function switchView(next: 'open' | 'done') {
  if (view.value === next) return
  view.value = next
  menuId.value = null
  editingId.value = null
  if (next === 'done' && !store.completed.length) loadCompleted(0)
}

function onKeydown(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.isComposing || composing.value || event.keyCode === 229) return
  event.preventDefault()
  void add()
}

async function add() {
  const t = text.value.trim()
  if (!t || store.saving || composing.value) return
  const snapshot = { text: text.value, due: due.value, version: draftVersion.value }
  const session = captureTodosSession()
  try {
    await store.create(t, snapshot.due || null)
    if (!isTodosSessionCurrent(session)) return
    if (draftVersion.value === snapshot.version && text.value === snapshot.text && due.value === snapshot.due) {
      text.value = ''
      due.value = ''
    }
  } catch (err) {
    if (isTodosSessionCurrent(session)) ElMessage.error((err as Error).message)
  }
}

function findTodo(id: string): Todo | undefined {
  return (
    store.groups.flatMap((g) => g.todos).find((t) => t.id === id) ??
    store.open.find((t) => t.id === id) ??
    store.today.find((t) => t.id === id) ??
    store.completed.find((t) => t.id === id)
  )
}

async function toggle(todo: Todo) {
  if (store.busy[todo.id]) return
  const session = captureTodosSession()
  try {
    await store.toggle(todo)
    if (isTodosSessionCurrent(session) && todo.status === 'open') ElMessage.success('已完成')
  } catch (err) {
    if (isTodosSessionCurrent(session)) ElMessage.error((err as Error).message)
  }
}

function openMenu(todo: Todo) {
  menuId.value = menuId.value === todo.id ? null : todo.id
  editingId.value = null
}

function beginEdit(todo: Todo) {
  menuId.value = null
  editingId.value = todo.id
  editText.value = todo.text
  editDue.value = todo.dueDate || ''
  editPriority.value = todo.priority
}

function cancelEdit() {
  editingId.value = null
}

async function saveEdit(todo: Todo) {
  const value = editText.value.trim()
  if (!value) return ElMessage.warning('内容不能为空')
  const session = captureTodosSession()
  try {
    await store.update(todo, {
      text: value,
      dueDate: editDue.value || null,
      priority: editPriority.value,
    })
    if (!isTodosSessionCurrent(session)) return
    editingId.value = null
    ElMessage.success('已保存')
  } catch (err) {
    if (isTodosSessionCurrent(session)) ElMessage.error((err as Error).message)
  }
}

function dayOffset(days: number): string {
  const d = new Date()
  d.setDate(d.getDate() + days)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

async function defer(todo: Todo, days: number) {
  menuId.value = null
  const session = captureTodosSession()
  try {
    await store.update(todo, { dueDate: dayOffset(days) })
    if (!isTodosSessionCurrent(session)) return
    ElMessage.success(days === 1 ? '已顺延到明天' : '已顺延一周')
  } catch (err) {
    if (isTodosSessionCurrent(session)) ElMessage.error((err as Error).message)
  }
}

async function clearDue(todo: Todo) {
  menuId.value = null
  const session = captureTodosSession()
  try {
    await store.update(todo, { dueDate: null })
    if (isTodosSessionCurrent(session)) ElMessage.success('已清除截止日期')
  } catch (err) {
    if (isTodosSessionCurrent(session)) ElMessage.error((err as Error).message)
  }
}

/** 待办只存来源 id，类型要回查记录：文件进资料库，文字进备忘录。 */
async function openSource(todo: Todo) {
  const id = todo.sourceItemId
  if (!id) return
  menuId.value = null
  sourceBusy.value = todo.id
  try {
    const item = await items.get(id)
    await router.push(
      item.kind === 'file'
        ? { name: 'library', query: { open: id } }
        : { name: 'inbox', query: { focus: id } },
    )
  } catch (err) {
    ElMessage.error(`来源记录打不开：${(err as Error).message}`)
  } finally {
    sourceBusy.value = ''
  }
}

function overdue(d?: string | null) {
  if (!d) return false
  return d < dayOffset(0)
}
</script>

<template>
  <div class="page todos">
    <div class="card add">
      <label for="todo-text" class="add-label">添加待办</label>
      <input id="todo-text" v-model="text" type="text" aria-label="要做的事" placeholder="接下来要做什么？（回车添加）" @input="draftVersion++" @compositionstart="composing = true" @compositionend="composing = false" @keydown="onKeydown" />
      <div class="add-tools">
      <label for="todo-due" class="due-label">截止日期 <span class="muted">（可选）</span></label>
      <div class="due-field">
        <input
          id="todo-due"
          v-model="due"
          type="date"
          class="due"
          :class="{ 'is-empty': !due }"
          lang="zh-CN"
          aria-label="截止日期"
          @input="draftVersion++"
        />
        <span v-if="!due" class="due-ph" aria-hidden="true">截止日期</span>
      </div>
      <button class="btn primary" :disabled="!text.trim() || store.saving || composing" :aria-busy="store.saving" @click="add">{{ store.saving ? '添加中…' : '添加' }}</button>
      </div>
    </div>

    <div class="tabs" role="group" aria-label="待办视图">
      <button class="tab" :class="{ on: view === 'open' }" role="tab" :aria-selected="view === 'open'" @click="switchView('open')">
        进行中 <span class="count tabular">{{ store.total }}</span>
      </button>
      <button class="tab" :class="{ on: view === 'done' }" role="tab" :aria-selected="view === 'done'" @click="switchView('done')">
        已完成 <span class="count tabular">{{ store.completedTotal }}</span>
      </button>
    </div>

    <div v-if="view === 'open' && (store.refreshError || store.error)" class="card card-pad" role="alert">
      {{ store.refreshError || store.error }}
      <button class="btn sm" :disabled="store.loading" @click="load()">重新加载</button>
    </div>

    <template v-if="view === 'open'">
      <div v-if="store.loading" class="card card-pad" role="status" aria-label="正在加载待办">
        <div class="skeleton" style="width: 40%; margin-bottom: 12px" />
        <div class="skeleton" style="width: 70%" />
      </div>

      <div v-if="!store.loading && !store.error && !store.refreshError && !visibleGroups.length" class="card card-pad empty small" role="status">
        <AppIcon name="check" :size="22" />
        <span>{{ store.offset > 0 || store.total > 0 ? '本页暂无待办，请使用分页查看其他页。' : '暂时没有待办，添加一件接下来要做的事吧。' }}</span>
      </div>

      <div v-for="g in visibleGroups" :key="g.bucket" class="group card">
        <div class="group-head">
          <h2>{{ g.label }}</h2>
          <span class="count tabular">{{ g.todos.length }}</span>
        </div>

        <ul class="list">
          <li v-for="t in g.todos" :key="t.id" class="row" :class="{ expanded: menuId === t.id || editingId === t.id }">
            <button class="check" :disabled="store.busy[t.id]" :aria-busy="!!store.busy[t.id]" :aria-label="store.busy[t.id] ? '正在完成' : `标记完成：${t.text}`" @click="toggle(t)">
              <span v-if="store.busy[t.id]">…</span>
              <AppIcon v-else name="check" :size="11" :stroke="2.2" />
            </button>

            <div class="body">
              <template v-if="editingId === t.id">
                <input
                  v-model="editText"
                  class="edit-text"
                  aria-label="编辑待办内容"
                  @compositionstart="editComposing = true"
                  @compositionend="editComposing = false"
                  @keydown.enter.exact.prevent="!editComposing && saveEdit(t)"
                  @keydown.esc.prevent="cancelEdit"
                />
                <div class="edit-row">
                  <input v-model="editDue" type="date" class="edit-due" aria-label="截止日期" />
                  <select v-model.number="editPriority" class="edit-pri" aria-label="优先级">
                    <option :value="1">重要</option>
                    <option :value="2">一般</option>
                    <option :value="3">稍后</option>
                  </select>
                </div>
                <div class="edit-actions">
                  <button class="btn sm primary" :disabled="store.busy[t.id]" @click="saveEdit(t)">保存</button>
                  <button class="btn sm" @click="cancelEdit">取消</button>
                </div>
              </template>

              <template v-else>
                <span class="text">{{ t.text }}<span v-if="store.errors[t.id]" class="row-error" role="alert"> · {{ store.errors[t.id] }}</span></span>
                <span class="meta">
                  <span v-if="t.dueDate" class="due-chip" :class="{ late: overdue(t.dueDate) }">{{ t.dueDate }}</span>
                  <span v-if="t.sourceItemId" class="source-chip"><AppIcon name="link" :size="11" /> 有来源</span>
                  <span class="pri tiny muted tabular">P{{ t.priority }}</span>
                </span>
              </template>
            </div>

            <button class="row-menu" :aria-expanded="menuId === t.id" :aria-label="`更多操作：${t.text}`" @click="openMenu(t)">⋯</button>

            <div v-if="menuId === t.id" class="row-actions">
              <button @click="beginEdit(t)">编辑</button>
              <button @click="defer(t, 1)">明天</button>
              <button @click="defer(t, 7)">下周</button>
              <button v-if="t.dueDate" @click="clearDue(t)">清除日期</button>
              <button v-if="t.sourceItemId" :disabled="sourceBusy === t.id" @click="openSource(t)">
                {{ sourceBusy === t.id ? '打开中…' : '查看来源' }}
              </button>
            </div>
          </li>
        </ul>
      </div>

      <div v-if="showOpenPager" class="card pager-bar">
        <span class="tiny muted tabular">共 {{ store.total }} 条 · 第 {{ pageNo }} / {{ pageCount }} 页</span>
        <div class="pager-actions">
          <button class="btn sm" :disabled="store.loading || store.offset === 0" @click="load(previousOpenOffset)">上一页</button>
          <button class="btn sm" :disabled="store.loading || !store.hasMore" @click="load(store.offset + store.pageSize)">下一页</button>
        </div>
      </div>
    </template>

    <template v-else>
      <div v-if="store.completedError" class="card card-pad" role="alert">
        {{ store.completedError }}
        <button class="btn sm" :disabled="store.completedLoading" @click="loadCompleted(store.completedOffset)">重新加载</button>
      </div>

      <div v-if="store.completedLoading" class="card card-pad" role="status" aria-label="正在加载已完成待办">
        <div class="skeleton" style="width: 55%" />
      </div>

      <div v-if="!store.completedLoading && !store.completedError && !store.completed.length" class="card card-pad empty small" role="status">
        <AppIcon name="check" :size="22" />
        <span>{{ store.completedOffset > 0 || store.completedTotal > 0 ? '本页暂无已完成待办，请使用分页查看其他页。' : '还没有已完成的待办。完成后可以在这里撤销或回看。' }}</span>
      </div>

      <div v-if="store.completed.length" class="group card">
        <ul class="list">
          <li v-for="t in store.completed" :key="t.id" class="row done-row">
            <button class="check checked" :disabled="store.busy[t.id]" :aria-label="`撤销完成：${t.text}`" @click="toggle(t)">
              <AppIcon name="check" :size="13" :stroke="2.4" />
            </button>
            <div class="body">
              <span class="text done-text">{{ t.text }}</span>
              <span class="meta">
                <span class="tiny muted">{{ t.doneAt ? new Date(t.doneAt).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '已完成' }}</span>
                <span v-if="t.sourceItemId" class="source-chip"><AppIcon name="link" :size="11" /> 有来源</span>
              </span>
            </div>
            <button class="btn sm undo" :disabled="store.busy[t.id]" @click="toggle(t)">撤销</button>
          </li>
        </ul>
      </div>

      <div v-if="showCompletedPager" class="card pager-bar">
        <span class="tiny muted tabular">已完成 {{ store.completedTotal }} 条 · 第 {{ completedPageNo }} / {{ completedPageCount }} 页</span>
        <div class="pager-actions">
          <button class="btn sm" :disabled="store.completedLoading || store.completedOffset === 0" @click="loadCompleted(previousCompletedOffset)">上一页</button>
          <button class="btn sm" :disabled="store.completedLoading || store.completedOffset + store.completedPageSize >= store.completedTotal" @click="loadCompleted(store.completedOffset + store.completedPageSize)">下一页</button>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.todos {
  max-width: 820px;
}
.todos .card {
  box-shadow: none;
}
.tabs {
  display: flex;
  gap: 4px;
  padding: 4px;
  margin-bottom: 12px;
}
.tab {
  flex: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 40px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.tab.on {
  background: var(--surface);
  color: var(--ink);
  font-weight: 600;
  box-shadow: 0 1px 2px rgb(0 0 0 / 4%);
}
.tab .count {
  background: var(--surface-2);
  color: var(--muted);
  border-radius: var(--r-lg);
  padding: 0 7px;
  font-size: 11px;
}
.pager-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
  padding: 8px 12px;
}
.pager-actions {
  display: flex;
  gap: 8px;
}
.add {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 8px;
  margin-bottom: 12px;
  padding: 14px 16px;
}
.add-label {
  font-size: 13px;
  font-weight: 600;
}
.add-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 10px;
  border-top: 1px solid var(--line);
}
.due-label {
  font-size: 12.5px;
}
.add-tools .btn {
  margin-left: auto;
}
.add input[type='text'] {
  width: 100%;
  min-width: 0;
  min-height: 44px;
  font-size: 15px;
  border: none;
  background: transparent;
  padding: 6px 0;
  box-shadow: none;
}
.add input[type='text']:focus {
  border: none;
  box-shadow: none;
}
.due {
  width: 148px;
  font-size: 12.5px;
  padding: 7px 10px;
}
.group {
  margin-bottom: 14px;
  overflow: hidden;
}
.group-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 13px 16px 8px;
}
.group-head h2 {
  font-size: 13.5px;
}
.count {
  background: var(--surface-2);
  color: var(--muted);
  border-radius: var(--r-lg);
  padding: 0 7px;
  font-size: 11px;
}
.list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  border-top: 1px solid var(--line);
  flex-wrap: wrap;
  transition: background 0.12s;
}
.row:hover {
  background: var(--surface-2);
}
.row.expanded {
  background: var(--surface-2);
}
.check {
  width: 22px;
  height: 22px;
  border-radius: var(--r-sm);
  border: 1.5px solid var(--line-2);
  background: transparent;
  color: transparent;
  display: grid;
  place-items: center;
  flex-shrink: 0;
  transition: all 0.12s;
}
.check.checked {
  border-color: var(--green);
  background: var(--green);
  color: var(--on-primary);
}
.check:disabled {
  color: var(--muted);
  cursor: wait;
}
.check:hover:not(.checked) {
  border-color: var(--green);
  color: var(--green);
  background: var(--green-soft);
}
.body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.text {
  font-size: 13.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}
.done-text {
  color: var(--muted);
  text-decoration: line-through;
}
.meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.due-chip {
  font-size: 11px;
  color: var(--muted);
  background: var(--surface-2);
  border-radius: var(--r-sm);
  padding: 1px 7px;
  font-variant-numeric: tabular-nums;
}
.due-chip.late {
  color: var(--danger);
  background: var(--danger-soft);
}
.source-chip {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 11px;
  color: var(--muted);
}
.pri {
  width: 22px;
  text-align: right;
}
.row-error {
  color: var(--danger);
}
.row-menu {
  flex-shrink: 0;
  width: 36px;
  height: 36px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
}
.row-menu:hover {
  background: var(--surface);
  color: var(--ink);
}
.row-actions {
  flex-basis: 100%;
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  padding: 8px 0 2px 0;
}
.row-actions button {
  min-height: 36px;
  padding: 6px 12px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--ink-2);
  font: inherit;
  font-size: 12.5px;
  cursor: pointer;
}
.row-actions button:hover:not(:disabled) {
  border-color: var(--green);
  color: var(--green);
}
.edit-text {
  width: 100%;
  font-size: 13.5px;
  padding: 7px 9px;
}
.edit-row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.edit-due,
.edit-pri {
  min-height: 36px;
  padding: 4px 8px;
  font-size: 13px;
}
.edit-actions {
  display: flex;
  gap: 8px;
}
.undo {
  flex-shrink: 0;
}
.done-row {
  align-items: flex-start;
}
.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  text-align: center;
}

/* 日期控件原生占位是 dd/mm/yyyy，空值时用中文提示盖住，选中后恢复正常显示 */
.due-field {
  position: relative;
  display: flex;
  min-width: 0;
}
.due-field .due {
  flex: 1;
  min-width: 0;
}
.due-field .due.is-empty::-webkit-datetime-edit {
  color: transparent;
}
.due-ph {
  position: absolute;
  left: 12px;
  top: 50%;
  transform: translateY(-50%);
  font-size: 13px;
  color: var(--muted);
  pointer-events: none;
}

@media (max-width: 860px) {
  .add {
    padding: 12px;
  }
  .add-tools {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
  }
  .due-label {
    grid-column: 1 / -1;
  }
  .add-tools .btn {
    min-height: 44px;
  }
  .add input[type='text'] {
    padding: 8px 0;
    font-size: 15px;
  }
  .add .due {
    width: 100%;
    min-width: 0;
    min-height: 44px;
    font-size: 15px;
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--ink);
  }
  .tab {
    min-height: 44px;
    font-size: 14px;
  }
  .group {
    margin-bottom: 12px;
  }
  .row {
    display: grid;
    grid-template-columns: 44px minmax(0, 1fr) 44px;
    gap: 2px 8px;
    padding: 8px 10px;
  }
  /* 44px 热区里画 24px 视觉勾选框，避免大空框压住列表 */
  .check {
    grid-column: 1;
    grid-row: 1;
    position: relative;
    width: 44px;
    height: 44px;
    border: 0;
    border-radius: var(--r);
    background: transparent;
  }
  .check::before {
    content: '';
    position: absolute;
    left: 50%;
    top: 50%;
    width: 24px;
    height: 24px;
    transform: translate(-50%, -50%);
    border: 1.5px solid var(--line-2);
    border-radius: var(--r-sm);
    background: transparent;
  }
  .check.checked::before {
    background: var(--green);
    border-color: var(--green);
  }
  .check.checked {
    width: 44px;
    height: 44px;
    background: transparent;
    color: var(--on-primary);
  }
  .body {
    grid-column: 2;
    padding-top: 2px;
  }
  .text {
    font-size: 15px;
  }
  .row-menu {
    grid-column: 3;
    width: 44px;
    height: 44px;
    font-size: 20px;
  }
  .row-actions {
    grid-column: 2 / -1;
    gap: 8px;
  }
  .row-actions button {
    flex: 1 1 auto;
    min-height: 44px;
    font-size: 13.5px;
  }
  .edit-text {
    min-height: 44px;
    font-size: 15px;
  }
  .edit-due,
  .edit-pri {
    min-height: 44px;
    font-size: 15px;
  }
  .edit-actions .btn {
    flex: 1;
    min-height: 44px;
  }
  .undo {
    grid-column: 3;
    min-height: 44px;
  }
  .done-row {
    align-items: center;
  }
}
</style>
