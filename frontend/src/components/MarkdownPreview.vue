<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import MarkdownIt from 'markdown-it'
import AppIcon from '@/components/AppIcon.vue'

interface TocHeading {
  level: number
  text: string
  id: string
}

const props = withDefaults(
  defineProps<{
    source: string
    /** 资料库右侧窄预览：目录改成内容上方的折叠块 */
    compact?: boolean
  }>(),
  { compact: false },
)

const md = new MarkdownIt({
  html: false,
  linkify: true,
  breaks: true,
  typographer: true,
})

const slugify = (text: string, index: number): string => {
  const base = text
    .trim()
    .toLowerCase()
    .replace(/\s+/g, '-')
    .replace(/[^\p{L}\p{N}\-_]+/gu, '')
    .replace(/^-+|-+$/g, '')
  return base || `section-${index + 1}`
}

// 标题 id 和目录在同一次渲染里生成，避免 DOM 里的 id 与侧栏对不上。
md.core.ruler.push('mdv_collect_headings', (state: any) => {
  const used = new Map<string, number>()
  const headings: TocHeading[] = []
  for (let i = 0; i < state.tokens.length; i++) {
    const token = state.tokens[i]
    if (token.type !== 'heading_open') continue
    const inline = state.tokens[i + 1]
    const text = String(inline?.content || '').trim() || '未命名章节'
    const level = Number(String(token.tag).slice(1)) || 1
    const base = slugify(text, headings.length)
    const count = (used.get(base) || 0) + 1
    used.set(base, count)
    const id = count === 1 ? base : `${base}-${count}`
    token.attrSet('id', id)
    token.attrJoin('class', 'mdv-heading')
    headings.push({ level, text, id })
  }
  state.env.headings = headings
})

const defaultLinkOpen = md.renderer.rules.link_open
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  const href = tokens[idx].attrGet('href') || ''
  if (/^https?:\/\//i.test(href)) {
    tokens[idx].attrSet('target', '_blank')
    tokens[idx].attrSet('rel', 'noopener noreferrer')
  }
  return defaultLinkOpen
    ? defaultLinkOpen(tokens, idx, options, env, self)
    : self.renderToken(tokens, idx, options)
}

// 代码块带语言名和复制按钮；按钮内容放 data-code，点击时再解出来。
md.renderer.rules.fence = (tokens, idx) => {
  const token = tokens[idx]
  const lang = (token.info || '').trim().split(/\s+/)[0] || 'text'
  const safeLang = lang.replace(/[^\w-]/g, '')
  const code = md.utils.escapeHtml(token.content)
  return `<div class="mdv-code"><div class="mdv-code-head"><span>${md.utils.escapeHtml(lang)}</span><button type="button" class="mdv-copy" data-code="${encodeURIComponent(token.content)}">复制</button></div><pre><code class="language-${safeLang}">${code}</code></pre></div>`
}

const renderResult = computed(() => {
  const env: { headings?: TocHeading[] } = {}
  const html = md.render(props.source || '', env)
  return { html, headings: env.headings || [] }
})
const rendered = computed(() => renderResult.value.html)
const toc = computed(() => renderResult.value.headings)

const contentEl = ref<HTMLElement | null>(null)
const outlineNavEl = ref<HTMLElement | null>(null)
const outlineOpen = ref(!props.compact)
const activeId = ref('')
const fontSize = ref(props.compact ? 13 : 15)
const searchOpen = ref(false)
const query = ref('')
const hits = ref<HTMLElement[]>([])
const hitIndex = ref(-1)
const copiedAll = ref(false)

const plainText = computed(() =>
  props.source
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`[^`]*`/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[#>*_~|[\]()]/g, ' ')
    .replace(/\s+/g, ' '),
)
const charCount = computed(() => plainText.value.replace(/\s/g, '').length)
const readingMinutes = computed(() => Math.max(1, Math.round(charCount.value / 400)))

let scrollRoot: HTMLElement | null = null
let scrollHandler: (() => void) | null = null
let searchTimer = 0

function findScrollRoot(): HTMLElement | null {
  return (contentEl.value?.closest('.reader-body, .preview-body') as HTMLElement | null) ?? null
}

function headingEl(id: string): HTMLElement | null {
  return (contentEl.value?.querySelector(`#${CSS.escape(id)}`) as HTMLElement | null) ?? null
}

