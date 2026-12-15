<script setup lang="ts">
/**
 * 富文本编辑器：Tiptap 封装。
 *
 * 一条边界：**存的是 HTML**。这里的 `modelValue` 就是 `notes.body_html`，
 * 保存链路上不做 Markdown 往返（富文本 → Markdown → 富文本会丢嵌套列表和表格）。
 *
 * 另一条边界：外部内容变化必须用 `emitUpdate: false` 写回编辑器，
 * 否则切换笔记会触发 onUpdate → 父组件判定"用户改动了" → 立刻保存一篇刚打开的笔记。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { EditorContent, useEditor } from '@tiptap/vue-3'
import StarterKit from '@tiptap/starter-kit'
import Placeholder from '@tiptap/extension-placeholder'
import Image from '@tiptap/extension-image'
import { ElMessage } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import { getApiBase } from '@/api/endpoint'
import { notesApi, type NoteSummary } from '@/api/notes'
import { displayTitle } from '@/utils/noteText'
import { noteHref, noteIdFromHref } from '@/utils/noteLink'

const props = withDefaults(
  defineProps<{
    modelValue: string
    placeholder?: string
    editable?: boolean
    /** 只读预览（版本历史）里不需要工具栏，按钮点了也没有意义 */
    toolbar?: boolean
    /** 右侧大纲：标题够多才出，窄屏由 CSS 隐藏 */
    outline?: boolean
    /** 当前笔记 id：插入笔记链接时把自己从候选里排掉 */
    selfId?: string
  }>(),
  { placeholder: '开始写…', editable: true, toolbar: true, outline: true, selfId: '' },
)

const emit = defineEmits<{
  'update:modelValue': [value: string]
  dirty: []
  /** 正文里点了指向另一篇笔记的链接：交给父组件去切换，不在这里做路由 */
  'open-note': [id: string]
}>()

/** 选区/内容变化时递增，用来让工具栏的 isActive 重新求值（Tiptap 3 的 editor 不是深层响应式） */
const viewTick = ref(0)

/** 正在上传的图片张数：>0 时按钮置灰，避免同一张图连点传两遍 */
const uploading = ref(0)

const editor = useEditor({
  content: props.modelValue || '',
  editable: props.editable,
  extensions: [
    StarterKit.configure({
      heading: { levels: [1, 2, 3] },
      // 站内链接（`/notebooks?note=…`）由下面的 handleDOMEvents.click 接管跳转，
      // 所以默认的「新标签页打开」必须去掉：openOnClick 管编辑态，target 管渲染出来的 a
      link: {
        openOnClick: false,
        autolink: true,
        HTMLAttributes: { target: null, rel: 'noopener' },
      },
    }),
    Placeholder.configure({ placeholder: props.placeholder }),
    // 插图存的是服务端 URL（自带能力串），不允许 base64 内联：
    // 一张截图 base64 后上兆，会把 bodyHtml 顶到上限，还会被版本快照复制一遍
    Image.configure({ inline: false, allowBase64: false }),
  ],
  editorProps: {
    attributes: { class: 'note-prose', 'aria-label': '笔记正文' },
    // 粘贴截图 / 拖入图片文件：Tiptap 默认不会把文件当图，必须自己拦
    handlePaste: (_view, event) => {
      const files = imageFilesOf(event.clipboardData)
      if (!files.length) return false
      event.preventDefault()
      void uploadImages(files)
      return true
    },
    handleDrop: (_view, event, _slice, moved) => {
      // moved=true 是编辑器内部拖块，不是外部文件，别抢
      if (moved) return false
      const files = imageFilesOf((event as DragEvent).dataTransfer)
      if (!files.length) return false
      event.preventDefault()
      void uploadImages(files)
      return true
    },
    /**
     * 点正文里的站内链接 → 跳那篇笔记（而不是新开标签页）。
     * 只有 `?note=<uuid>` 这种形态才拦，普通外链留给浏览器。
     *
     * 用 handleDOMEvents 而不是 handleClick：后者是 ProseMirror 的「选区点击」语义，
     * 在链接上（尤其带 target 的 a）实测拿不到，浏览器会照旧开新标签页。
     */
    handleDOMEvents: {
      click: (_view, event) => {
        const target = event.target as HTMLElement | null
        const anchor = target?.closest?.('a[href]') as HTMLAnchorElement | null
        if (!anchor) return false
        // Ctrl / ⌘ / 中键是「我要新开一页」，尊重这个习惯
        if (event.metaKey || event.ctrlKey || (event as MouseEvent).button !== 0) return false
        const id = noteIdFromHref(anchor.getAttribute('href'))
        if (!id) return false
        event.preventDefault()
        emit('open-note', id)
        return true
      },
    },
  },
  onUpdate: ({ editor: ed }) => {
    viewTick.value++
    emit('update:modelValue', ed.getHTML())
    emit('dirty')
  },
  onSelectionUpdate: () => {
    viewTick.value++
  },
  onTransaction: () => {
    viewTick.value++
  },
})

