<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { http } from '@/api/client'
import { useTodosStore } from '@/stores/todos'
import MarkdownText from '@/components/MarkdownText.vue'
import AppIcon from '@/components/AppIcon.vue'
import type { Digest } from '@/types'

const todos = useTodosStore()

const kind = ref<'weekly' | 'monthly'>('weekly')
const range = ref<{ periodStart: string; periodEnd: string } | null>(null)
const generating = ref(false)
const list = ref<Digest[]>([])
const current = ref<Digest | null>(null)
const jobId = ref<number | null>(null)

onMounted(async () => {
  await Promise.all([loadRange(), loadList()])
})

async function loadRange() {
  range.value = await http.get(`/digests/range/preview?kind=${kind.value}`)
}

async function loadList() {
  list.value = await http.get<Digest[]>('/digests?limit=20')
  if (!current.value && list.value.length) current.value = list.value[0]
}

async function generate() {
  generating.value = true
  try {
    const res = await http.post<{ jobId: number; estimatedSeconds: number }>('/digests', {
      kind: kind.value,
      periodStart: range.value?.periodStart,
      periodEnd: range.value?.periodEnd,
    })
    jobId.value = res.jobId
    ElMessage.info('正在生成，大概半分钟')
    await poll(res.jobId)
  } catch (err) {
    ElMessage.error((err as Error).message)
  } finally {
    generating.value = false
  }
}

async function poll(id: number) {
  for (let i = 0; i < 60; i++) {
    await new Promise((r) => setTimeout(r, 2000))
    const s = await http.get<{ status: string; digestId?: string; error?: string }>(
      `/digests/jobs/${id}`,
    )
    if (s.status === 'done' && s.digestId) {
      const d = await http.get<Digest>(`/digests/${s.digestId}`)
      await loadList()
      current.value = d
      ElMessage.success('生成好了')
      return
    }
    if (s.status === 'failed') {
      ElMessage.error(s.error || '生成失败')
      return
    }
  }
  ElMessage.warning('等太久了，稍后刷新看看')
}

async function adopt(digest: Digest, index: number) {
  const item = digest.actionItems[index]
  try {
    await todos.create(item.text)
    ElMessage.success('已加进待办')
  } catch (err) {
    ElMessage.error((err as Error).message)
  }
}

function switchKind(k: 'weekly' | 'monthly') {
  kind.value = k
  loadRange()
}
</script>

<template>
  <div class="page digest">
    <div class="card generator">
      <div class="seg" role="tablist" aria-label="总结周期">
        <button
          :class="{ on: kind === 'weekly' }"
          role="tab"
          :aria-selected="kind === 'weekly'"
          @click="switchKind('weekly')"
        >
          周总结
        </button>
        <button
          :class="{ on: kind === 'monthly' }"
          role="tab"
          :aria-selected="kind === 'monthly'"
          @click="switchKind('monthly')"
        >
          月总结
        </button>
      </div>
      <div class="range">
        <div class="tiny muted">统计区间</div>
        <div class="range-val tabular">{{ range?.periodStart }} → {{ range?.periodEnd }}</div>
      </div>
      <button class="btn primary" :disabled="generating" @click="generate">
        <AppIcon :name="generating ? 'clock' : 'spark'" :size="15" />
        {{ generating ? '生成中…' : '生成回顾' }}
      </button>
    </div>

    <div class="layout">
      <aside v-if="list.length > 1" class="history">
        <div class="rail-title">历史</div>
        <button
          v-for="d in list"
          :key="d.id"
          class="history-item"
          :class="{ on: current?.id === d.id }"
          @click="current = d"
        >
          <span class="kind">{{ d.kind === 'weekly' ? '周' : d.kind === 'monthly' ? '月' : '临' }}</span>
          <span class="date">{{ d.periodStart.slice(5) }}</span>
          <span v-if="d.stale" class="stale">过期</span>
        </button>
      </aside>

      <section class="panel">
        <div v-if="!current" class="card empty">
          <div class="empty-ico"><AppIcon name="chart" :size="20" /></div>
          <div class="empty-title">还没有总结</div>
          <div class="empty-hint">先记几天东西，再点上面的「生成回顾」。正文里的数字都能在统计里核对。</div>
        </div>

        <article v-else class="card content">
          <div v-if="current.stale" class="stale-bar small">
            部分依据的记录后来被重新分析过，这份总结的结论可能已经不准，建议重新生成。
          </div>

          <header class="content-head">
            <div>
              <h2>
                {{ current.kind === 'weekly' ? '周总结' : current.kind === 'monthly' ? '月总结' : '临时总结' }}
              </h2>
              <div class="tiny muted tabular">
                {{ current.periodStart }} — {{ current.periodEnd }}
              </div>
            </div>
            <span class="tag">{{ current.model || '无模型' }}</span>
          </header>

          <div v-if="current.stats?.itemCount !== undefined" class="stat-strip">
            <div class="mini-stat">
              <div class="lbl">记录</div>
              <div class="num tabular">{{ current.stats.itemCount }}</div>
            </div>
            <div class="mini-stat">
              <div class="lbl">活跃天数</div>
              <div class="num tabular">{{ current.stats.activeDays }}</div>
            </div>
            <div class="mini-stat">
              <div class="lbl">完成任务</div>
              <div class="num tabular">{{ current.stats.todoDone ?? 0 }}</div>
            </div>
            <div class="mini-stat">
              <div class="lbl">关联线索</div>
              <div class="num tabular">{{ current.stats.linkCount ?? 0 }}</div>
            </div>
          </div>

          <div class="marked">
            <MarkdownText :source="current.contentMd" />
          </div>

          <div v-if="current.actionItems.length" class="actions">
            <h3>可以接着做的事</h3>
            <div v-for="(a, i) in current.actionItems" :key="i" class="action">
              <span class="idx">{{ i + 1 }}</span>
              <div class="action-main">
                <div class="action-text">{{ a.text }}</div>
                <div class="small muted">{{ a.reason }}</div>
                <button class="btn sm" @click="adopt(current, i)">加进待办</button>
              </div>
            </div>
          </div>

          <details v-if="Object.keys(current.stats).length" class="stats">
            <summary class="small muted">统计原值（正文里的数字都来自这里）</summary>
            <pre class="small">{{ JSON.stringify(current.stats, null, 2) }}</pre>
          </details>
        </article>
      </section>
    </div>
  </div>