function onScroll(): void {
  const root = scrollRoot
  if (!root || !contentEl.value) return
  const top = root.getBoundingClientRect().top + 82
  let current = toc.value[0]?.id || ''
  for (const h of toc.value) {
    const el = headingEl(h.id)
    if (el && el.getBoundingClientRect().top <= top) current = h.id
  }
  if (current !== activeId.value) activeId.value = current
}

function bindScroll(): void {
  if (!contentEl.value) return
  if (scrollRoot && scrollHandler) scrollRoot.removeEventListener('scroll', scrollHandler)
  scrollRoot = findScrollRoot()
  scrollHandler = onScroll
  if (scrollRoot) scrollRoot.addEventListener('scroll', scrollHandler, { passive: true })
  onScroll()
}

function unbindScroll(): void {
  if (scrollRoot && scrollHandler) scrollRoot.removeEventListener('scroll', scrollHandler)
  scrollRoot = null
  scrollHandler = null
}

function scrollToHeading(id: string): void {
  const el = headingEl(id)
  if (!el) return
  el.scrollIntoView({ behavior: 'smooth', block: 'start' })
  activeId.value = id
  if (props.compact) outlineOpen.value = false
}

function ensureActiveVisible(): void {
  const nav = outlineNavEl.value
  if (!nav) return
  const active = nav.querySelector('.mdv-outline-link.on') as HTMLElement | null
  if (!active) return
  const nr = nav.getBoundingClientRect()
  const ar = active.getBoundingClientRect()
  if (ar.top < nr.top) nav.scrollTop -= nr.top - ar.top + 4
  else if (ar.bottom > nr.bottom) nav.scrollTop += ar.bottom - nr.bottom + 4
}

function changeFont(delta: number): void {
  fontSize.value = Math.min(19, Math.max(13, fontSize.value + delta))
}

function copyText(text: string): void {
  if (navigator.clipboard?.writeText) {
    void navigator.clipboard.writeText(text)
    return
  }
  const ta = document.createElement('textarea')
  ta.value = text
  document.body.appendChild(ta)
  ta.select()
  document.execCommand('copy')
  ta.remove()
}

async function copyAll(): Promise<void> {
  copyText(props.source || '')
  copiedAll.value = true
  window.setTimeout(() => (copiedAll.value = false), 1400)
}

function onContentClick(event: MouseEvent): void {
  const target = event.target as HTMLElement | null
  const copy = target?.closest('.mdv-copy') as HTMLButtonElement | null
  if (!copy) return
  copyText(decodeURIComponent(copy.dataset.code || ''))
  const old = copy.textContent
  copy.textContent = '已复制'
  window.setTimeout(() => (copy.textContent = old || '复制'), 1200)
}

function printDoc(): void {
  const body = contentEl.value?.innerHTML || ''
  const win = window.open('', '_blank')
  if (!win) return
  win.document.write(`<!doctype html><meta charset="utf-8"><title>打印文档</title>
<style>
  body{font:15px/1.85 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;color:#1e293b;max-width:860px;margin:32px auto;padding:0 24px}
  h1,h2,h3,h4{line-height:1.35;margin:1.2em 0 .5em}h1{font-size:26px}h2{font-size:21px;border-bottom:1px solid #e2e8f0;padding-bottom:.25em}h3{font-size:17px}
  p{margin:.7em 0}blockquote{border-left:3px solid #cbd5e1;margin:.8em 0;padding:.2em 1em;color:#475569}
  table{border-collapse:collapse;width:100%;font-size:13px}th,td{border:1px solid #cbd5e1;padding:6px 8px;text-align:left}
  pre{background:#f1f5f9;padding:12px;border-radius:8px;overflow:auto;white-space:pre-wrap}code{font-family:ui-monospace,Consolas,monospace}
  .mdv-copy,.mdv-code-head{display:none}img{max-width:100%}
</style><body>${body}</body>`)
  win.document.close()
  win.focus()
  window.setTimeout(() => win.print(), 300)
}