watch(
  () => props.modelValue,
  (value) => {
    const ed = editor.value
    if (!ed) return
    if (ed.getHTML() === value) return
    // emitUpdate: false 是硬要求，见文件头注释
    ed.commands.setContent(value || '', { emitUpdate: false })
    viewTick.value++
  },
)

watch(
  () => props.editable,
  (value) => editor.value?.setEditable(value),
)

/** 块类型下拉：把 H1/H2/H3/引用/代码块收进一个「正文 ▾」，
 *  工具栏才不至于排成一条二十个按钮的横带（窄屏根本放不下）。 */
const blockMenu = ref(false)

const blockKinds: { key: string; label: string; run: () => void }[] = [
  { key: '正文', label: '正文', run: () => editor.value?.chain().focus().setParagraph().run() },
  {
    key: '标题 1',
    label: '标题 1',
    run: () => editor.value?.chain().focus().toggleHeading({ level: 1 }).run(),
  },
  {
    key: '标题 2',
    label: '标题 2',
    run: () => editor.value?.chain().focus().toggleHeading({ level: 2 }).run(),
  },
  {
    key: '标题 3',
    label: '标题 3',
    run: () => editor.value?.chain().focus().toggleHeading({ level: 3 }).run(),
  },
  { key: '引用', label: '引用', run: () => editor.value?.chain().focus().toggleBlockquote().run() },
  { key: '代码块', label: '代码块', run: () => editor.value?.chain().focus().toggleCodeBlock().run() },
]

const blockLabel = computed(() => {
  viewTick.value
  const ed = editor.value
  if (!ed) return '正文'
  if (ed.isActive('heading', { level: 1 })) return '标题 1'
  if (ed.isActive('heading', { level: 2 })) return '标题 2'
  if (ed.isActive('heading', { level: 3 })) return '标题 3'
  if (ed.isActive('blockquote')) return '引用'
  if (ed.isActive('codeBlock')) return '代码块'
  return '正文'
})

function pickBlock(k: { label: string; run: () => void }) {
  k.run()
  blockMenu.value = false
}

function closeBlockMenu() {
  blockMenu.value = false
}

/** 点空白处把两个浮层一起关掉：只关一个会留下「菜单叠在搜索框上」的怪状态 */
function closePopovers() {
  blockMenu.value = false
  linkPanel.value = false
}

onMounted(() => document.addEventListener('click', closePopovers))

onBeforeUnmount(() => {
  document.removeEventListener('click', closePopovers)
  editor.value?.destroy()
})

// -------------------------------------------------------------- 笔记互链

/**
 * 「链接到另一篇笔记」。
 *
 * 不做 `[[` 输入即弹建议：中文输入法里 `[[` 与候选词冲突，实测很容易把
 * `[[` 变成正文的一部分。做成工具栏上的显式入口，行为可预期，
 * 也不会在打字过程中抢走按键。
 */
const linkPanel = ref(false)
const linkQuery = ref('')
const linkResults = ref<NoteSummary[]>([])
const linkLoading = ref(false)
const linkInput = ref<HTMLInputElement | null>(null)
let linkSeq = 0
let linkTimer: number | null = null

async function fetchLinkCandidates() {
  const seq = ++linkSeq
  linkLoading.value = true
  try {
    const res = await notesApi.listNotes({ q: linkQuery.value.trim() || undefined, limit: 20 })
    if (seq !== linkSeq) return
    // 自己链自己没有意义，直接排掉（服务端也会把它从反向链接里排除）
    linkResults.value = res.items.filter((n) => n.id !== props.selfId)
  } catch (e) {
    if (seq === linkSeq) ElMessage.error((e as Error)?.message || '笔记列表加载失败')
  } finally {
    if (seq === linkSeq) linkLoading.value = false
  }
}

