<script setup lang="ts">
import { onMounted, onUnmounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useDigestController } from '@/stores/digests'
import { isNativeApp } from '@/api/endpoint'
import * as client from '@/api/client'
import { App as NativeApp } from '@capacitor/app'
import type { PluginListenerHandle } from '@capacitor/core'
import { useTodosStore } from '@/stores/todos'
import MarkdownText from '@/components/MarkdownText.vue'
import AppIcon from '@/components/AppIcon.vue'
import type { Digest } from '@/types'

const todos = useTodosStore()

const auth = useAuthStore()
const router = useRouter()
const controller = useDigestController(() => auth.user?.id)
const { kind, range, rangeLoading, listLoading, submitting, pending, list, current,
  hasMore, error, rangeError, listError, busy, frozen, loadRange, loadList,
  switchKind, submit, resume, acknowledgeFailure } = controller
let mounted = false
let nativeListener: PluginListenerHandle | undefined
onMounted(() => {
  mounted = true
  controller.start()
  document.addEventListener('visibilitychange', resume)
  window.addEventListener('online', resume)
  window.addEventListener('focus', resume)
  if (isNativeApp()) {
    void NativeApp.addListener('appStateChange', ({ isActive }) => {
      if (mounted && isActive) resume()
    }).then(handle => {
      if (mounted) nativeListener = handle
      else void handle.remove()
    }).catch(() => { /* WebView 的 visibilitychange 仍可恢复查询。 */ })
  }
})
watch(() => auth.user?.id, () => { if (mounted) controller.start() })
onUnmounted(() => {
  mounted = false
  controller.stop()
  void nativeListener?.remove()
  document.removeEventListener('visibilitychange', resume)
  window.removeEventListener('online', resume)
  window.removeEventListener('focus', resume)
})

function stateOf(digest: Digest, index: number) {
  return (digest.adoptedActions ?? []).find((s) => s.index === index) ?? null
}

function evidenceOf(digest: Digest, ids: string[]) {
  const all = digest.evidence ?? []
  return ids.map((id) => all.find((e) => e.itemId === id)).filter((e): e is NonNullable<typeof e> => !!e)
}

function stateLabel(state: NonNullable<ReturnType<typeof stateOf>>) {
  if (state.todoStatus === 'done') return '已完成'
  if (state.todoStatus === 'open') return '已加入待办'
  if (state.todoStatus === 'dropped') return '待办已放弃'
  return '关联待办已删除'
}

async function adopt(digest: Digest, index: number) {
  const item = digest.actionItems[index]
  if (stateOf(digest, index)) return
  const session = controller.capture()
  try {
    const todo = await todos.create(item.text)
    if (!controller.valid(session)) return
    try {
      await client.http.post(`/digests/${digest.id}/actions/${index}/adopt`, { todoId: todo.id })
      if (!controller.valid(session)) return
      await controller.refreshCurrent()
      ElMessage.success('已加进待办，完成后这里会同步状态')
    } catch (err) {
      // 待办已经建好，只是没记上关联；提示用户去待办页，不要重复点。
      if (controller.valid(session)) {
        ElMessage.warning(`待办已创建，但未记录到这条建议：${(err as Error).message}`)
      }
    }
  } catch (err) {
    if (controller.valid(session)) ElMessage.error((err as Error).message)
  }
}

function openEvidence(e: { itemId: string; kind?: string | null; missing?: boolean }) {
  if (e.missing) return
  void router.push(
    e.kind === 'file'
      ? { name: 'library', query: { open: e.itemId } }
      : { name: 'inbox', query: { focus: e.itemId } },
  )
}
</script>