function clearMarks(): void {
  contentEl.value?.querySelectorAll('mark.mdv-hit').forEach((mark) => {
    const parent = mark.parentNode
    if (!parent) return
    while (mark.firstChild) parent.insertBefore(mark.firstChild, mark)
    mark.remove()
  })
  hits.value = []
  hitIndex.value = -1
}

function applySearch(): void {
  clearMarks()
  const q = query.value.trim()
  if (!q || !contentEl.value) return
  const ql = q.toLowerCase()
  const walker = document.createTreeWalker(contentEl.value, NodeFilter.SHOW_TEXT)
  const nodes: Text[] = []
  while (walker.nextNode()) {
    const node = walker.currentNode as Text
    if (node.nodeValue && node.nodeValue.toLowerCase().includes(ql)) nodes.push(node)
  }
  const found: HTMLElement[] = []
  for (const node of nodes) {
    const value = node.nodeValue || ''
    const lower = value.toLowerCase()
    let from = 0
    let at = lower.indexOf(ql)
    if (at < 0) continue
    const frag = document.createDocumentFragment()
    while (at >= 0) {
      frag.appendChild(document.createTextNode(value.slice(from, at)))
      const mark = document.createElement('mark')
      mark.className = 'mdv-hit'
      mark.textContent = value.slice(at, at + q.length)
      frag.appendChild(mark)
      found.push(mark)
      from = at + q.length
      at = lower.indexOf(ql, from)
    }
    frag.appendChild(document.createTextNode(value.slice(from)))
    node.parentNode?.replaceChild(frag, node)
  }
  hits.value = found
  if (found.length) {
    hitIndex.value = 0
    found[0].classList.add('mdv-hit-current')
    found[0].scrollIntoView({ behavior: 'smooth', block: 'center' })
  }
}

function nextHit(delta: number): void {
  if (!hits.value.length) return
  hits.value[hitIndex.value]?.classList.remove('mdv-hit-current')
  hitIndex.value = (hitIndex.value + delta + hits.value.length) % hits.value.length
  const el = hits.value[hitIndex.value]
  el.classList.add('mdv-hit-current')
  el.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

function onSearchInput(): void {
  window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => void nextTick(applySearch), 220)
}

function toggleSearch(): void {
  searchOpen.value = !searchOpen.value
  if (!searchOpen.value) {
    query.value = ''
    clearMarks()
  } else {
    void nextTick(() => {
      const root = contentEl.value?.closest('.mdv')
      root?.querySelector<HTMLInputElement>('.mdv-search-input')?.focus()
    })
  }
}

watch(activeId, () => {
  void nextTick(ensureActiveVisible)
})

watch(
  () => props.source,
  async () => {
    query.value = ''
    clearMarks()
    await nextTick()
    bindScroll()
    onScroll()
  },
)

onMounted(async () => {
  await nextTick()
  bindScroll()
})

onBeforeUnmount(() => {
  unbindScroll()
  window.clearTimeout(searchTimer)
})
</script>

