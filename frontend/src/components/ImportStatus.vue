<script setup lang="ts">
/**
 * 文件导入状态：顶栏按钮 + 右侧滑出面板。
 *
 * 设计取舍：
 * - **进度是阶段级的**（抽取 → 分析 → 向量 → 关联）。解析器调用和模型调用都是一次阻塞调用，
 *   没有内部进度可报，所以百分比只在阶段切换时跳变。面板同时显示"第 2/4 步 · AI 分析"，
 *   让人一眼知道停在哪儿，而不是盯着不动的数字猜。
 * - **速度 = 已处理字符 / 处理耗时**（不含排队）。样本不足 0.5 秒时后端返回 null，这里显示"计算中"。
 * - **面板数据每 2.5 秒刷新**，只在资料库里挂载，不会给其它页面增加请求。
 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import Pager from '@/components/Pager.vue'
import { useLibraryStore } from '@/stores/library'
import type { ImportTask } from '@/types'

const store = useLibraryStore()

const open = computed({
  get: () => store.importPanelOpen,
  set: (v: boolean) => {
    store.importPanelOpen = v
  },
})

const filter = computed({ get: () => store.importFilter, set: v => { store.importFilter = v } })
const page = computed({ get: () => store.importPage, set: v => { store.importPage = v } })
const pageSize = computed({ get: () => store.importPageSize, set: v => { store.importPageSize = v } })
const error = ref('')

const summary = computed(() => store.importSummary)
const activeCount = computed(() => summary.value?.active ?? 0)

const list = computed(() => store.importTasks)

const counts = computed(() => ({
  active: summary.value?.active ?? 0,
  queued: summary.value?.queued ?? 0,
  running: summary.value?.running ?? 0,
  done: summary.value?.done ?? 0,
  failed: summary.value?.failed ?? 0,
  total: summary.value?.total ?? 0,
}))

watch(filter, () => { page.value = 1 })
watch([filter, page, pageSize], () => { void refresh() })

function onPage(next: number): void {
  page.value = next
}

function onPageSize(size: number): void {
  pageSize.value = size
  page.value = 1
}

let refreshSeq = 0
let mounted = true
async function refresh(silent = false) {
  const seq = ++refreshSeq
  try {
    const result = await store.fetchImports(silent)
    if (result && mounted && seq === refreshSeq) error.value = ''
  } catch (e) {
    if (!silent && mounted && seq === refreshSeq) error.value = (e as Error).message || '读取失败'
  }
}

let timer: number | undefined
async function poll() {
  if (!mounted) return
  if (!document.hidden && (open.value || activeCount.value > 0)) await refresh(true)
  if (mounted) timer = window.setTimeout(() => void poll(), 2500)
}

const cancelling = ref<Record<string, boolean>>({})
async function cancelTask(t: ImportTask) {
  if (cancelling.value[t.id]) return
  cancelling.value = { ...cancelling.value, [t.id]: true }
  try {
    await store.cancelIngest(t.id)
    ElMessage.success('已取消排队中的解析')
    await refresh(true)
  } catch (e) {
    ElMessage.error((e as Error).message || '取消失败')
  } finally {
    cancelling.value = { ...cancelling.value, [t.id]: false }
  }
}
onMounted(() => {
  void refresh()
  timer = window.setTimeout(() => void poll(), 2500)
  window.addEventListener('keydown', onKeydown)
})
onUnmounted(() => {
  mounted = false
  refreshSeq++
  window.clearTimeout(timer)
  window.removeEventListener('keydown', onKeydown)
})

// 打开面板时按当前情况选好默认分组：有活儿在看进行中，没活儿看全部
watch(open, (v) => {
  if (!v) return
  filter.value = (summary.value?.active ?? 0) > 0 ? 'active' : 'all'
  void refresh()
})

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape' && open.value) open.value = false
}

async function retry(t: ImportTask) {
  try {
    await store.reanalyze(t.id)
    ElMessage.success('已重新排队')
    void refresh()
    void store.fetchFiles(true)
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

// ---------------- 格式化 ----------------

function fmtSize(n?: number | null) {
  if (!n) return '—'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

function fmtDur(ms?: number | null) {
  if (ms == null) return '—'
  const s = ms / 1000
  if (s < 1) return `${Math.max(1, Math.round(ms))} 毫秒`
  if (s < 60) return `${s.toFixed(1)} 秒`
  const m = Math.floor(s / 60)
  return `${m} 分 ${Math.round(s % 60)} 秒`
}

function fmtSpeed(cps?: number | null) {
  if (cps == null) return '—'
  if (cps >= 10000) return `${(cps / 10000).toFixed(1)} 万字/秒`
  return `${Math.round(cps).toLocaleString('zh-CN')} 字/秒`
}

function extLabel(t: ImportTask) {
  return (t.fileExt || '').replace('.', '').toUpperCase().slice(0, 4) || 'FILE'
}

function badgeClass(t: ImportTask) {
  if (t.status === 'running') return 'run'
  if (t.status === 'queued') return 'wait'
  if (t.status === 'failed') return 'bad'
  if (t.status === 'skipped') return 'skip'
  return 'ok'
}

/** 第二行：第几步 / 这步叫什么 */
function stepText(t: ImportTask) {
  if (t.status === 'queued') return '排队等待 worker 领取'
  if (t.status === 'done') return '四步全部完成'
  if (t.status === 'failed') return `中断于「${t.stepLabel}」`
  if (t.status === 'skipped') return '没有可分析的文字'
  return `第 ${t.stepIndex}/${t.stepTotal} 步 · ${t.stepLabel}`
}