async function toggleLinkPanel() {
  if (linkPanel.value) {
    linkPanel.value = false
    return
  }
  if (!props.editable) return
  blockMenu.value = false
  linkPanel.value = true
  linkQuery.value = ''
  void fetchLinkCandidates()
  await nextTick()
  linkInput.value?.focus()
}

function onLinkInput() {
  if (linkTimer) window.clearTimeout(linkTimer)
  linkTimer = window.setTimeout(() => void fetchLinkCandidates(), 240)
}

function insertNoteLink(n: NoteSummary) {
  const ed = editor.value
  if (!ed) return
  ed.chain()
    .focus()
    .insertContent({
      type: 'text',
      text: displayTitle(n.title),
      marks: [{ type: 'link', attrs: { href: noteHref(n.id) } }],
    })
    // 链接后面补一个空格，否则接着打字会并进链接里
    .insertContent(' ')
    .run()
  linkPanel.value = false
}

/** 去掉选区上的链接（写错了不用整段删了重打） */
function unsetLink() {
  editor.value?.chain().focus().unsetLink().run()
}

// ------------------------------------------------------------------ 插图

/** 从剪贴板/拖拽数据里挑出图片文件。非图片（比如粘一段网页富文本）放给默认行为处理 */
function imageFilesOf(data: DataTransfer | null): File[] {
  if (!data || !props.editable) return []
  return Array.from(data.files ?? []).filter((f) => f.type.startsWith('image/'))
}

/**
 * 逐张上传后插到光标处。
 *
 * 串行而不是 `Promise.all`：并发上传在弱网下容易一起超时，而且插入顺序会乱。
 * 失败只提示、不中断——一张图挂了不该让后面几张都不进正文。
 */
async function uploadImages(files: File[]): Promise<void> {
  const ed = editor.value
  if (!ed || !props.editable || !files.length) return
  uploading.value += files.length
  for (const file of files) {
    try {
      const res = await notesApi.uploadImage(file)
      const alt = file.name.replace(/\.[^.]+$/, '') || '图片'
      // src 必须是绝对（或同源 /api）地址：正文里存的就是它，发出后不再改写
      ed.chain().focus().setImage({ src: `${getApiBase()}${res.path}`, alt }).run()
    } catch (e) {
      ElMessage.error((e as Error)?.message || '图片上传失败')
    } finally {
      uploading.value = Math.max(0, uploading.value - 1)
    }
  }
}

const fileInput = ref<HTMLInputElement | null>(null)

function pickImage() {
  if (!props.editable || uploading.value > 0) return
  fileInput.value?.click()
}

function onPick(e: Event) {
  const input = e.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  // 清空 value：同一个文件连选两次也要能触发 change
  input.value = ''
  void uploadImages(files)
}

// ------------------------------------------------------------------ 大纲

interface HeadingItem {
  level: number
  text: string
  pos: number
}

const scrollEl = ref<HTMLElement | null>(null)
const activeHeading = ref(0)

/** 标题列表直接从文档树里取，不解析 HTML——所见即所得，和编辑器永远一致 */
const headings = computed<HeadingItem[]>(() => {
  viewTick.value
  const ed = editor.value
  if (!ed) return []
  const out: HeadingItem[] = []
  ed.state.doc.descendants((node, pos) => {
    if (node.type.name === 'heading' && node.textContent.trim()) {
      out.push({ level: Number(node.attrs.level) || 1, text: node.textContent.trim(), pos })
    }
  })
  return out
})

/** 一两个标题的短笔记不需要目录，反而挤占正文宽度 */
const showOutline = computed(
  () => props.outline && props.editable && headings.value.length >= 2,
)

function syncActive() {
  const root = scrollEl.value
  if (!root) return
  const els = Array.from(
    root.querySelectorAll<HTMLElement>('.note-prose h1, .note-prose h2, .note-prose h3'),
  )
  if (!els.length) {
    activeHeading.value = 0
    return
  }
  const top = root.getBoundingClientRect().top + 16
  let idx = 0
  els.forEach((el, i) => {
    if (el.getBoundingClientRect().top <= top) idx = i
  })
  activeHeading.value = idx
}