<template>
  <div class="mdv" :class="{ compact }">
    <!-- 窄预览没有侧栏，工具栏留在顶部；全屏阅读全部收进左侧栏 -->
    <div v-if="compact" class="mdv-toolbar">
      <button
        class="mdv-tool"
        :class="{ on: outlineOpen }"
        type="button"
        :aria-pressed="outlineOpen"
        @click="outlineOpen = !outlineOpen"
      >
        <AppIcon name="list" :size="14" />
        目录
      </button>
      <div v-if="searchOpen" class="mdv-search">
        <input
          v-model="query"
          class="mdv-search-input"
          type="search"
          placeholder="文档内搜索…"
          aria-label="文档内搜索"
          @input="onSearchInput"
          @keydown.enter.prevent="nextHit(1)"
          @keydown.esc.prevent="toggleSearch"
        />
        <span class="mdv-search-count">{{ hits.length ? `${hitIndex + 1}/${hits.length}` : '0' }}</span>
        <button class="mdv-tool icon" type="button" aria-label="上一个" @click="nextHit(-1)">↑</button>
        <button class="mdv-tool icon" type="button" aria-label="下一个" @click="nextHit(1)">↓</button>
      </div>
      <button class="mdv-tool" type="button" :class="{ on: searchOpen }" @click="toggleSearch">
        <AppIcon name="search" :size="14" />
        搜索
      </button>
      <span class="mdv-spacer" />
      <button class="mdv-tool icon" type="button" aria-label="缩小字号" @click="changeFont(-1)">A−</button>
      <button class="mdv-tool icon" type="button" aria-label="放大字号" @click="changeFont(1)">A+</button>
    </div>

    <div class="mdv-layout">
      <aside v-if="!compact || outlineOpen" class="mdv-outline">
        <template v-if="!compact">
          <div class="mdv-side-head">
            <button class="mdv-side-tab on" type="button" @click="searchOpen = false">
              <AppIcon name="list" :size="13" />
              目录
            </button>
            <button
              class="mdv-side-tab"
              :class="{ on: searchOpen }"
              type="button"
              @click="toggleSearch"
            >
              <AppIcon name="search" :size="13" />
              搜索
            </button>
          </div>
          <div v-if="searchOpen" class="mdv-side-search">
            <input
              v-model="query"
              class="mdv-search-input"
              type="search"
              placeholder="文档内搜索…"
              aria-label="文档内搜索"
              @input="onSearchInput"
              @keydown.enter.prevent="nextHit(1)"
              @keydown.esc.prevent="toggleSearch"
            />
            <div class="mdv-side-search-meta">
              <span class="mdv-search-count">{{ hits.length ? `${hitIndex + 1}/${hits.length}` : '0' }}</span>
              <button class="mdv-mini-btn" type="button" aria-label="上一个" @click="nextHit(-1)">↑</button>
              <button class="mdv-mini-btn" type="button" aria-label="下一个" @click="nextHit(1)">↓</button>
              <span class="mdv-side-hint">Enter 下一个</span>
            </div>
          </div>
          <div class="mdv-side-tools">
            <span class="mdv-stat">{{ charCount }} 字 · 约 {{ readingMinutes }} 分钟</span>
            <div class="mdv-side-buttons">
              <button class="mdv-tool icon" type="button" aria-label="缩小字号" @click="changeFont(-1)">A−</button>
              <button class="mdv-tool icon" type="button" aria-label="放大字号" @click="changeFont(1)">A+</button>
              <button class="mdv-tool" type="button" @click="copyAll">
                <AppIcon name="copy" :size="12" />
                {{ copiedAll ? '已复制' : '复制' }}
              </button>
              <button class="mdv-tool" type="button" @click="printDoc">打印</button>
            </div>
          </div>
          <div class="mdv-outline-head">
            <span>本文目录</span>
            <span>{{ toc.length }}</span>
          </div>
        </template>
        <template v-else>
          <div class="mdv-outline-head">
            <span>本文目录</span>
            <span>{{ toc.length }}</span>
          </div>
        </template>
        <nav v-if="toc.length" ref="outlineNavEl" aria-label="文档目录">
          <button
            v-for="h in toc"
            :key="h.id"
            class="mdv-outline-link"
            :class="{ on: activeId === h.id, deep: h.level >= 3 }"
            :style="{ paddingLeft: 10 + Math.max(0, h.level - 1) * 13 + 'px' }"
            type="button"
            @click="scrollToHeading(h.id)"
          >
            {{ h.text }}
          </button>
        </nav>
        <div v-else class="mdv-outline-empty">这份文档没有标题</div>
      </aside>

      <div class="mdv-main">
        <article
          ref="contentEl"
          class="markdown mdv-content"
          :style="{ fontSize: fontSize + 'px' }"
          @click="onContentClick"
          v-html="rendered"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.mdv {
  position: relative;
  min-width: 0;
  color: var(--ink);
}
.mdv-toolbar {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  padding: 7px 4px 8px;
  margin: 0 -4px 2px;
  background: var(--surface);
  border-bottom: 1px solid var(--line);
  box-shadow: var(--control-shadow);
}
.mdv-tool {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 27px;
  padding: 0 8px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--muted);
  font: inherit;
  font-size: 11.5px;
  white-space: nowrap;
  cursor: pointer;
}
.mdv-tool:hover,
.mdv-tool.on {
  border-color: color-mix(in srgb, var(--green) 40%, var(--line));
  background: var(--green-soft);
  color: var(--green);
}
.mdv-tool.icon {
  min-width: 30px;
  justify-content: center;
  padding: 0 6px;
}
.mdv-spacer {
  flex: 1;
  min-width: 8px;
}
.mdv-stat {
  font-size: 10.5px;
  color: var(--muted);
  white-space: nowrap;
  padding-left: 9px;
  border-left: 1px solid var(--line);
}
.mdv-search {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.mdv-search-input {
  width: 138px;
  height: 27px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--ink);
  font: inherit;
  font-size: 11.5px;
  padding: 0 8px;
}
.mdv-search-input:focus {
  outline: none;
  border-color: var(--green);
}
.mdv-search-count {
  min-width: 32px;
  font-size: 10.5px;
  color: var(--muted);
  text-align: center;
  font-variant-numeric: tabular-nums;
}
.mdv-layout {
  display: flex;
  align-items: flex-start;
  gap: 30px;
}
.mdv-main {
  flex: 1;
  min-width: 0;
}
.mdv-outline {
  position: sticky;
  top: 0;
  display: flex;
  flex-direction: column;
  width: 226px;
  flex: 0 0 226px;
  height: calc(100vh - 120px);
  max-height: calc(100vh - 120px);
  overflow: hidden;
  padding: 4px 0 12px;
  border-right: 1px solid var(--line);
}
.mdv-side-head {
  display: flex;
  gap: 4px;
  padding: 0 7px 9px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 9px;
  flex-shrink: 0;
}
.mdv-side-tab {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  flex: 1;
  height: 28px;
  border: 1px solid transparent;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
  font: inherit;
  font-size: 11.5px;
  cursor: pointer;
}
.mdv-side-tab:hover,
.mdv-side-tab.on {
  border-color: color-mix(in srgb, var(--green) 30%, var(--line));
  background: var(--green-soft);
  color: var(--green);
}
.mdv-side-search {
  padding: 0 7px 9px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 9px;
  flex-shrink: 0;
}
.mdv-side-search .mdv-search-input {
  width: 100%;
}
.mdv-side-search-meta {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-top: 5px;
}
.mdv-side-hint {
  margin-left: auto;
  font-size: 10px;
  color: var(--muted);
}
.mdv-mini-btn {
  width: 24px;
  height: 23px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--muted);
  font: inherit;
  font-size: 11px;
  cursor: pointer;
}
.mdv-mini-btn:hover {
  border-color: var(--green);
  color: var(--green);
}
.mdv-side-tools {
  padding: 0 7px 10px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 9px;
  flex-shrink: 0;
}
.mdv-side-tools .mdv-stat {
  display: block;
  padding: 0 2px 7px;
  border-left: 0;
}
.mdv-side-buttons {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}
.mdv-side-buttons .mdv-tool {
  height: 25px;
  padding: 0 6px;
  font-size: 10.5px;
}
.mdv-side-buttons .mdv-tool.icon {
  min-width: 28px;
}
.mdv-outline-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0 10px 7px;
  color: var(--muted);
  font-size: 10.5px;
  letter-spacing: 0.08em;
  flex-shrink: 0;
}
.mdv-outline nav {
  display: flex;
  flex-direction: column;
  gap: 1px;
  flex: 1;
  min-height: 0;
  overflow: auto;
}
.mdv-outline-link {
  display: block;
  width: 100%;
  border: 0;
  border-left: 2px solid transparent;
  border-radius: 0 var(--r-sm) var(--r-sm) 0;
  background: transparent;
  color: var(--muted);
  font: inherit;
  font-size: 11.5px;
  line-height: 1.45;
  text-align: left;
  padding: 6px 8px;
  cursor: pointer;
}
.mdv-outline-link:hover,
.mdv-outline-link.on {
  color: var(--green);
  background: var(--green-soft);
  border-left-color: var(--green);
}
.mdv-outline-link.on {
  font-weight: 600;
}
.mdv-outline-link.deep {
  font-size: 11px;
}
.mdv-outline-empty {
  padding: 14px 10px;
  color: var(--muted);
  font-size: 11.5px;
}
.mdv-content {
  flex: 1;
  min-width: 0;
  max-width: 900px;
  margin: 0 auto;
  padding-bottom: 80px;
  overflow-wrap: anywhere;
  line-height: 1.9;
}
.mdv-content :deep(h1),
.mdv-content :deep(h2),
.mdv-content :deep(h3),
.mdv-content :deep(h4) {
  scroll-margin-top: 78px;
  line-height: 1.35;
  color: var(--ink);
}
.mdv-content :deep(h1) {
  font-size: 1.55em;
  margin: 0 0 0.7em;
  letter-spacing: -0.015em;
}
.mdv-content :deep(h2) {
  font-size: 1.25em;
  margin: 1.8em 0 0.55em;
  padding-bottom: 0.24em;
  border-bottom: 1px solid var(--line);
}
.mdv-content :deep(h3) {
  font-size: 1.08em;
  margin: 1.35em 0 0.4em;
}
.mdv-content :deep(h4) {
  font-size: 1em;
  margin: 1.1em 0 0.3em;
}
.mdv-content :deep(p) {
  margin: 0.65em 0;
}
.mdv-content :deep(blockquote) {
  margin: 0.9em 0;
  padding: 0.4em 1em;
  border-left: 3px solid var(--line-2);
  color: var(--ink-2);
  background: var(--surface-2);
  border-radius: 0 var(--r-sm) var(--r-sm) 0;
}
.mdv-content :deep(table) {
  display: block;
  width: 100%;
  overflow-x: auto;
  border-collapse: collapse;
  margin: 1em 0;
  font-size: 0.88em;
}
.mdv-content :deep(th),
.mdv-content :deep(td) {
  border: 1px solid var(--line);
  padding: 7px 9px;
  vertical-align: top;
}
.mdv-content :deep(th) {
  background: var(--surface-2);
  white-space: nowrap;
}
.mdv-content :deep(.mdv-code) {
  margin: 1em 0;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  overflow: hidden;
  background: var(--surface-2);
}
.mdv-content :deep(.mdv-code-head) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 5px 9px;
  border-bottom: 1px solid var(--line);
  color: var(--muted);
  font-size: 10.5px;
  font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace;
}
.mdv-content :deep(.mdv-copy) {
  border: 0;
  background: transparent;
  color: var(--green);
  font: inherit;
  cursor: pointer;
}
.mdv-content :deep(pre) {
  margin: 0;
  padding: 12px 14px;
  overflow-x: auto;
  font-size: 0.86em;
  line-height: 1.7;
  color: var(--ink-2);
}
.mdv-content :deep(code) {
  font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace;
}
.mdv-content :deep(:not(pre) > code) {
  padding: 1px 5px;
  border-radius: var(--r-sm);
  background: var(--surface-2);
  font-size: 0.9em;
}
.mdv-content :deep(mark.mdv-hit) {
  background: var(--highlight);
  color: var(--ink);
  border-radius: 2px;
  padding: 0 1px;
}
.mdv-content :deep(mark.mdv-hit.mdv-hit-current) {
  background: var(--highlight-current);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--highlight-current) 25%, transparent);
}

/* 资料库右侧窄卡：目录放到内容上方，不挤正文 */
.mdv.compact .mdv-layout {
  display: block;
}
.mdv.compact .mdv-outline {
  position: static;
  display: block;
  width: auto;
  height: auto;
  max-height: 210px;
  margin: 8px 0 14px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  padding: 7px 5px;
}
.mdv.compact .mdv-outline nav {
  max-height: 150px;
}
.mdv.compact .mdv-content {
  max-width: none;
  padding-bottom: 30px;
}
.mdv.compact .mdv-toolbar {
  gap: 4px;
}
.mdv.compact .mdv-stat,
.mdv.compact .mdv-tool-wide {
  display: none;
}
@media (max-width: 900px) {
  .mdv-layout {
    display: block;
  }
  .mdv-outline {
    position: static;
    width: auto;
    max-height: 240px;
    margin: 8px 0 14px;
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    padding: 7px 5px;
  }
  .mdv-content {
    max-width: none;
  }
  .mdv-toolbar {
    gap: 4px;
  }
  .mdv-stat {
    display: none;
  }
}
</style>