/** 第三行：耗时 / 速度 / 排队位置 —— 不同状态给的指标不一样，避免糊成一团 */
function metricText(t: ImportTask) {
  if (t.status === 'queued') {
    const ahead = t.queueAhead > 0 ? `前面还有 ${t.queueAhead} 个` : '下一个就轮到它'
    return `已等 ${fmtDur(t.waitMs)} · ${ahead}`
  }
  if (t.status === 'running') {
    const parts = [`已用 ${fmtDur(t.elapsedMs)}`]
    parts.push(t.charsPerSec == null ? '速度计算中' : fmtSpeed(t.charsPerSec))
    if (t.etaSec != null && t.etaSec > 0) parts.push(`预计还需约 ${t.etaSec} 秒`)
    return parts.join(' · ')
  }
  if (t.status === 'failed') {
    return `已尝试 ${t.attempts || 1} 次 · 耗时 ${fmtDur(t.elapsedMs)}`
  }
  const parts = [`耗时 ${fmtDur(t.elapsedMs)}`]
  if (t.charsPerSec != null) parts.push(`平均 ${fmtSpeed(t.charsPerSec)}`)
  if (t.chars > 0) parts.push(`${t.chars.toLocaleString('zh-CN')} 字`)
  return parts.join(' · ')
}
</script>