function gotoHeading(h: HeadingItem) {
  const ed = editor.value
  if (!ed) return
  const dom = ed.view.nodeDOM(h.pos)
  if (dom instanceof HTMLElement) dom.scrollIntoView({ behavior: 'smooth', block: 'start' })
  // 光标跟过去：跳到这一节通常是为了接着改，省一次点击
  ed.commands.setTextSelection(h.pos + 1)
  nextTick(syncActive)
}

watch(
  () => headings.value.length,
  () => {
    if (activeHeading.value >= headings.value.length) activeHeading.value = 0
    void nextTick(syncActive)
  },
)

const active = (name: string, attrs?: Record<string, unknown>): boolean => {
  viewTick.value
  return editor.value?.isActive(name, attrs) ?? false
}

interface Tool {
  key: string
  icon?: string
  text?: string
  title: string
  is?: string
  attrs?: Record<string, unknown>
  run: () => void
}

const tools: Tool[] = [
  {
    key: 'bold',
    icon: 'bold',
    title: '加粗（Ctrl+B）',
    is: 'bold',
    run: () => editor.value?.chain().focus().toggleBold().run(),
  },
  {
    key: 'italic',
    icon: 'italic',
    title: '斜体（Ctrl+I）',
    is: 'italic',
    run: () => editor.value?.chain().focus().toggleItalic().run(),
  },
  {
    key: 'strike',
    icon: 'strike',
    title: '删除线',
    is: 'strike',
    run: () => editor.value?.chain().focus().toggleStrike().run(),
  },
  {
    key: 'ul',
    icon: 'list',
    title: '无序列表',
    is: 'bulletList',
    run: () => editor.value?.chain().focus().toggleBulletList().run(),
  },
  {
    key: 'ol',
    icon: 'ordered',
    title: '有序列表',
    is: 'orderedList',
    run: () => editor.value?.chain().focus().toggleOrderedList().run(),
  },
  {
    key: 'image',
    icon: 'image',
    title: '插入图片（也可直接粘贴或拖入）',
    run: pickImage,
  },
  {
    key: 'hr',
    icon: 'divider',
    title: '分隔线',
    run: () => editor.value?.chain().focus().setHorizontalRule().run(),
  },
]

const undo = () => editor.value?.chain().focus().undo().run()
const redo = () => editor.value?.chain().focus().redo().run()
const focus = () => editor.value?.commands.focus('end')

defineExpose({ focus })
</script>

