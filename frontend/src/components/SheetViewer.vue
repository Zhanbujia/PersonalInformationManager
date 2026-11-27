<template>
  <Teleport to="body" :disabled="!fs">
  <div class="vwr" :class="{ 'vwr-fs': fs }">
    <div v-if="fs" class="vwr-bar">
      <span class="vwr-note">{{ sheetNames[active] || '表格' }}</span>
      <span class="vwr-spacer" />
      <button class="btn sm" @click="setFs(false)">退出全屏</button>
    </div>

    <div class="vwr-tip" v-if="state === 'loading'">正在解析表格…</div>
    <div class="vwr-tip" v-else-if="state === 'error'">{{ errorMessage }}</div>

    <template v-else>
      <div v-if="sheetNames.length > 1" class="sheet-tabs">
        <button
          v-for="(name, i) in sheetNames"
          :key="name"
          class="sheet-tab"
          :class="{ on: i === active }"
          @click="selectSheet(i)"
        >
          {{ name }}
        </button>
      </div>

      <div class="vwr-body">
        <table class="sheet-table">
          <thead>
            <tr>
              <th class="row-no" />
              <th v-for="(h, i) in headerRow" :key="i" :class="{ num: isNumCol(i) }">{{ h }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, r) in bodyRows" :key="r">
              <td class="row-no">{{ r + 2 }}</td>
              <td v-for="(cell, c) in row" :key="c" :class="{ num: isNumCol(c) }">{{ cell }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="truncated" class="vwr-meta">
          表格较大，只显示前 {{ bodyRows.length }} 行 / {{ headerRow.length }} 列，完整内容请下载查看。
        </p>
      </div>
    </template>
  </div>
  </Teleport>
</template>

<script setup lang="ts">
/**
 * Excel / CSV 预览：SheetJS 解析后自己渲染成 HTML 表格。
 *
 * 只显示前 400 行 × 60 列 —— 手机屏幕再大也翻不完，超大表全量渲染会把
 * WebView 卡死；超出部分给提示，需要完整数据就下载。
 */
import { computed, onUnmounted, ref, watch } from 'vue'
import * as XLSX from 'xlsx'
import { fetchBytes } from '@/api/client'
import { useFullscreen } from '@/native/fullscreen'

const props = defineProps<{ fileId: string; fileName?: string }>()
const { fs, setFs, toggle } = useFullscreen()

const MAX_ROWS = 400
const MAX_COLS = 60

const state = ref<'loading' | 'ready' | 'error'>('loading')
const errorMessage = ref('')
const sheetNames = ref<string[]>([])
const active = ref(0)
const rows = ref<string[][]>([])
const truncated = ref(false)
let workbook: XLSX.WorkBook | null = null
let loadVersion = 0

const headerRow = computed(() => rows.value[0] ?? [])
const bodyRows = computed(() => rows.value.slice(1))

function isNumCol(idx: number): boolean {
  // 前 20 行里有 8 成是数字，就当数值列右对齐
  const sample = bodyRows.value.slice(0, 20).map((r) => r[idx]).filter((v) => v !== '')
  if (!sample.length) return false
  const numeric = sample.filter((v) => /^-?[\d,]+(\.\d+)?%?$/.test(String(v).trim())).length
  return numeric / sample.length >= 0.8
}

function loadSheet(index: number): void {
  if (!workbook) return
  const name = sheetNames.value[index]
  const ws = workbook.Sheets[name]
  if (!ws) {
    rows.value = []
    return
  }
  const ref = ws['!ref']
  let range = ref ? XLSX.utils.decode_range(ref) : { s: { r: 0, c: 0 }, e: { r: 0, c: 0 } }
  truncated.value = range.e.r - range.s.r + 1 > MAX_ROWS || range.e.c - range.s.c + 1 > MAX_COLS
  range = {
    s: range.s,
    e: {
      r: Math.min(range.e.r, range.s.r + MAX_ROWS),
      c: Math.min(range.e.c, range.s.c + MAX_COLS - 1),
    },
  }
  const matrix = XLSX.utils.sheet_to_json<string[]>(ws, {
    header: 1,
    blankrows: false,
    raw: false,
    defval: '',
    range,
  })
  rows.value = matrix.map((r) => r.map((c) => String(c ?? '')))
  active.value = index
}

function selectSheet(i: number): void {
  loadSheet(i)
}

async function load(): Promise<void> {
  const version = ++loadVersion
  state.value = 'loading'
  rows.value = []
  try {
    const bytes = await fetchBytes(`/items/${props.fileId}/file`)
    if (version !== loadVersion) return
    workbook = XLSX.read(bytes, { type: 'array', cellDates: true })
    sheetNames.value = workbook.SheetNames
    if (!sheetNames.value.length) throw new Error('工作簿里没有工作表')
    loadSheet(0)
    state.value = 'ready'
  } catch (e) {
    if (version !== loadVersion) return
    state.value = 'error'
    errorMessage.value = `表格解析失败：${(e as Error)?.message || '文件可能已损坏'}，可下载后查看`
  }
}

watch(() => props.fileId, () => void load())
void load()
onUnmounted(() => {
  loadVersion += 1
  workbook = null
  rows.value = []
})

defineExpose({ toggleFullscreen: toggle })
</script>

<style scoped>
.sheet-tabs {
  flex-shrink: 0;
  display: flex;
  gap: 6px;
  padding: 8px 10px;
  overflow-x: auto;
  border-bottom: 1px solid var(--line);
  background: var(--surface);
}
.sheet-tab {
  flex: 0 0 auto;
  font-size: 12.5px;
  padding: 4px 12px;
  border-radius: 999px;
  border: 1px solid var(--line-2);
  background: transparent;
  color: var(--ink-2);
  cursor: pointer;
}
.sheet-tab.on {
  background: var(--accent, #2f6b4f);
  border-color: var(--accent, #2f6b4f);
  color: #fff;
}
.sheet-table {
  border-collapse: collapse;
  font-size: 12.5px;
  white-space: nowrap;
  min-width: 100%;
}
.sheet-table th,
.sheet-table td {
  border: 1px solid var(--line);
  padding: 5px 8px;
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sheet-table thead th {
  position: sticky;
  top: 0;
  z-index: 2;
  background: var(--surface-2);
  font-weight: 600;
  text-align: left;
}
.sheet-table tbody tr:nth-child(even) td {
  background: rgba(0, 0, 0, 0.015);
}
.sheet-table .row-no {
  position: sticky;
  left: 0;
  z-index: 1;
  background: var(--surface-2);
  color: var(--muted);
  text-align: right;
  font-size: 11px;
  min-width: 34px;
}
.sheet-table thead .row-no {
  z-index: 3;
}
.sheet-table .num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
</style>