<template>
  <div class="import-status">
    <button
      class="import-trigger"
      :class="{ busy: activeCount > 0 }"
      :aria-expanded="open"
      title="查看每个文件的导入状态、进度与速度"
      @click="open = !open"
    >
      <AppIcon name="activity" :size="16" />
      <span class="label">导入状态</span>
      <span v-if="activeCount > 0" class="pulse" aria-hidden="true" />
      <span v-if="activeCount > 0" class="cnt" :aria-label="`${activeCount} 个文件正在导入`">
        {{ activeCount }}
      </span>
    </button>

    <Teleport to="body">
      <div v-if="open" class="import-mask" @click.self="open = false">
        <aside class="import-panel" role="dialog" aria-modal="true" aria-label="文件导入状态">
          <header class="panel-head">
            <div>
              <h2>文件导入状态</h2>
              <p class="tiny muted">
                每 2.5 秒自动刷新 · 进度按「抽取 → 分析 → 向量 → 关联」四个阶段推进
              </p>
            </div>
            <button class="icon-btn sm" aria-label="关闭" @click="open = false">
              <AppIcon name="x" :size="14" />
            </button>
          </header>

          <div class="panel-body">
            <p v-if="error" class="panel-error">{{ error }}（稍后自动重试）</p>

            <!-- 汇总 -->
            <section v-if="summary" class="overview">
              <div class="ov-top">
                <div class="ov-progress">
                  <div class="ov-bar">
                    <span :style="{ width: `${summary.progress}%` }" :class="{ full: summary.progress === 100 }" />
                  </div>
                  <div class="ov-pct tabular">{{ summary.progress }}%</div>
                </div>
                <div class="ov-caption tiny muted">
                  整体进度（{{ summary.total }} 个文件，按阶段加权）
                </div>
              </div>

              <div class="ov-grid">
                <div class="ov-cell">
                  <div class="ov-num tabular">{{ counts.running }}</div>
                  <div class="ov-cap">处理中</div>
                </div>
                <div class="ov-cell">
                  <div class="ov-num tabular">{{ counts.queued }}</div>
                  <div class="ov-cap">排队中</div>
                </div>
                <div class="ov-cell">
                  <div class="ov-num tabular ok">{{ counts.done }}</div>
                  <div class="ov-cap">已完成</div>
                </div>
                <div class="ov-cell">
                  <div class="ov-num tabular" :class="{ bad: counts.failed > 0 }">{{ counts.failed }}</div>
                  <div class="ov-cap">失败</div>
                </div>
              </div>

              <div class="ov-foot tiny muted">
                <span v-if="summary.avgCharsPerSec != null">
                  近 30 次平均速度 <b>{{ fmtSpeed(summary.avgCharsPerSec) }}</b>
                </span>
                <span v-else>还没有完成记录，速度要跑完一个文件才能算</span>
                <span v-if="summary.avgLatencyMs != null"> · 平均耗时 <b>{{ fmtDur(summary.avgLatencyMs) }}</b></span>
              </div>

              <div v-if="summary.workerStalled" class="stall">
                <AppIcon name="alert" :size="15" />
                <div>
                  <b>任务在排队，但 {{ summary.oldestWaitSec }} 秒没有开始处理。</b>
                  后台 worker 可能没启动 —— 在 <code>backend/</code> 下执行
                  <code>python -m workers.ingest_worker</code> 即可开始消费队列。
                </div>
              </div>
            </section>

            <!-- 分组 -->
            <div class="tabs" role="tablist">
              <button
                :class="{ on: filter === 'active' }"
                role="tab"
                :aria-selected="filter === 'active'"
                @click="filter = 'active'"
              >
                进行中 {{ counts.active }}
              </button>
              <button
                :class="{ on: filter === 'failed' }"
                role="tab"
                :aria-selected="filter === 'failed'"
                @click="filter = 'failed'"
              >
                失败 {{ counts.failed }}
              </button>
              <button
                :class="{ on: filter === 'all' }"
                role="tab"
                :aria-selected="filter === 'all'"
                @click="filter = 'all'"
              >
                全部 {{ counts.total }}
              </button>
              <button class="refresh" :disabled="store.importsLoading" title="立即刷新" @click="refresh()">
                <AppIcon name="refresh" :size="14" />
              </button>
            </div>

            <!-- 列表 -->
            <div v-if="list.length" class="rows">
              <article v-for="t in list" :key="t.id" class="row" :class="badgeClass(t)">
                <div class="row-head">
                  <span class="ext">{{ extLabel(t) }}</span>
                  <span class="name" :title="t.fileName || t.title || ''">{{ t.title || t.fileName || '未命名' }}</span>
                  <span class="badge" :class="badgeClass(t)">
                    <span v-if="t.status === 'running'" class="dot" />
                    {{ t.stageLabel }}
                  </span>
                </div>

                <div class="row-step tiny muted">
                  {{ fmtSize(t.fileSize) }} · {{ stepText(t) }}
                </div>

                <div class="bar">
                  <span
                    :style="{ width: `${t.progress}%` }"
                    :class="badgeClass(t)"
                  />
                </div>

                <div class="row-metric tiny">
                  <span class="tabular">{{ t.progress }}%</span>
                  <span class="sep">·</span>
                  <span>{{ metricText(t) }}</span>
                  <button v-if="t.status === 'failed'" class="retry" @click="retry(t)">重试</button>
                  <button v-else-if="t.status === 'queued'" class="retry" :disabled="cancelling[t.id]" @click="cancelTask(t)">
                    {{ cancelling[t.id] ? '取消中…' : '取消' }}
                  </button>
                </div>

                <p v-if="t.parseError" class="row-err">{{ t.parseError }}</p>
              </article>
            </div>

            <Pager
              v-if="list.length"
              class="import-pager"
              :total="store.importTotal"
              :page="page"
              :page-size="pageSize"
              :page-sizes="[10, 20, 50]"
              unit="个文件"
              @update:page="onPage"
              @update:page-size="onPageSize"
            />

            <div v-else class="rows-empty">
              <AppIcon name="check" :size="18" />
              <div>
                <b v-if="filter === 'active'">没有正在导入的文件</b>
                <b v-else-if="filter === 'failed'">没有失败的文件</b>
                <b v-else>还没有上传过文件</b>
                <p class="tiny muted">
                  {{ filter === 'active' ? '上传文件后会在这里显示每一步的进度和速度。' : '换个分组看看。' }}
                </p>
              </div>
            </div>
          </div>
        </aside>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