<template>
  <div class="editor">
    <div class="editor-main">
      <div v-if="toolbar" class="toolbar" role="toolbar" aria-label="格式">
        <div class="block-wrap" @click.stop>
          <button
            type="button"
            class="block-btn"
            :aria-expanded="blockMenu"
            aria-label="段落样式"
            @click="blockMenu = !blockMenu"
          >
            <span>{{ blockLabel }}</span>
            <AppIcon name="down" :size="12" />
          </button>
          <div v-if="blockMenu" class="block-menu">
            <button
              v-for="k in blockKinds"
              :key="k.key"
              type="button"
              :class="{ on: blockLabel === k.label }"
              @click="pickBlock(k)"
            >
              {{ k.label }}
            </button>
          </div>
        </div>

        <span class="tool-sep" aria-hidden="true" />

        <template v-for="t in tools" :key="t.key">
          <span v-if="t.key === 'ul'" class="tool-sep" aria-hidden="true" />
          <span v-if="t.key === 'image'" class="tool-sep" aria-hidden="true" />
          <button
            type="button"
            class="tool"
            :class="{ on: t.is ? active(t.is, t.attrs) : false }"
            :title="t.title"
            :aria-label="t.title"
            :aria-pressed="t.is ? active(t.is, t.attrs) : undefined"
            :disabled="t.key === 'image' && uploading > 0"
            @click="t.run"
          >
            <AppIcon v-if="t.icon" :name="t.icon" :size="16" />
            <span v-else class="tool-text">{{ t.text }}</span>
          </button>
        </template>

        <span v-if="uploading > 0" class="upload-hint">图片上传中…</span>
        <span class="tool-sep" aria-hidden="true" />
        <!-- 手机从此处换行：链接、撤销、重做归到第二行，避免只剩两个箭头悬在下面 -->
        <span class="tb-break" aria-hidden="true" />
        <button
          type="button"
          class="tool"
          title="链接到另一篇笔记"
          aria-label="链接到另一篇笔记"
          :aria-expanded="linkPanel"
          :class="{ on: linkPanel }"
          @click.stop="toggleLinkPanel"
        >
          <AppIcon name="link" :size="16" />
        </button>
        <span class="tool-sep" aria-hidden="true" />
        <button type="button" class="tool" title="撤销（Ctrl+Z）" aria-label="撤销" @click="undo">
          <AppIcon name="left" :size="16" />
        </button>
        <button type="button" class="tool" title="重做（Ctrl+Shift+Z）" aria-label="重做" @click="redo">
          <AppIcon name="right" :size="16" />
        </button>
        <input
          ref="fileInput"
          class="file-input"
          type="file"
          accept="image/png,image/jpeg,image/gif,image/webp"
          multiple
          tabindex="-1"
          aria-hidden="true"
          @change="onPick"
        />
      </div>

      <div ref="scrollEl" class="editor-scroll" @scroll.passive="syncActive">
        <EditorContent :editor="editor" class="editor-content" />
      </div>
    </div>

    <!-- 笔记互链面板：挂在 .editor 上（不是工具栏里），窄屏工具栏横向滚动时不会被裁掉 -->
    <div v-if="linkPanel" class="link-panel" role="dialog" aria-label="链接到笔记" @click.stop>
      <div class="link-head">
        <input
          ref="linkInput"
          v-model="linkQuery"
          class="link-search"
          type="search"
          placeholder="搜索要链接的笔记"
          aria-label="搜索要链接的笔记"
          @input="onLinkInput"
          @keydown.esc.prevent="linkPanel = false"
        />
        <button type="button" class="link-close" aria-label="关闭" @click="linkPanel = false">
          <AppIcon name="x" :size="13" />
        </button>
      </div>
      <div class="link-list">
        <div v-if="linkLoading" class="link-hint">搜索中…</div>
        <button
          v-for="n in linkResults"
          :key="n.id"
          type="button"
          class="link-item"
          :title="n.excerpt"
          @click="insertNoteLink(n)"
        >
          <span class="li-title">{{ displayTitle(n.title) }}</span>
          <span v-if="n.excerpt" class="li-sub">{{ n.excerpt }}</span>
        </button>
        <div v-if="!linkLoading && !linkResults.length" class="link-hint">没有匹配的笔记</div>
      </div>
      <button v-if="active('link')" type="button" class="link-unset" @click="unsetLink">
        移除选区上的链接
      </button>
    </div>

    <!-- 大纲：标题够多才出；窄屏由 CSS 隐藏，不占正文宽度 -->
    <aside v-if="showOutline" class="outline" aria-label="大纲">
      <div class="outline-head">大纲</div>
      <button
        v-for="(h, i) in headings"
        :key="`${h.pos}-${i}`"
        type="button"
        class="outline-item"
        :class="{ on: i === activeHeading, [`lv${h.level}`]: true }"
        :style="{ paddingLeft: `${10 + (h.level - 1) * 11}px` }"
        :title="h.text"
        @click="gotoHeading(h)"
      >
        {{ h.text }}
      </button>
    </aside>
  </div>
</template>

<style scoped>
.editor {
  position: relative;
  display: flex;
  flex-direction: row;
  min-height: 0;
  flex: 1;
}

/* 正文列：工具栏 + 滚动区。大纲是它的兄弟，不参与正文排版 */
.editor-main {
  display: flex;
  flex: 1;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
}

.tb-break {
  display: none;
}
.toolbar {
  position: sticky;
  top: 0;
  z-index: 2;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 2px;
  padding: 0 20px 4px;
  background: var(--surface);
}

