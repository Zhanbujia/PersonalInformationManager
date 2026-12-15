<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'

/** ⌘/Ctrl+K 命令面板：跳转页面、发起动作、把搜索词带进笔记。 */
const open = defineModel<boolean>({ default: false })
const router = useRouter()

interface Cmd {
  id: string
  label: string
  hint: string
  icon: string
  run: () => void
}

const query = ref('')
const active = ref(0)
const inputEl = ref<HTMLInputElement | null>(null)

const commands = computed<Cmd[]>(() => {
  const q = query.value.trim()
  const nav: Cmd[] = [
    { id: 'today', label: '今日', hint: '概览', icon: 'home', run: () => go('today') },
    { id: 'capture', label: '记一笔', hint: '收集', icon: 'pen', run: () => go('capture') },
    { id: 'inbox', label: '备忘录', hint: '收集', icon: 'inbox', run: () => go('inbox') },
    { id: 'library', label: '资料库', hint: '知识', icon: 'folder', run: () => go('library') },
    { id: 'ask', label: '问一句', hint: '知识', icon: 'chat', run: () => go('ask') },
    { id: 'todos', label: '待办', hint: '行动', icon: 'todo', run: () => go('todos') },
    { id: 'digest', label: '回顾', hint: '行动', icon: 'chart', run: () => go('digest') },
  ]
  const extra: Cmd[] = q
    ? [
        {
          id: 'search',
          label: `在备忘录中搜索「${q}」`,
          hint: '搜索',
          icon: 'search',
          run: () => go('inbox', { q }),
        },
      ]
    : []
  const all = [...nav, ...extra]
  if (!q) return all
  return all.filter((c) => c.label.toLowerCase().includes(q.toLowerCase()) || c.hint.includes(q))
})

function go(name: string, extra: Record<string, string> = {}) {
  router.push({ name, query: extra })
  close()
}

function close() {
  open.value = false
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    e.preventDefault()
    close()
    return
  }
  if (e.key === 'ArrowDown') {
    e.preventDefault()
    active.value = (active.value + 1) % Math.max(1, commands.value.length)
    return
  }
  if (e.key === 'ArrowUp') {
    e.preventDefault()
    active.value = (active.value - 1 + commands.value.length) % Math.max(1, commands.value.length)
    return
  }
  if (e.key === 'Enter') {
    e.preventDefault()
    commands.value[active.value]?.run()
  }
}

watch(open, async (v) => {
  if (!v) return
  query.value = ''
  active.value = 0
  await nextTick()
  inputEl.value?.focus()
})

watch(query, () => {
  active.value = 0
})
</script>

<template>
  <div v-if="open" class="palette-wrap" role="dialog" aria-modal="true" aria-label="命令面板" @click.self="close">
    <div class="palette" @keydown="onKeydown">
      <div class="p-search">
        <AppIcon name="search" :size="17" />
        <input
          ref="inputEl"
          v-model="query"
          type="text"
          placeholder="搜索或跳转…"
          aria-label="搜索或跳转"
          @keydown.esc="close"
        />
        <button class="btn sm ghost" @click="close">Esc</button>
      </div>

      <div class="p-list" role="listbox" aria-label="命令列表">
        <button
          v-for="(c, i) in commands"
          :key="c.id"
          class="p-item"
          :class="{ active: i === active }"
          role="option"
          :aria-selected="i === active"
          @mouseenter="active = i"
          @click="c.run()"
        >
          <AppIcon :name="c.icon" :size="17" />
          <span>{{ c.label }}</span>
          <span class="k">{{ c.hint }}</span>
        </button>
        <div v-if="!commands.length" class="p-empty">没有匹配的命令</div>
      </div>

      <div class="palette-foot">↑↓ 选择 · Enter 打开 · Esc 关闭</div>
    </div>
  </div>
</template>

<style scoped>
.palette-wrap {
  position: fixed;
  inset: 0;
  z-index: 100;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding-top: 14vh;
  background: var(--overlay);
  backdrop-filter: blur(4px);
}
.palette {
  width: min(560px, 92vw);
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--r-lg);
  box-shadow: var(--shadow-lg);
  overflow: hidden;
  animation: palette-in 0.16s ease-out;
}
@keyframes palette-in {
  from {
    opacity: 0;
    transform: translateY(-6px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}
.p-search {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 15px;
  border-bottom: 1px solid var(--line);
  color: var(--muted);
}
.p-search input {
  border: none;
  background: transparent;
  padding: 0;
  font-size: 14px;
  box-shadow: none;
}
.p-search input:focus {
  box-shadow: none;
  border: none;
}
.p-list {
  max-height: 46vh;
  overflow-y: auto;
  padding: 6px;
}
.p-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 11px;
  border: none;
  border-radius: var(--r-sm);
  background: none;
  color: var(--ink);
  font-size: 13px;
  text-align: left;
}
.p-item .k {
  margin-left: auto;
  font-size: 11px;
  color: var(--muted);
}
.p-item.active {
  background: var(--green-soft);
  color: var(--green);
}
.p-empty {
  padding: 22px;
  text-align: center;
  font-size: 12.5px;
  color: var(--muted);
}
.palette-foot {
  padding: 8px 15px;
  border-top: 1px solid var(--line);
  font-size: 10.5px;
  color: var(--muted);
}
</style>