/* ---------------- 顶栏按钮 ---------------- */
.import-trigger {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 7px 11px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--ink-2);
  font-size: 12.5px;
  transition: border-color 0.12s, color 0.12s, background 0.12s;
}
.import-trigger:hover {
  border-color: var(--green);
  color: var(--green);
}
.import-trigger.busy {
  border-color: var(--green);
  color: var(--green);
  background: var(--green-soft);
}
.pulse {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--green);
  animation: pulse 1.4s ease-in-out infinite;
}
@keyframes pulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.35;
    transform: scale(0.75);
  }
}
.cnt {
  font-variant-numeric: tabular-nums;
  font-size: 11px;
  padding: 0 5px;
  border-radius: 20px;
  background: var(--green);
  color: #fff;
  line-height: 16px;
}

/* ---------------- 遮罩与面板 ---------------- */
.import-mask {
  position: fixed;
  inset: 0;
  z-index: 1200;
  background: rgba(20, 30, 24, 0.28);
  animation: fade 0.16s ease-out;
}
@keyframes fade {
  from {
    opacity: 0;
  }
}
.import-panel {
  position: absolute;
  top: 0;
  right: 0;
  bottom: 0;
  width: min(540px, 100vw);
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border-left: 1px solid var(--line);
  box-shadow: var(--shadow-lg);
  animation: slide 0.2s cubic-bezier(0.22, 0.61, 0.36, 1);
}
@keyframes slide {
  from {
    transform: translateX(24px);
    opacity: 0.6;
  }
}

.panel-head {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 16px 18px 12px;
  border-bottom: 1px solid var(--line);
}
.panel-head h2 {
  margin: 0;
  font-size: 15px;
  letter-spacing: 0.2px;
}
.panel-head p {
  margin: 3px 0 0;
}
.panel-head .icon-btn {
  margin-left: auto;
}

.panel-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px 18px 28px;
}
.panel-error {
  margin: 0 0 10px;
  padding: 8px 10px;
  border-radius: var(--r-sm);
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 12px;
}

/* ---------------- 汇总 ---------------- */
.overview {
  padding: 13px 14px;
  border: 1px solid var(--line);
  border-radius: var(--r);
  background: var(--surface-2);
}
.ov-top {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.ov-progress {
  display: flex;
  align-items: center;
  gap: 10px;
}
.ov-bar {
  flex: 1;
  height: 8px;
  border-radius: 99px;
  background: var(--line);
  overflow: hidden;
}
.ov-bar span {
  display: block;
  height: 100%;
  border-radius: 99px;
  background: linear-gradient(90deg, var(--green), var(--green-2));
  transition: width 0.4s ease;
}
.ov-bar span.full {
  background: var(--green);
}
.ov-pct {
  font-size: 13px;
  font-weight: 600;
  color: var(--green);
  min-width: 38px;
  text-align: right;
}
.ov-caption {
  margin-left: 1px;
}

.ov-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
  margin-top: 12px;
}
.ov-cell {
  padding: 7px 9px;
  border-radius: var(--r-sm);
  background: var(--surface);
  border: 1px solid var(--line);
}
.ov-num {
  font-size: 17px;
  font-weight: 600;
  line-height: 1.15;
}
.ov-num.ok {
  color: var(--green);
}
.ov-num.bad {
  color: var(--danger);
}
.ov-cap {
  font-size: 10.5px;
  color: var(--muted);
  margin-top: 1px;
}
.ov-foot {
  margin-top: 10px;
}
.ov-foot b {
  color: var(--ink-2);
  font-weight: 600;
}

.stall {
  display: flex;
  gap: 8px;
  margin-top: 11px;
  padding: 9px 10px;
  border-radius: var(--r-sm);
  background: var(--warn-soft);
  color: var(--warn);
  font-size: 11.5px;
  line-height: 1.55;
}
.stall code {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
  padding: 0 4px;
  border-radius: 4px;
  background: rgba(0, 0, 0, 0.06);
}

/* ---------------- 分组 ---------------- */
.tabs {
  display: flex;
  align-items: center;
  gap: 4px;
  margin: 14px 0 10px;
}
.tabs button {
  border: 1px solid transparent;
  background: none;
  color: var(--muted);
  font-size: 12px;
  padding: 4px 9px;
  border-radius: 20px;
  font-variant-numeric: tabular-nums;
}
.tabs button:hover {
  background: var(--surface-2);
  color: var(--ink-2);
}
.tabs button.on {
  background: var(--green-soft);
  color: var(--green);
  border-color: var(--green);
  font-weight: 600;
}
.tabs .refresh {
  margin-left: auto;
  display: grid;
  place-items: center;
  padding: 5px;
  border-radius: 7px;
  color: var(--muted);
}
.tabs .refresh:hover {
  background: var(--surface-2);
  color: var(--green);
}

