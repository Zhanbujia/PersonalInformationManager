<script setup lang="ts">
import type { Citation } from '@/types'

defineProps<{ citations: Citation[] }>()
const emit = defineEmits<{ (e: 'open', c: Citation): void }>()
</script>

<template>
  <div v-if="citations.length" class="cites">
    <button
      v-for="c in citations"
      :key="c.n"
      class="badge"
      :title="c.quote || ''"
      :aria-label="`查看来源 ${c.n}：${c.title || '来源记录'}`"
      @click="emit('open', c)"
    >
      <span>{{ c.n }}</span><span class="source-title">{{ c.title || '来源记录' }}</span>
    </button>
  </div>
</template>

<style scoped>
.cites {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed var(--line);
}
.badge {
  min-width: 22px;
  height: 22px;
  border-radius: var(--r-sm);
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--muted);
  font-size: 11.5px;
  cursor: pointer;
  padding: 0 6px;
  transition: all 0.12s;
}
.badge:hover {
  border-color: var(--accent);
  color: var(--accent);
  background: var(--accent-soft);
}
.source-title { display: none; }
@media (max-width: 860px) {
  .badge { display: inline-flex; align-items: center; gap: 8px; min-height: 44px; height: auto; max-width: 100%; padding: 8px 12px; font-size: 13px; border-radius: var(--r); color: var(--green); background: var(--surface-2); }
  .source-title { display: block; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 220px; }
}
</style>