</template>

<style scoped>
.digest {
  max-width: 900px;
}
.generator {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-bottom: 16px;
  padding: 12px 14px;
  flex-wrap: wrap;
}
.seg {
  display: flex;
  background: var(--surface-2);
  border-radius: var(--r-sm);
  padding: 3px;
  gap: 2px;
}
.seg button {
  border: none;
  background: none;
  padding: 5px 14px;
  border-radius: 8px;
  font-size: 12.5px;
  color: var(--muted);
  transition: all 0.12s;
}
.seg button.on {
  background: var(--surface);
  color: var(--ink);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08);
}
.range {
  flex: 1;
  min-width: 160px;
}
.range-val {
  font-size: 12.5px;
  color: var(--ink-2);
}
.layout {
  display: flex;
  gap: 14px;
  align-items: flex-start;
}
.history {
  width: 104px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.rail-title {
  font-size: 10.5px;
  color: var(--muted);
  letter-spacing: 0.8px;
  padding: 0 8px 4px;
}
.history-item {
  display: flex;
  align-items: center;
  gap: 6px;
  border: none;
  background: none;
  padding: 6px 8px;
  border-radius: 8px;
  font-size: 12px;
  color: var(--ink-2);
  text-align: left;
}
.history-item:hover {
  background: var(--surface-2);
}
.history-item.on {
  background: var(--green-soft);
  color: var(--green);
}
.history-item .kind {
  font-weight: 600;
}
.history-item .date {
  font-variant-numeric: tabular-nums;
  color: var(--muted);
}
.history-item.on .date {
  color: var(--green);
}
.stale {
  margin-left: auto;
  color: var(--warn);
  font-size: 10px;
}
.panel {
  flex: 1;
  min-width: 0;
}
.content {
  padding: 20px 22px;
}
.content-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  margin-bottom: 14px;
}
.content-head h2 {
  font-size: 15px;
}
.stale-bar {
  background: var(--warn-soft);
  border: 1px solid var(--warn);
  color: var(--warn);
  border-radius: 8px;
  padding: 7px 10px;
  margin-bottom: 14px;
}
.stat-strip {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
  padding: 12px;
  background: var(--surface-2);
  border-radius: var(--r-sm);
  margin-bottom: 16px;
}
.mini-stat .lbl {
  font-size: 11px;
  color: var(--muted);
}
.mini-stat .num {
  font-size: 19px;
  font-weight: 600;
  letter-spacing: -0.3px;
}
.marked {
  font-size: 13.5px;
  line-height: 1.85;
}
.actions {
  margin-top: 20px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}
.actions h3 {
  font-size: 13px;
  color: var(--muted);
  font-weight: 500;
  margin-bottom: 8px;
}
.action {
  display: flex;
  gap: 10px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 12px;
  margin-top: 8px;
  background: var(--surface-2);
}
.action .idx {
  width: 20px;
  height: 20px;
  border-radius: 6px;
  background: var(--gold-soft);
  color: var(--gold-ink);
  font-size: 11px;
  font-weight: 600;
  display: grid;
  place-items: center;
  flex-shrink: 0;
}
.action-main {
  min-width: 0;
}
.action-text {
  font-size: 12.5px;
  line-height: 1.7;
}
.action .btn {
  margin-top: 8px;
}
.stats {
  margin-top: 18px;
}
.stats summary {
  cursor: pointer;
}
.stats pre {
  background: var(--surface-2);
  padding: 10px;
  border-radius: 8px;
  overflow-x: auto;
  max-height: 260px;
}
.empty {
  padding: 44px 20px;
  gap: 4px;
}

@media (max-width: 860px) {
  .layout {
    flex-direction: column;
  }
  .history {
    width: 100%;
    flex-direction: row;
    overflow-x: auto;
  }
  .stat-strip {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>
