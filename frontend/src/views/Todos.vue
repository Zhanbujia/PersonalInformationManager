<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import { captureTodosSession, isTodosSessionCurrent, useTodosStore } from '@/stores/todos'

const store = useTodosStore()
const text = ref('')
const due = ref('')

const composing = ref(false)
const draftVersion = ref(0)
const pageNo = computed(() => Math.floor(store.offset / store.pageSize) + 1)
const pageCount = computed(() => Math.max(1, Math.ceil(store.total / store.pageSize)))

function load(offset = store.offset) {
  void store.fetch(offset).catch(() => void 0)
}
onMounted(() => load(0))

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

async function toggle(id: string) {
  const todo = store.groups.flatMap((g) => g.todos).find((t) => t.id === id)
  const found = todo ?? store.open.find((t) => t.id === id)
  if (!found) return
  if (store.busy[id]) return
  const session = captureTodosSession()
  try {
    await store.toggle(found)
  } catch (err) {
    if (isTodosSessionCurrent(session)) ElMessage.error((err as Error).message)
  }
}

function overdue(d?: string | null) {
  if (!d) return false
  const today = new Date().toISOString().slice(0, 10)
  return d < today
}
</script>

<template>
  <div class="page todos">
    <div class="card add">
      <AppIcon name="plus" :size="17" class="add-ico" />
      <input v-model="text" type="text" aria-label="要做的事" placeholder="要做的事…（回车添加）" @input="draftVersion++" @compositionstart="composing = true" @compositionend="composing = false" @keydown="onKeydown" />
      <div class="due-field">
        <input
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

    <div v-if="store.refreshError || store.error" class="card card-pad" role="alert">
      {{ store.refreshError || store.error }}
      <button class="btn sm" :disabled="store.loading" @click="load()">重新加载</button>
    </div>
    <div class="card pager-bar">
      <span class="tiny muted tabular">共 {{ store.total }} 条 · 第 {{ pageNo }} / {{ pageCount }} 页</span>
      <div class="pager-actions">
        <button class="btn sm" :disabled="store.loading || store.offset === 0" @click="load(Math.max(0, store.offset - store.pageSize))">上一页</button>
        <button class="btn sm" :disabled="store.loading || !store.hasMore" @click="load(store.offset + store.pageSize)">下一页</button>
      </div>
    </div>

    <div v-if="store.loading && !store.groups.length" class="card card-pad">
      <div class="skeleton" style="width: 40%; margin-bottom: 12px" />
      <div class="skeleton" style="width: 70%" />
    </div>

    <div v-for="g in store.groups" :key="g.bucket" class="group card">
      <div class="group-head">
        <h2>{{ g.label }}</h2>
        <span v-if="g.todos.length" class="count tabular">{{ g.todos.length }}</span>
      </div>

      <div v-if="!g.todos.length" class="group-empty tiny muted">这里空着。</div>

      <ul v-else class="list">
        <li v-for="t in g.todos" :key="t.id" class="row">
          <button class="check" :disabled="store.busy[t.id]" :aria-busy="!!store.busy[t.id]" :aria-label="store.busy[t.id] ? '正在完成' : `标记完成：${t.text}`" @click="toggle(t.id)">
            <span v-if="store.busy[t.id]">…</span>
            <AppIcon v-else name="check" :size="11" :stroke="2.2" />
          </button>
          <span class="text">{{ t.text }}<span v-if="store.errors[t.id]" role="alert"> · {{ store.errors[t.id] }}</span></span>
          <span v-if="t.dueDate" class="due-chip" :class="{ late: overdue(t.dueDate) }">
            {{ t.dueDate }}
          </span>
          <span class="pri tiny muted tabular">P{{ t.priority }}</span>
        </li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.todos {
  max-width: 820px;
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
@media (max-width: 520px) {
  .pager-bar {
    justify-content: center;
  }
  .pager-actions .btn {
    flex: 1;
  }
}
.add {
  display: flex;
  gap: 10px;
  align-items: center;
  margin-bottom: 16px;
  padding: 10px 12px;
}
.add-ico {
  color: var(--muted);
  margin-left: 2px;
}
.add input[type='text'] {
  flex: 1;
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
  border-radius: 20px;
  padding: 0 7px;
  font-size: 11px;
}
.group-empty {
  padding: 0 16px 14px;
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
  transition: background 0.12s;
}
.row:hover {
  background: var(--surface-2);
}
.check {
  width: 18px;
  height: 18px;
  border-radius: 6px;
  border: 1.5px solid var(--line-2);
  background: transparent;
  color: transparent;
  display: grid;
  place-items: center;
  flex-shrink: 0;
  transition: all 0.12s;
}
.check:disabled {
  color: var(--muted);
  cursor: wait;
}
.check:hover {
  border-color: var(--green);
  color: var(--green);
  background: var(--green-soft);
}
.text {
  flex: 1;
  font-size: 13.5px;
  line-height: 1.55;
}
.due-chip {
  font-size: 11px;
  color: var(--muted);
  background: var(--surface-2);
  border-radius: 6px;
  padding: 1px 7px;
  font-variant-numeric: tabular-nums;
}
.due-chip.late {
  color: var(--danger);
  background: var(--danger-soft);
}
.pri {
  width: 22px;
  text-align: right;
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
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 8px;
    padding: 12px;
    margin-bottom: 12px;
  }
  .add-ico {
    display: none;
  }
  .add input[type='text'] {
    grid-column: 1 / -1;
    min-width: 0;
    min-height: 44px;
    padding: 8px 4px;
    font-size: 16px;
    border-bottom: 1px solid var(--line);
    border-radius: 0;
  }
  .add .due {
    width: 100%;
    min-width: 0;
    min-height: 44px;
    font-size: 16px;
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--ink);
  }
  .group {
    margin-bottom: 12px;
  }
  .row {
    display: grid;
    grid-template-columns: 44px minmax(0, 1fr) auto;
    gap: 4px 8px;
    padding: 10px 12px;
    align-items: start;
  }
  /* 44px 是触控热区；视觉上的勾选框仍保持 22px，避免一大块空方框压住列表 */
  .check {
    grid-column: 1;
    grid-row: 1 / span 2;
    position: relative;
    width: 44px;
    height: 44px;
    padding: 0;
    border: 0;
    border-radius: 10px;
    background: transparent;
  }
  .check::before {
    content: '';
    position: absolute;
    left: 50%;
    top: 50%;
    width: 22px;
    height: 22px;
    transform: translate(-50%, -50%);
    border: 1.5px solid var(--line-2);
    border-radius: 7px;
    background: transparent;
  }
  .check:hover::before {
    border-color: var(--green);
    background: var(--green-soft);
  }
  .text {
    grid-column: 2;
    min-width: 0;
    padding-top: 2px;
    font-size: 14px;
    overflow-wrap: anywhere;
    white-space: pre-wrap;
  }
  .due-chip {
    grid-column: 2;
    grid-row: 2;
    justify-self: start;
    max-width: 100%;
    overflow-wrap: anywhere;
  }
  .pri {
    grid-column: 3;
    grid-row: 1;
    padding-top: 4px;
  }
}
</style>
