<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import { useTodosStore } from '@/stores/todos'

const store = useTodosStore()
const text = ref('')
const due = ref('')

onMounted(() => store.fetch().catch(() => void 0))

async function add() {
  const t = text.value.trim()
  if (!t) return
  try {
    await store.create(t, due.value || null)
    text.value = ''
    due.value = ''
  } catch (err) {
    ElMessage.error((err as Error).message)
  }
}

async function toggle(id: string) {
  const todo = store.groups.flatMap((g) => g.todos).find((t) => t.id === id)
  const found = todo ?? store.open.find((t) => t.id === id)
  if (!found) return
  await store.toggle(found)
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
      <input v-model="text" type="text" aria-label="要做的事" placeholder="要做的事…（回车添加）" @keydown.enter="add" />
      <div class="due-field">
        <input
          v-model="due"
          type="date"
          class="due"
          :class="{ 'is-empty': !due }"
          lang="zh-CN"
          aria-label="截止日期"
        />
        <span v-if="!due" class="due-ph" aria-hidden="true">截止日期</span>
      </div>
      <button class="btn primary" :disabled="!text.trim()" @click="add">添加</button>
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
          <button class="check" title="标记完成" aria-label="标记完成" @click="toggle(t.id)">
            <AppIcon name="check" :size="11" :stroke="2.2" />
          </button>
          <span class="text">{{ t.text }}</span>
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