/* ---------------- 行 ---------------- */
.rows {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.import-pager {
  margin-top: 8px;
  border-top: 1px dashed var(--line);
}
.row {
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
}
.row.run {
  border-color: var(--green);
  background: linear-gradient(0deg, var(--green-soft), var(--surface) 60%);
}
.row.bad {
  border-color: var(--danger);
}
.row-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.ext {
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0.4px;
  color: var(--muted);
  border: 1px solid var(--line);
  border-radius: 4px;
  padding: 1px 4px;
  background: var(--surface-2);
}
.name {
  flex: 1;
  min-width: 0;
  font-size: 12.5px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 10.5px;
  padding: 2px 7px;
  border-radius: 20px;
  background: var(--surface-2);
  color: var(--muted);
  white-space: nowrap;
}
.badge.run {
  background: var(--green-soft);
  color: var(--green);
}
.badge.wait {
  background: var(--gold-soft);
  color: var(--gold-ink);
}
.badge.bad {
  background: var(--danger-soft);
  color: var(--danger);
}
.badge.skip {
  background: var(--surface-2);
  color: var(--muted);
}
.badge .dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
  animation: pulse 1.4s ease-in-out infinite;
}

.row-step {
  margin-top: 4px;
}
.bar {
  margin-top: 7px;
  height: 5px;
  border-radius: 99px;
  background: var(--line);
  overflow: hidden;
}
.bar span {
  display: block;
  height: 100%;
  border-radius: 99px;
  background: var(--line-2);
  transition: width 0.4s ease;
}
.bar span.run {
  background: linear-gradient(90deg, var(--green), var(--green-2));
}
.bar span.ok {
  background: var(--green);
}
.bar span.bad {
  background: var(--danger);
}
.bar span.wait {
  background: var(--gold);
}
.row-metric {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-top: 6px;
  color: var(--ink-2);
  flex-wrap: wrap;
}
.row-metric .sep {
  color: var(--line-2);
}
.retry {
  margin-left: auto;
  border: 1px solid var(--danger);
  color: var(--danger);
  background: none;
  font-size: 10.5px;
  padding: 2px 8px;
  border-radius: 20px;
}
.retry:hover {
  background: var(--danger-soft);
}
.row-err {
  margin: 6px 0 0;
  font-size: 11px;
  line-height: 1.5;
  color: var(--danger);
  background: var(--danger-soft);
  border-radius: 6px;
  padding: 5px 7px;
  word-break: break-all;
}

.rows-empty {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  padding: 22px 14px;
  border: 1px dashed var(--line-2);
  border-radius: var(--r);
  color: var(--muted);
}
.rows-empty b {
  font-size: 12.5px;
  color: var(--ink-2);
  font-weight: 600;
}
.rows-empty p {
  margin: 3px 0 0;
}

.tabular {
  font-variant-numeric: tabular-nums;
}

@media (max-width: 860px) {
  /* 手机上顶栏只容得下一个方形图标按钮，文字与呼吸点让位给角标数字 */
  .import-trigger {
    position: relative;
    width: 38px;
    height: 38px;
    padding: 0;
    justify-content: center;
    gap: 0;
    flex-shrink: 0;
  }
  .import-trigger .label,
  .pulse {
    display: none;
  }
  .cnt {
    position: absolute;
    top: -5px;
    right: -5px;
    min-width: 16px;
    height: 16px;
    line-height: 16px;
    padding: 0 4px;
    font-size: 10px;
    border: 2px solid var(--bg);
  }

  /* 抽屉面板吃满屏宽，底部避开安全区 */
  .import-panel {
    width: 100%;
  }
  .panel-head {
    padding: calc(14px + env(safe-area-inset-top, 0px)) 14px 10px;
  }
  .panel-body {
    padding: 12px 14px calc(24px + env(safe-area-inset-bottom, 0px));
  }
}

@media (max-width: 620px) {
  /* 四列数字在窄屏挤成一团，改成两列 */
  .ov-grid {
    grid-template-columns: repeat(2, 1fr);
  }
  .panel-head h2 {
    font-size: 14.5px;
  }
  .row-head {
    align-items: flex-start;
  }
  .badge {
    flex-shrink: 0;
  }
}
</style>