/* 块类型下拉：「正文 ▾」比六个 H1/H2/H3/引用/代码按钮省一半宽度 */
.block-wrap {
  position: relative;
}
.block-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 8px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--ink-2);
  font-size: 12.5px;
}
.block-btn:hover {
  background: var(--surface-2);
  color: var(--ink);
}
.block-menu {
  position: absolute;
  top: 32px;
  left: 0;
  z-index: 30;
  min-width: 120px;
  padding: 4px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  box-shadow: var(--shadow);
}
.block-menu button {
  display: block;
  width: 100%;
  padding: 7px 9px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--ink);
  font-size: 13px;
  text-align: left;
}
.block-menu button:hover {
  background: var(--surface-2);
}
.block-menu button.on {
  color: var(--green);
  font-weight: 600;
  background: var(--green-soft);
}

.tool {
  display: grid;
  place-items: center;
  min-width: 30px;
  height: 30px;
  padding: 0 5px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--ink-2);
  transition: background 0.12s, color 0.12s;
}
.tool:hover {
  background: var(--surface-2);
  color: var(--ink);
}
.tool.on {
  background: var(--green-soft);
  color: var(--green);
}
.tool:focus-visible {
  outline: 2px solid var(--gold);
  outline-offset: 1px;
}
.tool:disabled {
  opacity: 0.45;
  cursor: default;
}
.upload-hint {
  margin-left: 6px;
  color: var(--muted);
  font-size: 11.5px;
}
/* 隐藏的原生文件选择器：位置固定但不可见，避免 display:none 在部分 WebView 里点不开 */
.file-input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}
.tool-text {
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
}
.tool-sep {
  width: 1px;
  height: 18px;
  margin: 0 4px;
  background: var(--line);
}

.editor-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px 20px 88px;
}

/* 正文左对齐、不居中：标题和面包屑都在左边，居中的话读起来会「歪」 */
.editor-content {
  max-width: 780px;
  margin: 0;
}

/* 正文排版：用 :deep 是因为内容由 Tiptap 动态插入，不在本组件的模板里 */
.editor-content :deep(.note-prose) {
  min-height: 46vh;
  outline: none;
  color: var(--ink);
  font-size: 15.5px;
  line-height: 1.85;
  overflow-wrap: anywhere;
}
.editor-content :deep(.note-prose > * + *) {
  margin-top: 0.7em;
}
.editor-content :deep(.note-prose h1) {
  font-size: 26px;
  line-height: 1.35;
  margin-top: 1.1em;
}
.editor-content :deep(.note-prose h2) {
  font-size: 21px;
  line-height: 1.4;
  margin-top: 1em;
}
.editor-content :deep(.note-prose h3) {
  font-size: 17.5px;
  margin-top: 0.9em;
}
.editor-content :deep(.note-prose ul),
.editor-content :deep(.note-prose ol) {
  padding-left: 1.35em;
}
.editor-content :deep(.note-prose li) {
  margin: 0.2em 0;
}
.editor-content :deep(.note-prose ul) {
  list-style: disc;
}
.editor-content :deep(.note-prose ol) {
  list-style: decimal;
}
.editor-content :deep(.note-prose blockquote) {
  margin-left: 0;
  padding: 2px 0 2px 14px;
  border-left: 3px solid var(--gold);
  color: var(--ink-2);
}
.editor-content :deep(.note-prose pre) {
  padding: 12px 14px;
  border-radius: var(--r-sm);
  background: var(--surface-2);
  border: 1px solid var(--line);
  overflow-x: auto;
  font-size: 13px;
  line-height: 1.6;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.editor-content :deep(.note-prose code) {
  padding: 1px 4px;
  border-radius: var(--r-sm);
  background: var(--surface-2);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.92em;
}
.editor-content :deep(.note-prose pre code) {
  padding: 0;
  background: none;
}
.editor-content :deep(.note-prose hr) {
  border: 0;
  border-top: 1px solid var(--line-2);
  margin: 1.6em 0;
}
.editor-content :deep(.note-prose strong) {
  font-weight: 650;
}
/* 站内链接与普通链接同一套样式：正文里两种链接都只是「点了会跳」，不需要区分颜色 */
.editor-content :deep(.note-prose a) {
  color: var(--green);
  text-decoration: underline;
  text-underline-offset: 2px;
  cursor: pointer;
}
.editor-content :deep(.note-prose a:hover) {
  color: var(--green);
  text-decoration-thickness: 2px;
}

/* 插图：宽度自适应正文列，高度按比例；选中时给个描边，不然点了没反馈 */
.editor-content :deep(.note-prose img) {
  display: block;
  max-width: 100%;
  height: auto;
  margin: 1em auto;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface-2);
}
.editor-content :deep(.note-prose img.ProseMirror-selectednode) {
  outline: 2px solid var(--green);
  outline-offset: 2px;
}

