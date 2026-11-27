<template>
  <Teleport to="body" :disabled="!fs">
  <div class="vwr" :class="{ 'vwr-fs': fs }">
    <div v-if="fs" class="vwr-bar">
      <span class="vwr-note">思维导图 · 大纲视图</span>
      <span class="vwr-spacer" />
      <button class="btn sm" @click="expandAll">全部展开</button>
      <button class="btn sm" @click="collapseAll">收起到二级</button>
      <button class="btn sm" @click="setFs(false)">退出全屏</button>
    </div>

    <div class="vwr-tip" v-if="state === 'loading'">正在解析思维导图…</div>
    <div class="vwr-tip" v-else-if="state === 'error'">{{ errorMessage }}</div>

    <template v-else>
      <div v-if="sheets.length > 1" class="mind-tabs">
        <button
          v-for="(s, i) in sheets"
          :key="i"
          class="sheet-tab"
          :class="{ on: i === activeSheet }"
          @click="switchSheet(i)"
        >
          {{ s.title || `画布 ${i + 1}` }}
        </button>
      </div>

      <div class="vwr-body mind-body">
        <div class="vwr-meta">
          共 {{ nodeCount }} 个主题。手机屏幕装不下整个导图，这里按层级显示大纲，
          点左侧箭头可展开/收起；需要原始版式请下载文件。
        </div>
        <ul class="mind-list">
          <li
            v-for="row in visibleRows"
            :key="row.id"
            class="mind-row"
            :style="{ paddingLeft: row.depth * 16 + 6 + 'px' }"
          >
            <button
              v-if="row.hasChildren"
              class="mind-toggle"
              :aria-label="row.collapsed ? '展开' : '收起'"
              @click="toggleNode(row.id)"
            >
              {{ row.collapsed ? '▸' : '▾' }}
            </button>
            <span v-else class="mind-dot">·</span>
            <span class="mind-text" :class="`d${Math.min(row.depth, 3)}`">{{ row.text }}</span>
            <span v-if="row.hasChildren" class="mind-count">{{ row.childCount }}</span>
          </li>
        </ul>
      </div>
    </template>
  </div>
  </Teleport>
</template>

<script setup lang="ts">
/**
 * 思维导图预览（.xmind / .mm）。
 *
 * 手机屏幕放不下完整导图，这里把结构解析成「可折叠大纲」：
 * - XMind（Zen/2021+）：zip 里的 content.json
 * - XMind 8：zip 里的 content.xml
 * - FreeMind：.mm 的 XML
 * 需要看原始版式就下载文件用 XMind 打开。
 */
import { computed, onUnmounted, ref, watch } from 'vue'
import JSZip from 'jszip'
import { fetchBytes } from '@/api/client'
import { useFullscreen } from '@/native/fullscreen'

interface MindNode {
  id: string
  text: string
  children: MindNode[]
}
interface Sheet {
  title: string
  root: MindNode
}

const props = defineProps<{ fileId: string; fileName?: string }>()
const { fs, setFs, toggle } = useFullscreen()

const state = ref<'loading' | 'ready' | 'error'>('loading')
const errorMessage = ref('')
const sheets = ref<Sheet[]>([])
const activeSheet = ref(0)
const collapsed = ref<Set<string>>(new Set())

let seq = 0
let loadVersion = 0

const nodeCount = computed(() => {
  const s = sheets.value[activeSheet.value]
  if (!s) return 0
  let n = 0
  const walk = (node: MindNode) => {
    n += 1
    node.children.forEach(walk)
  }
  walk(s.root)
  return n
})

interface Row {
  id: string
  depth: number
  text: string
  hasChildren: boolean
  childCount: number
  collapsed: boolean
}

const visibleRows = computed<Row[]>(() => {
  const s = sheets.value[activeSheet.value]
  if (!s) return []
  const out: Row[] = []
  const walk = (node: MindNode, depth: number) => {
    const hasChildren = node.children.length > 0
    const isCollapsed = collapsed.value.has(node.id)
    out.push({
      id: node.id,
      depth,
      text: node.text,
      hasChildren,
      childCount: node.children.length,
      collapsed: isCollapsed,
    })
    if (hasChildren && !isCollapsed) node.children.forEach((c) => walk(c, depth + 1))
  }
  walk(s.root, 0)
  return out
})