<template>
  <div class="page digest">
    <div class="card generator">
      <div class="seg" role="tablist" aria-label="总结周期">
        <button
          :class="{ on: kind === 'weekly' }"
          :disabled="frozen"
          role="tab"
          :aria-selected="kind === 'weekly'"
          @click="switchKind('weekly')"
        >
          周总结
        </button>
        <button
          :class="{ on: kind === 'monthly' }"
          :disabled="frozen"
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
      <span v-if="rangeLoading" class="small muted">正在加载区间…</span>
      <button v-if="rangeError" class="btn sm" @click="loadRange">重试区间</button>
      <button class="btn primary" :disabled="busy || frozen || rangeLoading || !range" @click="submit">
        <AppIcon :name="busy ? 'clock' : 'spark'" :size="15" />
        {{ busy ? '生成中…' : '生成回顾' }}
      </button>
      <div v-if="pending" class="small" role="status">
        {{ pending.kind === 'weekly' ? '周回顾' : '月回顾' }}：{{ pending.periodStart }} — {{ pending.periodEnd }}
        <span v-if="pending.jobId">任务 #{{ pending.jobId }}</span>
        <span v-if="pending.failed">生成失败：{{ pending.failed }}</span>
        <button v-if="pending.failed" class="btn sm" @click="acknowledgeFailure">确认失败，允许重新生成</button>
        <button v-else-if="error && !submitting" class="btn sm" @click="pending.jobId ? resume() : submit()">
          {{ pending.jobId ? '继续查询' : '重试原请求' }}
        </button>
      </div>
      <div v-if="error || rangeError" class="small" role="alert">{{ error || rangeError }}</div>
    </div>

    <div class="layout">
      <aside v-if="list.length || listLoading || listError" class="history">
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
        <span v-if="listLoading" class="small muted">加载中…</span>
        <span v-if="listError" class="small" role="alert">{{ listError }}</span>
        <button v-if="listError || hasMore" class="btn sm" :disabled="listLoading" @click="loadList(list.length > 0)">
          {{ listError ? '重试历史' : '更多历史' }}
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
                <div v-if="evidenceOf(current, a.evidenceItemIds).length" class="evidence">
                  <span class="tiny muted ev-label">依据</span>
                  <button
                    v-for="e in evidenceOf(current, a.evidenceItemIds)"
                    :key="e.itemId"
                    class="ev"
                    :class="{ missing: e.missing }"
                    :title="e.quote || e.title"
                    :disabled="e.missing"
                    @click="openEvidence(e)"
                  >
                    {{ e.title }}<span v-if="e.quote" class="ev-quote"> · {{ e.quote.slice(0, 30) }}…</span>
                  </button>
                </div>
                <div class="action-foot">
                  <span
                    v-if="stateOf(current, i)"
                    class="state"
                    :class="stateOf(current, i)?.todoStatus || 'gone'"
                  >{{ stateLabel(stateOf(current, i)!) }}</span>
                  <button v-else class="btn sm" @click="adopt(current, i)">加进待办</button>
                </div>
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
  border-radius: var(--r-sm);
  font-size: 12.5px;
  color: var(--muted);
  transition: all 0.12s;
}
.seg button.on {
  background: var(--surface);
  color: var(--ink);
  box-shadow: var(--control-shadow);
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
  border-radius: var(--r-sm);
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
  border-radius: var(--r-sm);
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
  border-radius: var(--r);
  margin-top: 8px;
  background: var(--surface-2);
}
.action .idx {
  width: 20px;
  height: 20px;
  border-radius: var(--r-sm);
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
  flex: 1;
}
.action-text {
  font-size: 12.5px;
  line-height: 1.7;
}
.evidence {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
}
.ev-label {
  flex-shrink: 0;
}
.ev {
  max-width: 100%;
  padding: 5px 10px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--surface);
  color: var(--ink-2);
  font: inherit;
  font-size: 11.5px;
  line-height: 1.4;
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ev:hover:not(:disabled) {
  border-color: var(--green);
  color: var(--green);
}
.ev.missing {
  color: var(--muted);
  text-decoration: line-through;
  cursor: default;
}
.ev-quote {
  color: var(--muted);
}
.action-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
}
.state {
  display: inline-flex;
  align-items: center;
  padding: 4px 9px;
  border-radius: 999px;
  background: var(--surface-2);
  color: var(--muted);
  font-size: 12px;
}
.state.open,
.state.done {
  background: var(--green-soft);
  color: var(--green);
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
  border-radius: var(--r-sm);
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