/* ---------------- 笔记互链面板 ---------------- */
.link-panel {
  position: absolute;
  top: 42px;
  left: 20px;
  z-index: 40;
  display: flex;
  flex-direction: column;
  width: 320px;
  max-width: calc(100vw - 40px);
  max-height: 360px;
  padding: 8px;
  border: 1px solid var(--line);
  border-radius: var(--r);
  background: var(--surface);
  box-shadow: var(--shadow);
}
.link-head {
  display: flex;
  align-items: center;
  gap: 6px;
}
.link-search {
  flex: 1;
  min-width: 0;
  height: 30px;
  padding: 0 9px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface-2);
  color: var(--ink);
  font-size: 13px;
}
.link-search:focus {
  outline: none;
  border-color: var(--green);
}
.link-close {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--muted);
}
.link-close:hover {
  background: var(--surface-2);
  color: var(--ink);
}
.link-list {
  flex: 1;
  min-height: 0;
  margin-top: 6px;
  overflow-y: auto;
}
.link-item {
  display: block;
  width: 100%;
  padding: 7px 8px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  text-align: left;
}
.link-item:hover {
  background: var(--surface-2);
}
.li-title {
  display: block;
  color: var(--ink);
  font-size: 13px;
  line-height: 1.45;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.li-sub {
  display: block;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.4;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.link-hint {
  padding: 10px 8px;
  color: var(--muted);
  font-size: 12px;
}
.link-unset {
  margin-top: 6px;
  padding: 6px 8px;
  border: 0;
  border-top: 1px solid var(--line);
  background: transparent;
  color: var(--muted);
  font-size: 12px;
  text-align: left;
}
.link-unset:hover {
  color: var(--ink);
}

/* ---------------- 大纲 ---------------- */
.outline {
  display: flex;
  flex: none;
  flex-direction: column;
  gap: 1px;
  width: 184px;
  min-height: 0;
  padding: 10px 8px 24px;
  overflow-y: auto;
  border-left: 1px solid var(--line);
  background: var(--surface);
}
.outline-head {
  padding: 2px 8px 8px;
  color: var(--muted);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
}
.outline-item {
  display: block;
  width: 100%;
  padding: 4px 8px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--ink-2);
  font-size: 12.5px;
  line-height: 1.45;
  text-align: left;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  transition: background 0.12s, color 0.12s;
}
.outline-item.lv1 {
  font-weight: 600;
  color: var(--ink);
}
.outline-item:hover {
  background: var(--surface-2);
  color: var(--ink);
}
.outline-item.on {
  background: var(--green-soft);
  color: var(--green);
}

/* 空文档占位：Tiptap 的 Placeholder 给空段落挂 data-placeholder */
.editor-content :deep(.note-prose p.is-editor-empty:first-child::before) {
  content: attr(data-placeholder);
  float: left;
  height: 0;
  color: var(--muted);
  pointer-events: none;
}

@media (max-width: 1100px) {
  /* 正文本来就窄，再挤一列大纲会把每行压到十几个字 */
  .outline {
    display: none;
  }
}

@media (max-width: 860px) {
  .toolbar {
    /* 窄屏换行，避免横向滚动容器同时裁切段落下拉菜单。 */
    flex-wrap: wrap;
    overflow: visible;
    flex-shrink: 0;
    padding: 0 8px 2px;
    gap: 0;
  }
  .toolbar .block-btn { height: 32px; padding-inline: 6px; font-size: 12px; }
  /* 手机工具按钮压到 36px，两行总高从 100px 降到约 74px。
     换行后分隔线可能落在行尾变成一根孤立的竖线，干脆在窄屏去掉。 */
  .toolbar .tool { width: 36px; height: 36px; }
  .toolbar .tool-sep { display: none; }
  .toolbar .tb-break { display: block; flex: 0 0 100%; height: 0; }
  .editor-scroll {
    padding: 14px 14px 96px;
  }
  .editor-content :deep(.note-prose) {
    font-size: 16px;
  }
}
</style>
