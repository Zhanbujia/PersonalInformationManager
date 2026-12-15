<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from '@/components/AppIcon.vue'

const props = withDefaults(
  defineProps<{
    total: number
    page: number
    pageSize: number
    pageSizes?: number[]
    unit?: string
    compact?: boolean
  }>(),
  {
    pageSizes: () => [10, 20, 50],
    unit: '条',
    compact: false,
  },
)

const emit = defineEmits<{
  (e: 'update:page', page: number): void
  (e: 'update:pageSize', size: number): void
}>()

const pageCount = computed(() => Math.max(1, Math.ceil(props.total / Math.max(1, props.pageSize))))
const current = computed(() => Math.min(pageCount.value, Math.max(1, props.page)))
const from = computed(() => (props.total ? (current.value - 1) * props.pageSize + 1 : 0))
const to = computed(() => Math.min(props.total, current.value * props.pageSize))

const pages = computed<(number | 'gap')[]>(() => {
  const count = pageCount.value
  if (count <= 7) return Array.from({ length: count }, (_, i) => i + 1)
  const values = new Set<number>([1, count, current.value - 1, current.value, current.value + 1])
  const list = [...values].filter((n) => n >= 1 && n <= count).sort((a, b) => a - b)
  const result: (number | 'gap')[] = []
  for (const n of list) {
    const prev = result[result.length - 1]
    if (typeof prev === 'number' && n - prev > 1) result.push('gap')
    result.push(n)
  }
  return result
})

function jump(page: number): void {
  const next = Math.min(pageCount.value, Math.max(1, page))
  if (next !== current.value) emit('update:page', next)
}

function onSize(event: Event): void {
  const size = Number((event.target as HTMLSelectElement).value)
  if (!Number.isFinite(size) || size <= 0) return
  emit('update:pageSize', size)
  emit('update:page', 1)
}
</script>

<template>
  <nav class="pager" :class="{ compact }" aria-label="分页">
    <span class="pager-info">
      <template v-if="compact">{{ from }}–{{ to }} / {{ total }}</template>
      <template v-else>{{ from }}–{{ to }} / 共 {{ total }} {{ unit }}</template>
    </span>
    <div class="pager-pages">
      <button
        class="pager-btn arrow"
        type="button"
        :disabled="current <= 1"
        aria-label="上一页"
        @click="jump(current - 1)"
      >
        <AppIcon name="chevron" :size="12" class="prev" />
      </button>
      <template v-for="(p, i) in pages" :key="`${p}-${i}`">
        <span v-if="p === 'gap'" class="pager-gap">…</span>
        <button
          v-else
          class="pager-btn"
          type="button"
          :class="{ on: p === current }"
          :aria-current="p === current ? 'page' : undefined"
          @click="jump(p)"
        >
          {{ p }}
        </button>
      </template>
      <button
        class="pager-btn arrow"
        type="button"
        :disabled="current >= pageCount"
        aria-label="下一页"
        @click="jump(current + 1)"
      >
        <AppIcon name="chevron" :size="12" class="next" />
      </button>
    </div>
    <label class="pager-size">
      <span v-if="!compact">每页</span>
      <select :value="pageSize" aria-label="每页数量" @change="onSize">
        <option v-for="s in pageSizes" :key="s" :value="s">{{ s }}</option>
      </select>
      <span v-if="!compact">{{ unit }}</span>
    </label>
  </nav>
</template>

<style scoped>
.pager {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding: 12px 4px 4px;
  color: var(--muted);
  font-size: 11.5px;
}
.pager-info {
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.pager-pages {
  display: flex;
  align-items: center;
  gap: 3px;
  margin-left: auto;
}
.pager-btn {
  display: grid;
  place-items: center;
  min-width: 27px;
  height: 27px;
  padding: 0 6px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--muted);
  font: inherit;
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
}
.pager-btn:hover:not(:disabled) {
  border-color: color-mix(in srgb, var(--green) 40%, var(--line));
  color: var(--green);
}
.pager-btn.on {
  border-color: var(--green);
  background: var(--green-soft);
  color: var(--green);
  font-weight: 600;
}
.pager-btn:disabled {
  opacity: 0.4;
  cursor: default;
}
.pager-btn.arrow {
  padding: 0;
}
.pager-btn.arrow :deep(svg) {
  transform: rotate(90deg);
}
.pager-btn.arrow.next :deep(svg) {
  transform: rotate(-90deg);
}
.pager-gap {
  min-width: 16px;
  text-align: center;
  color: var(--muted);
}
.pager-size {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
}
.pager-size select {
  height: 27px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--ink);
  font: inherit;
  font-size: 11.5px;
  padding: 0 5px;
}
.pager.compact {
  gap: 5px;
  padding: 7px 2px 2px;
  font-size: 10px;
  flex-wrap: nowrap;
}
.pager.compact .pager-pages {
  margin-left: auto;
  gap: 2px;
}
.pager.compact .pager-btn {
  min-width: 23px;
  height: 23px;
  font-size: 10px;
}
.pager.compact .pager-btn:not(.arrow),
.pager.compact .pager-gap {
  display: none;
}
.pager.compact .pager-info {
  width: auto;
  font-size: 10px;
}
.pager.compact .pager-size select {
  height: 23px;
  font-size: 10px;
}
@media (max-width: 860px) {
  /* 紧凑分页也需要完整的手指触控区域。 */
  .pager .pager-btn {
    min-width: 44px;
    height: 44px;
    font-size: 12.5px;
  }
  .pager .pager-size select {
    height: 44px;
    font-size: 16px;
    max-width: 110px;
  }
  .pager.compact { flex-wrap: wrap; gap: 6px; }
  .pager.compact .pager-info { font-size: 12px; }
  .pager.compact .pager-pages { gap: 4px; }
}
@media (max-width: 520px) {
  .pager {
    gap: 7px;
  }
  .pager-pages {
    margin-left: 0;
    flex-wrap: wrap;
  }
  .pager-size {
    margin-left: auto;
  }
}
</style>