function toggleNode(id: string): void {
  const next = new Set(collapsed.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  collapsed.value = next
}

function expandAll(): void {
  collapsed.value = new Set()
}

function collapseAll(): void {
  const s = sheets.value[activeSheet.value]
  if (!s) return
  const next = new Set<string>()
  const walk = (node: MindNode, depth: number) => {
    if (depth >= 2 && node.children.length) next.add(node.id)
    node.children.forEach((c) => walk(c, depth + 1))
  }
  walk(s.root, 0)
  collapsed.value = next
}

function switchSheet(i: number): void {
  activeSheet.value = i
  collapsed.value = new Set()
}

// ---------- 解析 ----------

function nextId(): string {
  seq += 1
  return `n${seq}`
}

function fromXmindJson(raw: unknown): Sheet[] {
  const list = Array.isArray(raw) ? raw : [raw]
  const out: Sheet[] = []
  for (const sheetRaw of list) {
    const sheet = sheetRaw as Record<string, unknown>
    const root = sheet?.rootTopic as Record<string, unknown> | undefined
    if (!root) continue
    const build = (topic: Record<string, unknown>): MindNode => {
      const children = topic?.children as Record<string, unknown> | undefined
      const attached = (children?.attached as Record<string, unknown>[]) || []
      const detached = (children?.detached as Record<string, unknown>[]) || []
      return {
        id: String(topic.id ?? nextId()),
        text: String(topic.title ?? topic.text ?? '（无标题）'),
        children: [...attached, ...detached].map(build),
      }
    }
    out.push({ title: String(sheet.title ?? ''), root: build(root) })
  }
  return out
}

function fromXmindXml(xml: string): Sheet[] {
  const doc = new DOMParser().parseFromString(xml, 'application/xml')
  const sheetEls = Array.from(doc.getElementsByTagName('sheet'))
  const out: Sheet[] = []
  for (const sheetEl of sheetEls) {
    const rootTopic = sheetEl.getElementsByTagName('topic')[0]
    if (!rootTopic) continue
    const build = (topic: Element): MindNode => {
      const titleEl = topic.getElementsByTagName('title')[0]
      const children: MindNode[] = []
      const topicsEls = topic.children
      for (let i = 0; i < topicsEls.length; i++) {
        const el = topicsEls[i]
        if (el.tagName === 'children') {
          const sub = el.getElementsByTagName('topic')
          for (let j = 0; j < sub.length; j++) {
            // 只取直接子主题：跳过更深层（它们会在递归里处理）
            if (sub[j].parentElement?.parentElement === el) children.push(build(sub[j]))
          }
        }
      }
      const title = titleEl?.textContent?.trim() || topic.getAttribute('id') || '（无标题）'
      return { id: String(topic.getAttribute('id') ?? nextId()), text: title, children }
    }
    const titleEl = sheetEl.getElementsByTagName('title')[0]
    out.push({ title: titleEl?.textContent?.trim() || '', root: build(rootTopic) })
  }
  return out
}

function fromFreemind(xml: string): Sheet[] {
  const doc = new DOMParser().parseFromString(xml, 'application/xml')
  const rootNode = doc.getElementsByTagName('node')[0]
  if (!rootNode) return []
  const build = (el: Element): MindNode => {
    const kids: MindNode[] = []
    for (let i = 0; i < el.children.length; i++) {
      const child = el.children[i]
      if (child.tagName === 'node') kids.push(build(child))
    }
    return {
      id: String(el.getAttribute('ID') ?? nextId()),
      text: el.getAttribute('TEXT')?.trim() || '（无标题）',
      children: kids,
    }
  }
  return [{ title: '', root: build(rootNode) }]
}

async function load(): Promise<void> {
  const version = ++loadVersion
  state.value = 'loading'
  sheets.value = []
  collapsed.value = new Set()
  activeSheet.value = 0
  seq = 0
  const name = (props.fileName || '').toLowerCase()
  try {
    const bytes = await fetchBytes(`/items/${props.fileId}/file`)
    if (version !== loadVersion) return

    if (name.endsWith('.mm')) {
      const text = new TextDecoder('utf-8').decode(bytes)
      sheets.value = fromFreemind(text)
    } else {
      const zip = await JSZip.loadAsync(bytes)
      if (version !== loadVersion) return
      const contentJson = zip.file('content.json')
      const contentXml = zip.file('content.xml')
      if (contentJson) {
        const content = await contentJson.async('string')
        if (version !== loadVersion) return
        sheets.value = fromXmindJson(JSON.parse(content))
      } else if (contentXml) {
        const content = await contentXml.async('string')
        if (version !== loadVersion) return
        sheets.value = fromXmindXml(content)
      } else {
        throw new Error('这个文件不像 XMind 导图')
      }
    }

    if (!sheets.value.length) throw new Error('没有解析到导图内容')
    state.value = 'ready'
    collapseAll()
  } catch (e) {
    if (version !== loadVersion) return
    state.value = 'error'
    errorMessage.value = `思维导图解析失败：${(e as Error)?.message || '格式不支持'}，可下载后用 XMind 打开`
  }
}

watch(() => props.fileId, () => void load())
void load()
onUnmounted(() => {
  loadVersion += 1
  sheets.value = []
})

defineExpose({ toggleFullscreen: toggle })
</script>

<style scoped>
.mind-tabs {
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
.mind-body {
  padding: 10px 12px 24px;
  background: var(--surface);
}
.mind-list {
  list-style: none;
  margin: 6px 0 0;
  padding: 0;
}
.mind-row {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding-top: 3px;
  padding-bottom: 3px;
  border-bottom: 1px dashed rgba(0, 0, 0, 0.05);
}
.mind-toggle,
.mind-dot {
  flex: 0 0 18px;
  width: 18px;
  border: none;
  background: transparent;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
  cursor: pointer;
  padding: 0;
}
.mind-dot {
  text-align: center;
}
.mind-text {
  flex: 1;
  font-size: 14px;
  line-height: 1.6;
  color: var(--ink);
  word-break: break-word;
}
.mind-text.d0 {
  font-weight: 700;
  font-size: 16px;
}
.mind-text.d1 {
  font-weight: 600;
}
.mind-text.d2 {
  color: var(--ink-2);
}
.mind-text.d3 {
  color: var(--muted);
}
.mind-count {
  flex: 0 0 auto;
  font-size: 11px;
  color: var(--muted);
  background: rgba(0, 0, 0, 0.05);
  border-radius: 999px;
  padding: 0 6px;
  line-height: 16px;
  margin-top: 3px;
}
</style>
