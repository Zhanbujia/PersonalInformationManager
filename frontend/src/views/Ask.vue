<script setup lang="ts">
import { computed, inject, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAskStore } from '@/stores/ask'
import { useLibraryStore } from '@/stores/library'
import { fetchBlobUrl, getToken } from '@/api/client'
import { getApiBase } from '@/api/endpoint'
import CitationBadge from '@/components/CitationBadge.vue'
import MarkdownText from '@/components/MarkdownText.vue'
import AppIcon from '@/components/AppIcon.vue'
import Pager from '@/components/Pager.vue'
import { pushBackLayer } from '@/native/back'
import { useRouter } from 'vue-router'
import type { ChatArtifact, ChatAttachment, ChatMessage, ChatSession, Citation } from '@/types'

const openNavigation = inject<() => void>('openNavigation')
const store = useAskStore()
const libraryStore = useLibraryStore()
const scopeId = ref<string | null>(null)
const input = ref('')
const scroller = ref<HTMLElement | null>(null)
const textareaEl = ref<HTMLTextAreaElement | null>(null)
const active = ref<Citation | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
const imageUrls = ref<Record<string, string>>({})
const previewOpen = ref(false)
const previewUrl = ref('')
const historyOpen = ref(false)
const historyTrigger = ref<HTMLButtonElement | null>(null)
const historyClose = ref<HTMLButtonElement | null>(null)
const sessionPage = ref(1)
const sessionPageSize = ref(10)
const railEl = ref<HTMLElement | null>(null)
const mobile = ref(false)
const composing = ref(false)
const switching = ref(false)
const sending = ref(false)
const stopping = ref(false)
const uploadBatch = ref(false)
const following = ref(true)
const citationOpen = computed({
  get: () => active.value !== null,
  set: (value: boolean) => { if (!value) active.value = null },
})
const uploading = computed(() => uploadBatch.value || store.uploading)
const navigationBusy = computed(() => switching.value || uploading.value || (store.streaming && !sending.value))
const sendDisabled = computed(() => sending.value || store.streaming || uploading.value || switching.value || (!input.value.trim() && !store.pending.length))
let sendTask: Promise<void> | null = null
let disposed = false
let resizeObserver: ResizeObserver | undefined
let disposeBackLayer: (() => void) | undefined
const mobileQuery = window.matchMedia('(max-width: 860px)')
const imageRequests = new Map<string, Promise<void>>()

const accept =
  '.pdf,.docx,.xlsx,.pptx,.txt,.md,.markdown,.csv,.tsv,.json,.log,.yaml,.yml,.html,.htm,.xml,.png,.jpg,.jpeg,.webp,.gif'

const examples = [
  '回顾这周的记录',
  '找找产品相关的灵感',
  '有哪些待办还没完成',
]

const pagedSessions = computed(() =>
  store.sessions.slice((sessionPage.value - 1) * sessionPageSize.value, sessionPage.value * sessionPageSize.value),
)

watch(
  () => store.sessions.length,
  (total) => {
    const max = Math.max(1, Math.ceil(total / Math.max(1, sessionPageSize.value)))
    if (sessionPage.value > max) sessionPage.value = max
  },
)

function onSessionPage(next: number): void {
  sessionPage.value = next
}

function onSessionPageSize(size: number): void {
  sessionPageSize.value = size
  sessionPage.value = 1
}

// 知识范围：全部 / 指定分类（含子孙，后端展开）。用全部文件/分类做扁平选项，缩进表示层级。
const scopeOptions = computed(() => {
  const base = [{ id: null as string | null, name: '全部知识（不限分类）', depth: 0 }]
  const items = [...libraryStore.collections]
    .sort((a, b) => (a.depth ?? 0) - (b.depth ?? 0) || a.name.localeCompare(b.name, 'zh'))
    .map((c) => ({ id: c.id, name: c.name, depth: c.depth ?? 0 }))
  return [...base, ...items]
})

function syncMobile() {
  mobile.value = mobileQuery.matches
  if (!mobile.value) historyOpen.value = false
}

function closeHistory() {
  historyOpen.value = false
  nextTick(() => historyTrigger.value?.focus())
}

function onOutsidePointerDown(e: PointerEvent): void {
  if (!historyOpen.value) return
  const target = e.target as Node
  if (railEl.value?.contains(target) || historyTrigger.value?.contains(target)) return
  historyOpen.value = false
}

function closeTopLayer() {
  if (previewOpen.value) { previewOpen.value = false; return true }
  if (active.value) { active.value = null; return true }
  if (historyOpen.value) { closeHistory(); return true }
  return false
}

function onPageKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape' && closeTopLayer()) {
    e.preventDefault()
    e.stopPropagation()
  }
  if (e.key !== 'Tab' || !historyOpen.value || !mobile.value || active.value || previewOpen.value) return
  const buttons = Array.from(railEl.value?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? [])
  const first = buttons[0]
  const last = buttons[buttons.length - 1]
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus() }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus() }
}

watch(historyOpen, (open) => {
  if (open) nextTick(() => historyClose.value?.focus())
})

onMounted(async () => {
  syncMobile()
  mobileQuery.addEventListener('change', syncMobile)
  document.addEventListener('keydown', onPageKeydown, true)
  document.addEventListener('pointerdown', onOutsidePointerDown)
  disposeBackLayer = pushBackLayer(closeTopLayer)
  resizeObserver = new ResizeObserver(() => scrollDown())
  if (scroller.value?.firstElementChild) resizeObserver.observe(scroller.value.firstElementChild)
  try {
    await Promise.all([store.loadSessions(), libraryStore.fetchCollections().catch(() => void 0)])
    // 保留 store 中已有的对话，新进入时不自动打开最近历史。
    if (!disposed) { void ensureImageUrls(); scrollDown(true) }
  } catch (e) {
    if (!disposed) ElMessage.error((e as Error).message)
  }
})

onUnmounted(() => {
  disposed = true
  mobileQuery.removeEventListener('change', syncMobile)
  document.removeEventListener('keydown', onPageKeydown, true)
  document.removeEventListener('pointerdown', onOutsidePointerDown)
  resizeObserver?.disconnect()
  disposeBackLayer?.()
  Object.values(imageUrls.value).forEach((u) => URL.revokeObjectURL(u))
})

async function settleStream() {
  store.stop()
  // abort 之后等待旧流 finally 完成，避免它清掉下一条流的状态。
  if (sendTask) await sendTask
}

async function openSession(id: string) {
  if (navigationBusy.value) return
  switching.value = true
  try {
    await settleStream()
    await store.openSession(id)
    closeHistory()
    void ensureImageUrls()
    scrollDown(true)
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    switching.value = false
  }
}

async function newSession() {
  if (navigationBusy.value) return
  switching.value = true
  try {
    await settleStream()
    store.newSession()
    input.value = ''
    if (textareaEl.value) textareaEl.value.style.height = 'auto'
    following.value = true
    closeHistory()
  } finally {
    switching.value = false
  }
}

async function send() {
  if (sendDisabled.value || composing.value) return
  const text = input.value.trim()
  sending.value = true
  input.value = ''
  if (textareaEl.value) textareaEl.value.style.height = 'auto'
  following.value = true
  try {
    sendTask = store.send(text, scopeId.value ? [scopeId.value] : [])
    scrollDown(true)
    await sendTask
    void ensureImageUrls()
  } finally {
    sendTask = null
    sending.value = false
    stopping.value = false
  }
}

async function restoreQuestion(m: ChatMessage) {
  if (sending.value || store.streaming || switching.value || uploading.value) return
  if (input.value.trim() || store.pending.length) {
    try {
      await ElMessageBox.confirm('恢复会替换当前草稿和待发送附件，是否继续？', '恢复问题')
    } catch { return }
  }
  const request = store.restoreQuestion(m.id)
  if (!request) return
  input.value = request.query
  scopeId.value = request.collectionIds[0] ?? null
  await nextTick()
  textareaEl.value?.focus()
  void ensureImageUrls()
}

const resultLabel = (m: ChatMessage) => ({
  stopped: '已停止，回答可能不完整',
  interrupted: '连接中断，未收到完成确认',
  failed: '回答失败',
})[m.status as 'stopped' | 'interrupted' | 'failed'] ?? ''

async function stop() {
  if (stopping.value) return
  stopping.value = true
  try { await settleStream() } finally { stopping.value = false }
}

function onScroll() {
  const el = scroller.value
  if (el) following.value = el.scrollHeight - el.scrollTop - el.clientHeight < 96
}

function scrollDown(force = false) {
  if (!force && !following.value) return
  nextTick(() => {
    if (disposed || (!force && !following.value)) return
    if (scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight
  })
}

watch(
  () => store.messages.length,
  () => { scrollDown(); void ensureImageUrls() },
)
watch(
  () => store.messages.map((m) => `${m.content.length}:${m.citations.length}:${m.stage}`).join(','),
  () => scrollDown(),
)

function onKeydown(e: KeyboardEvent) {
  if (e.isComposing || composing.value || e.keyCode === 229) return
  if (e.key === 'Enter' && !e.shiftKey && !mobile.value) {
    e.preventDefault()
    void send()
  }
}

function autoGrow(e: Event) {
  const el = e.target as HTMLTextAreaElement
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 160)}px`
}

function askExample(ex: string) {
  if (sending.value || store.streaming || uploading.value || switching.value) return
  input.value = ex
  void send()
}

function pickFiles() {
  if (!uploading.value && !sending.value && !store.streaming && !switching.value) fileInput.value?.click()
}

async function onFileChange(e: Event) {
  const el = e.target as HTMLInputElement
  const files = Array.from(el.files || [])
  el.value = ''
  if (uploading.value || sending.value || store.streaming || switching.value || !files.length) return
  uploadBatch.value = true
  try {
    for (const f of files) {
      if (disposed) break
      try {
        await store.uploadAttachment(f)
      } catch (err) {
        if (!disposed) ElMessage.error((err as Error).message)
      }
    }
    void ensureImageUrls()
  } finally {
    uploadBatch.value = false
  }
}

async function ensureImageUrls() {
  const atts: ChatAttachment[] = [
    ...store.pending,
    ...store.messages.flatMap((m) => m.attachments ?? []),
  ]
  await Promise.all(atts.map((a) => {
    if (disposed || a.kind !== 'image' || imageUrls.value[a.id]) return
    if (!imageRequests.has(a.id)) {
      const token = getToken()
      const base = getApiBase()
      const messages = store.messages
      const request = fetchBlobUrl(`/ask/attachments/${a.id}`).then((url) => {
        if (disposed || token !== getToken() || base !== getApiBase() || messages !== store.messages) URL.revokeObjectURL(url)
        else imageUrls.value[a.id] = url
      }).catch(() => { /* 单张失败不影响其它 */ }).finally(() => imageRequests.delete(a.id))
      imageRequests.set(a.id, request)
    }
    return imageRequests.get(a.id)
  }))
}

function previewImage(a: ChatAttachment) {
  const url = imageUrls.value[a.id]
  if (url) {
    previewUrl.value = url
    previewOpen.value = true
  }
}

async function copy(m: ChatMessage) {
  if (!m.content) return
  try {
    await navigator.clipboard.writeText(m.content)
    ElMessage.success('已复制')
  } catch {
    ElMessage.error('复制失败')
  }
}

async function renameSession(s: ChatSession) {
  try {
    const { value } = await ElMessageBox.prompt('新的会话标题', '重命名会话', {
      inputValue: s.title,
      confirmButtonText: '保存',
      cancelButtonText: '取消',
    })
    const title = (value || '').trim()
    if (!title || title === s.title) return
    await store.renameSession(s.id, title)
    ElMessage.success('已重命名')
  } catch (e) {
    if (e !== 'cancel') ElMessage.error((e as Error).message)
  }
}

async function removeSession(s: ChatSession) {
  if (navigationBusy.value) return
  let locked = false
  try {
    await ElMessageBox.confirm(`删除会话「${s.title}」？对话记录会一并删除。`, '删除会话', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
    if (navigationBusy.value) return
    switching.value = true
    locked = true
    if (s.id === store.sessionId) await settleStream()
    await store.deleteSession(s.id)
    ElMessage.success('已删除')
  } catch (e) {
    if (e !== 'cancel' && e !== 'close') ElMessage.error((e as Error).message)
  } finally {
    if (locked) switching.value = false
  }
}

const router = useRouter()

const artifactIcon = (a: ChatArtifact) => (a.kind === 'mindmap' ? 'chart' : 'file')

function humanSize(n: number) {
  if (!n) return ''
  return n < 1024 ? `${n} B` : n < 1024 * 1024 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`
}

/** 生成的文件已经进了资料库，这里只是跳过去看，不在对话里重复一套预览 */
function openArtifact(a: ChatArtifact) {
  router.push({ path: '/library', query: { open: a.itemId } })
}

const stageLabel = (s?: string) =>
  ({
    retrieving: '正在检索你的记录…',
    reading: '正在读原文…',
    writing: '正在写作并保存到资料库…',
    answering: '',
  })[s ?? ''] ?? ''

function extLabel(name: string) {
  const i = name.lastIndexOf('.')
  return i >= 0 ? name.slice(i + 1).toUpperCase().slice(0, 4) : 'FILE'
}

function scopeNames(ids?: string[] | null) {
  if (!ids || !ids.length) return ''
  return ids
    .map((id) => libraryStore.collections.find((c) => c.id === id)?.name || '?')
    .join('、')
}

function fmtTime(s: string) {
  const t = new Date(s).getTime()
  const diff = (Date.now() - t) / 1000
  if (diff < 60) return '刚刚'
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`
  return new Date(s).toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })
}
</script>

<template>
  <div class="ask">
    <button v-if="historyOpen && mobile" class="history-mask" tabindex="-1" aria-label="关闭历史对话" @click="closeHistory" />
    <aside
      id="ask-history"
      ref="railEl"
      class="rail"
      :class="{ open: historyOpen }"
      :role="mobile ? 'dialog' : undefined"
      :aria-modal="mobile && historyOpen ? true : undefined"
      :inert="mobile && !historyOpen"
      aria-label="历史对话"
    >
      <div class="rail-head">
        <span>历史对话</span>
        <button ref="historyClose" class="icon-btn history-close" aria-label="关闭历史对话" @click="closeHistory"><AppIcon name="x" :size="20" /></button>
      </div>
      <button class="btn new-chat" :disabled="navigationBusy" @click="newSession"><AppIcon name="plus" :size="18" /> 新对话</button>
      <div class="session-list">
        <div
          v-for="s in pagedSessions"
          :key="s.id"
          class="session"
          :class="{ on: s.id === store.sessionId }"
        >
          <button class="s-body" :disabled="navigationBusy" :aria-current="s.id === store.sessionId ? 'true' : undefined" @click="openSession(s.id)">
            <span class="s-title-row">
              <AppIcon name="chat" :size="13" class="s-icon" />
              <span class="s-title">{{ s.title || '新对话' }}</span>
            </span>
            <span class="s-meta">{{ s.messageCount }} 条消息 · {{ fmtTime(s.updatedAt) }}</span>
          </button>
          <div class="s-actions">
            <button class="mini" :disabled="switching" :aria-label="`重命名：${s.title}`" @click="renameSession(s)">改名</button>
            <button class="mini danger" :disabled="navigationBusy" :aria-label="`删除：${s.title}`" @click="removeSession(s)">删除</button>
          </div>
        </div>
        <p v-if="!store.sessions.length" class="small muted empty-sessions">还没有历史对话</p>
      </div>
      <Pager
        v-if="store.sessions.length"
        class="rail-pager"
        compact
        :total="store.sessions.length"
        :page="sessionPage"
        :page-size="sessionPageSize"
        :page-sizes="[8, 10, 20, 50]"
        unit="个会话"
        @update:page="onSessionPage"
        @update:page-size="onSessionPageSize"
      />
    </aside>

    <!-- 右侧：对话 -->
    <section class="chat" :inert="mobile && historyOpen" aria-label="问一句">
      <header class="chat-head">
        <button class="icon-btn chat-navigation" aria-label="打开导航菜单" @click="openNavigation?.()"><AppIcon name="menu" :size="21" /></button>
        <button ref="historyTrigger" class="history-trigger" :class="{ on: historyOpen }" aria-label="打开历史对话" aria-controls="ask-history" :aria-expanded="historyOpen" @click.stop="historyOpen = !historyOpen">
          <AppIcon name="clock" :size="17" />
          <span>历史对话</span>
          <span v-if="store.sessions.length" class="history-count">{{ store.sessions.length }}</span>
          <AppIcon name="chevron" :size="13" class="history-caret" />
        </button>
        <div class="head-title"><span class="chat-title">{{ store.currentTitle || '问一句' }}</span><span class="head-subtitle">拾穗 · 你的记忆有回响</span></div>
        <button class="icon-btn" :disabled="navigationBusy" aria-label="新对话" title="新对话" @click="newSession"><AppIcon name="pen" :size="21" /></button>
      </header>

      <div ref="scroller" class="thread" :aria-busy="switching" @scroll.passive="onScroll">
        <div class="thread-content">
        <div v-if="!store.messages.length" class="intro">
          <div class="intro-ico"><AppIcon name="spark" :size="20" /></div>
          <h1 class="intro-title">让记下来的，都能想起来</h1>
          <p class="lead">问问拾穗，从你的记录里找答案。<br />也可以带上文档或图片，引用来源随时可查。</p>
          <div class="examples">
            <button v-for="ex in examples" :key="ex" class="example" @click="askExample(ex)">
              {{ ex }}
            </button>
          </div>
        </div>

        <div
          v-for="m in store.messages"
          :key="m.id"
          class="msg"
          :class="m.role === 'user' ? 'user' : 'assistant'"
        >
          <template v-if="m.role === 'user'">
            <div class="user-wrap">
              <div v-if="m.content" class="bubble user-bubble">{{ m.content }}</div>
              <div v-if="m.scope?.length" class="scope-tag">范围：{{ scopeNames(m.scope) }}</div>
              <div v-if="m.attachments?.length" class="att-row">
                <span
                  v-for="a in m.attachments"
                  :key="a.id"
                  class="att-chip"
                  :class="{ bad: a.status === 'failed' }"
                  :title="a.error || a.fileName"
                >
                  <img
                    v-if="a.kind === 'image' && imageUrls[a.id]"
                    :src="imageUrls[a.id]"
                    class="att-thumb"
                    :alt="a.fileName"
                    role="button"
                    tabindex="0"
                    :aria-label="`预览图片：${a.fileName}`"
                    @click="previewImage(a)"
                    @keydown.enter.prevent="previewImage(a)"
                    @keydown.space.prevent="previewImage(a)"
                  />
                  <template v-else>
                    <span class="att-badge">{{ a.kind === 'image' ? 'IMG' : extLabel(a.fileName) }}</span>
                    <span class="att-name">{{ a.fileName }}</span>
                  </template>
                </span>
              </div>
            </div>
          </template>

          <template v-else>
            <div class="bot">
              <div class="bot-head">
                <span class="small muted">拾穗</span>
                <button v-if="m.content && !m.streaming" class="mini" @click="copy(m)">复制</button>
              </div>
              <div v-if="m.stage && !m.content" class="thinking">
                <span class="dot" /><span class="dot" /><span class="dot" />
                {{ stageLabel(m.stage) }}
              </div>
              <MarkdownText v-if="m.content" :source="m.content" />
              <div v-if="m.artifacts?.length" class="artifacts">
                <button
                  v-for="a in m.artifacts"
                  :key="a.itemId"
                  class="artifact-card"
                  :title="`在资料库中打开：${a.fileName}`"
                  @click="openArtifact(a)"
                >
                  <span class="artifact-ico"><AppIcon :name="artifactIcon(a)" :size="18" /></span>
                  <span class="artifact-main">
                    <span class="artifact-title">{{ a.title }}</span>
                    <span class="artifact-meta">
                      {{ a.kindLabel }} · {{ a.fileExt.replace('.', '').toUpperCase() }}
                      <template v-if="a.fileSize"> · {{ humanSize(a.fileSize) }}</template>
                    </span>
                    <span v-if="a.sourceTitles?.length" class="artifact-src">
                      依据：{{ a.sourceTitles.join('、') }}
                    </span>
                  </span>
                  <span class="artifact-go">查看</span>
                </button>
              </div>
              <div v-if="resultLabel(m)" class="small muted" role="status">
                <p>{{ resultLabel(m) }}<template v-if="m.error">：{{ m.error }}</template></p>
                <p>此轮可能已产生文件或待办，请先检查资料库和历史记录；不会自动重发。</p>
                <button v-if="m.request" class="mini" :disabled="sending || store.streaming || switching || uploading" @click="restoreQuestion(m)">恢复问题与附件（不发送）</button>
              </div>
              <CitationBadge :citations="m.citations" @open="active = $event" />
              <div v-if="m.tokens && !m.streaming" class="small muted token-line">
                输入 {{ m.tokens.in }} / 输出 {{ m.tokens.out }} tokens
              </div>
            </div>
          </template>
        </div>

        <p v-if="store.error" class="err small" role="alert">{{ store.error }}</p>
        </div>
      </div>

      <div class="composer">
        <button v-if="!following && store.messages.length" class="latest-message" @click="following = true; scrollDown(true)"><AppIcon name="down" :size="16" /> 回到最新消息</button>
        <div class="composer-box">
        <div v-if="store.pending.length" class="pending">
          <div
            v-for="a in store.pending"
            :key="a.id"
            class="chip"
            :class="{ bad: a.status === 'failed' }"
            :title="a.error || a.fileName"
          >
            <img
              v-if="a.kind === 'image' && imageUrls[a.id]"
              :src="imageUrls[a.id]"
              class="chip-thumb"
              :alt="a.fileName"
              role="button"
              tabindex="0"
              :aria-label="`预览图片：${a.fileName}`"
              @click="previewImage(a)"
              @keydown.enter.prevent="previewImage(a)"
              @keydown.space.prevent="previewImage(a)"
            />
            <span v-else class="att-badge">{{ a.kind === 'image' ? 'IMG' : extLabel(a.fileName) }}</span>
            <span class="chip-name">{{ a.fileName }}</span>
            <span v-if="a.status === 'failed'" class="chip-err">解析失败</span>
            <button class="chip-x" :disabled="sending || store.streaming || uploading || switching" :aria-label="`移除附件：${a.fileName}`" @click="store.removePending(a.id)">×</button>
          </div>
        </div>

        <input ref="fileInput" type="file" multiple :accept="accept" hidden @change="onFileChange" />
        <textarea
          ref="textareaEl"
          v-model="input"
          rows="1"
          placeholder="问问你记下的事…"
          aria-label="输入问题"
          :title="mobile ? '回车换行，点击按钮发送' : 'Enter 发送，Shift+Enter 换行'"
          :disabled="sending || store.streaming || switching"
          @compositionstart="composing = true"
          @compositionend="composing = false"
          @keydown="onKeydown"
          @input="autoGrow"
        />
        <div class="input-row">
          <div class="scope-field" :class="{ 'is-scoped': scopeId }" title="知识范围：所选分类及其子分类">
            <AppIcon name="folder" :size="15" class="scope-ico" />
            <select v-model="scopeId" class="scope-select" aria-label="知识范围（包含子分类）" :disabled="sending || store.streaming || switching">
              <option v-for="o in scopeOptions" :key="o.id ?? 'all'" :value="o.id">
                {{ o.id === null ? '全部知识' : '　'.repeat(o.depth) + o.name }}
              </option>
            </select>
            <AppIcon name="chevron" :size="14" class="scope-caret" />
          </div>
          <button
            class="icon-btn attach"
            :disabled="uploading || sending || store.streaming || switching"
            :title="uploading ? '正在上传附件' : '添加文档或图片'"
            :aria-label="uploading ? '正在上传附件' : '添加文档或图片'"
            @click="pickFiles"
          ><AppIcon :name="uploading ? 'clock' : 'clip'" :size="21" /></button>
          <span class="composer-status" role="status">{{ uploading ? '上传中…' : '' }}</span>
          <button v-if="store.streaming" class="icon-btn send-btn stop-btn" :disabled="stopping" aria-label="停止回答" title="停止回答" @click="stop"><AppIcon name="stop" :size="19" /></button>
          <button v-else class="icon-btn send-btn" :disabled="sendDisabled" aria-label="发送问题" title="发送问题" @click="send"><AppIcon name="up" :size="22" /></button>
        </div>
        </div>
      </div>
    </section>

    <el-dialog v-model="citationOpen" :title="`引用 [${active?.n ?? ''}]`" width="min(520px, calc(100% - 32px))" :close-on-press-escape="false">
      <p class="muted small" style="margin-top: 0">{{ active?.title || '来源记录' }}</p>
      <blockquote class="quote">{{ active?.quote || '（无摘录）' }}</blockquote>
      <template #footer>
        <RouterLink
          v-if="active?.itemId"
          :to="`/notes?focus=${active.itemId}`"
          class="btn"
          @click="active = null"
        >
          去看原文
        </RouterLink>
      </template>
    </el-dialog>

    <el-dialog v-model="previewOpen" title="图片预览" width="min(640px, calc(100% - 32px))" :close-on-press-escape="false">
      <img v-if="previewUrl" :src="previewUrl" class="preview-img" alt="附件图片预览" />
    </el-dialog>
  </div>
</template>

<style scoped>
.chat-navigation { display: none; }
.latest-message {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 44px;
  margin: 0 auto 8px;
  padding: 8px 16px;
  border: 1px solid var(--line);
  border-radius: 24px;
  background: var(--surface);
  color: var(--green);
  box-shadow: var(--shadow);
  cursor: pointer;
}
.ask {
  display: grid;
  grid-template-columns: 208px minmax(0, 1fr);
  gap: 14px;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  position: relative;
  background: var(--surface);
  color: var(--ink);
  isolation: isolate;
}

/* ---------- 历史会话 ---------- */
.rail {
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  overflow: hidden;
}
.new-chat {
  width: 100%;
  padding: 7px;
  font-size: 12.5px;
}
.session-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 2px 2px 4px;
}
.session {
  position: relative;
  padding: 10px 10px 8px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--surface);
  box-shadow: 0 1px 2px rgba(20, 30, 24, 0.04);
  cursor: pointer;
  transition: border-color 0.15s ease, background 0.15s ease, box-shadow 0.15s ease;
}
.session::before {
  content: '';
  position: absolute;
  left: -1px;
  top: 10px;
  bottom: 10px;
  width: 3px;
  border-radius: 3px;
  background: transparent;
}
.session:hover {
  border-color: var(--line-2);
  background: var(--surface-2);
  box-shadow: 0 3px 10px rgba(20, 30, 24, 0.06);
}
.session.on {
  border-color: color-mix(in srgb, var(--green) 42%, var(--line));
  background: var(--green-soft);
  box-shadow: 0 3px 10px rgba(31, 74, 48, 0.08);
}
.session.on::before {
  background: var(--green);
}
.s-body {
  display: block;
  width: 100%;
  min-width: 0;
  border: 0;
  background: none;
  color: inherit;
  text-align: left;
  padding: 0;
  cursor: pointer;
}
.s-title-row {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  min-width: 0;
}
.s-icon {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--muted);
}
.session.on .s-icon {
  color: var(--green);
}
.s-title {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.s-meta {
  display: block;
  font-size: 10.5px;
  color: var(--muted);
  margin-top: 5px;
  padding-right: 62px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.s-actions {
  display: flex;
  position: absolute;
  right: 7px;
  bottom: 5px;
  gap: 2px;
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.15s ease;
}
.session:hover .s-actions,
.session.on .s-actions {
  opacity: 1;
  pointer-events: auto;
}
.mini {
  border: none;
  background: none;
  color: var(--muted);
  cursor: pointer;
  font-size: 10.5px;
  padding: 2px 4px;
  border-radius: 4px;
}
.mini:hover {
  background: var(--surface-2);
  color: var(--green);
}
.mini.danger:hover {
  color: var(--danger);
}
.rail-pager {
  flex-shrink: 0;
  border-top: 1px solid var(--line);
  margin-top: 2px;
}
.empty-sessions {
  margin: 10px 6px;
}
@media (hover: none) {
  .s-actions {
    opacity: 1;
    pointer-events: auto;
  }
}

/* ---------- 对话区 ---------- */
.chat {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 12px 16px 14px;
  overflow: hidden;
}
.chat-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-bottom: 9px;
  border-bottom: 1px solid var(--line);
  flex-shrink: 0;
}
.chat-title {
  font-size: 13px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.thread {
  flex: 1;
  overflow-y: auto;
  padding: 12px 4px 4px 0;
  scroll-behavior: smooth;
}
.intro {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 6px;
  padding: 36px 16px 20px;
}
.intro-ico {
  width: 44px;
  height: 44px;
  border-radius: 13px;
  background: var(--green-soft);
  color: var(--green);
  display: grid;
  place-items: center;
  margin-bottom: 4px;
}
.intro-title {
  font-size: 15px;
  font-weight: 600;
}
.lead {
  margin: 0;
  font-size: 12.5px;
  color: var(--muted);
  max-width: 420px;
  line-height: 1.8;
}
.examples {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 8px;
  width: 100%;
  max-width: 560px;
  margin-top: 14px;
}
.example {
  text-align: left;
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: var(--r-sm);
  padding: 10px 12px;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--ink-2);
  transition: all 0.12s;
}
.example:hover {
  border-color: var(--green);
  color: var(--green);
  background: var(--green-soft);
}
.note {
  margin: 12px 0 0;
  line-height: 1.7;
}
.msg {
  margin-bottom: 16px;
  display: flex;
}
.msg.user {
  justify-content: flex-end;
}
.user-wrap {
  max-width: 88%;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 6px;
}
.bubble {
  border-radius: 14px;
  padding: 9px 14px;
  font-size: 13.5px;
  line-height: 1.8;
}
.user-bubble {
  background: var(--green);
  color: #fff;
  border-radius: 14px 14px 4px 14px;
  white-space: pre-wrap;
}
.scope-tag {
  font-size: 10.5px;
  color: var(--muted);
  background: var(--surface-2);
  border-radius: 12px;
  padding: 1px 8px;
}
.assistant {
  width: 100%;
}
.bot {
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 14px 14px 14px 4px;
  padding: 11px 14px;
  width: 100%;
  font-size: 13.5px;
  line-height: 1.8;
}
.bot-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 4px;
}
.thinking {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 12.5px;
}
.dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--muted);
  animation: blink 1.2s infinite;
}
.dot:nth-child(2) {
  animation-delay: 0.2s;
}
.dot:nth-child(3) {
  animation-delay: 0.4s;
}
@keyframes blink {
  0%,
  80%,
  100% {
    opacity: 0.25;
  }
  40% {
    opacity: 1;
  }
}
.token-line {
  margin-top: 6px;
}
/* 生成的文件已进资料库，这里只放一条轻量入口，不做第二套预览 */
.artifacts {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 10px;
}
.artifact-card {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface);
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
}
.artifact-card:hover {
  border-color: var(--green);
  background: var(--green-soft);
}
.artifact-card:focus-visible {
  outline: 2px solid var(--green);
  outline-offset: 2px;
}
.artifact-ico {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 9px;
  background: var(--green-soft);
  color: var(--green);
}
.artifact-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.artifact-title {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.artifact-meta {
  font-size: 11.5px;
  color: var(--muted);
}
.artifact-src {
  font-size: 11.5px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.artifact-go {
  flex-shrink: 0;
  font-size: 12px;
  color: var(--green);
}
/* token 数是内部开销，手机屏幕小，不作为阅读信息展示 */
@media (max-width: 860px) {
  .token-line {
    display: none;
  }
}

/* ---------- 附件 ---------- */
.att-row {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.att-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: 8px;
  padding: 3px 7px;
  font-size: 11.5px;
  max-width: 240px;
}
.att-chip.bad {
  border-color: var(--warn);
  background: var(--warn-soft);
}
.att-thumb {
  width: 64px;
  height: 64px;
  object-fit: cover;
  border-radius: 6px;
  cursor: zoom-in;
}
.att-badge {
  font-size: 9px;
  font-weight: 600;
  color: #fff;
  background: #5b6470;
  border-radius: 4px;
  padding: 2px 4px;
}
.att-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pending {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 8px;
}
.chip {
  display: flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 3px 6px;
  font-size: 11.5px;
  max-width: 240px;
  background: var(--surface);
}
.chip.bad {
  border-color: var(--warn);
  background: var(--warn-soft);
}
.chip-thumb {
  width: 28px;
  height: 28px;
  object-fit: cover;
  border-radius: 5px;
  cursor: zoom-in;
}
.chip-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chip-err {
  color: var(--warn);
  font-size: 10.5px;
}
.chip-x {
  border: none;
  background: none;
  cursor: pointer;
  color: var(--muted);
  font-size: 14px;
  line-height: 1;
  padding: 0 2px;
}
.chip-x:hover {
  color: var(--danger);
}

/* ---------- 输入区 ---------- */
.composer {
  flex-shrink: 0;
  padding-top: 10px;
  border-top: 1px solid var(--line);
}
.input-row {
  display: flex;
  gap: 8px;
  align-items: flex-end;
}
.attach {
  padding: 0;
  width: 40px;
  height: 40px;
  flex-shrink: 0;
}
.input-row textarea {
  resize: none;
  min-height: 40px;
  max-height: 160px;
  line-height: 1.6;
}
.err {
  color: var(--danger);
}
.quote {
  margin: 8px 0 0;
  padding: 10px 12px;
  border-left: 3px solid var(--gold);
  background: var(--gold-soft);
  border-radius: 0 6px 6px 0;
  font-size: 13px;
  line-height: 1.8;
  color: var(--ink);
}
.preview-img {
  max-width: 100%;
  border-radius: 8px;
  display: block;
  margin: 0 auto;
}

/* 聊天内容独立滚动，高度完全交由应用外壳分配。
   历史对话改为下拉浮层：对话区占满宽度，列表不再挤压布局或把输入框顶下去。 */
.ask { grid-template-columns: minmax(0, 1fr); gap: 0; }
.ask :is(button, select, textarea) { font-family: inherit; }
.ask button { touch-action: manipulation; }
.ask :is(button, select, textarea):focus-visible { outline: 2px solid var(--green); outline-offset: 3px; }
.ask button:disabled { opacity: 0.45; cursor: not-allowed; }

/* 历史对话：锚在顶栏按钮下方的下拉浮层 */
.rail {
  position: absolute;
  z-index: 30;
  top: 58px;
  left: 20px;
  width: min(340px, calc(100% - 40px));
  max-height: min(560px, calc(100% - 76px));
  padding: 10px;
  gap: 8px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface);
  box-shadow: 0 18px 44px -18px rgba(20, 40, 30, 0.32);
  opacity: 0;
  transform: translateY(-6px);
  pointer-events: none;
  transition: opacity 0.15s ease, transform 0.15s ease;
}
.rail.open { opacity: 1; transform: translateY(0); pointer-events: auto; }
.rail-head { display: flex; align-items: center; justify-content: space-between; padding: 2px 6px 6px; font-size: 13px; font-weight: 600; }
.rail-head > span { display: none; }
.new-chat { display: flex; align-items: center; justify-content: center; gap: 8px; min-height: 38px; font-size: 13px; border-radius: 10px; background: var(--green-soft); color: var(--green); }
.session-list { min-height: 0; overscroll-behavior: contain; gap: 4px; }
.session { padding: 6px 6px 4px; border-radius: 9px; margin-bottom: 0; }
.s-body { display: block; border: 0; background: none; color: inherit; width: 100%; min-width: 0; text-align: left; padding: 6px 6px 2px; cursor: pointer; border-radius: 7px; }
.s-title, .s-meta { display: block; }
.s-title { font-size: 12.5px; }
.s-meta { font-size: 11px; margin-top: 2px; }
.s-actions { display: flex; position: static; justify-content: flex-end; background: none; gap: 2px; opacity: 1; pointer-events: auto; }
.mini { min-height: 26px; font-size: 11px; padding: 3px 7px; }
.rail-pager { flex-shrink: 0; border-top: 1px solid var(--line); margin-top: 2px; }

.chat { min-height: 0; padding: 0 24px; }
.chat-head { min-height: 64px; padding: 10px 0; box-sizing: border-box; }
.head-title { flex: 1; min-width: 0; }
.chat-title { display: block; font-size: 16px; font-weight: 600; }
.head-subtitle { display: block; margin-top: 3px; color: var(--muted); font-size: 12px; }
.icon-btn { display: inline-flex; align-items: center; justify-content: center; width: 44px; height: 44px; padding: 0; flex-shrink: 0; border: 0; border-radius: 12px; color: var(--ink-2); background: transparent; cursor: pointer; }
.icon-btn:hover:not(:disabled) { background: var(--hover); }
.history-trigger {
  display: inline-flex; align-items: center; gap: 6px;
  height: 36px; padding: 0 10px; flex-shrink: 0;
  border: 1px solid var(--line); border-radius: 9px;
  background: var(--surface); color: var(--ink-2);
  font-size: 12.5px; cursor: pointer;
}
.history-trigger:hover, .history-trigger.on { border-color: var(--green); color: var(--green); background: var(--green-soft); }
.history-count { min-width: 18px; height: 18px; padding: 0 5px; border-radius: 9px; background: var(--green-soft); color: var(--green); font-size: 10px; line-height: 18px; text-align: center; }
.history-caret { opacity: 0.6; }
.history-close { display: none; }
.history-mask { display: none; }
.thread { min-height: 0; padding: 0 12px; overscroll-behavior: contain; scroll-behavior: auto; overflow-anchor: none; }
.thread-content { width: 100%; max-width: 780px; margin: 0 auto; padding: 32px 0 16px; box-sizing: border-box; overflow-wrap: anywhere; }
.intro { padding: 56px 12px 32px; gap: 14px; }
.intro-ico { width: 52px; height: 52px; border-radius: 18px; }
.intro-title { font-size: 26px; line-height: 1.5; margin: 0; letter-spacing: 0.02em; }
.lead { font-size: 14px; }
.examples { grid-template-columns: 1fr; max-width: 360px; margin-top: 12px; }
.example { font-size: 14px; min-height: 44px; border-radius: 14px; cursor: pointer; background: var(--surface-2); }
.msg { margin-bottom: 28px; }
.bubble { font-size: 15px; padding: 11px 16px; }
.user-bubble { background: var(--green-soft); color: var(--ink); border-radius: 18px 18px 5px 18px; }
.scope-tag { font-size: 12px; }
.bot { min-width: 0; box-sizing: border-box; border: 0; background: none; padding: 0; font-size: 15px; line-height: 1.85; }
.bot-head { margin-bottom: 8px; }
.bot-head .small { color: var(--green); font-weight: 600; font-size: 13px; }
.bot :deep(pre) { max-width: 100%; overflow-x: auto; }
.bot :deep(img) { max-width: 100%; }
.composer { border: 0; width: 100%; max-width: 804px; align-self: center; padding: 12px 12px 10px; box-sizing: border-box; }
.composer-box { padding: 12px 14px 10px; border: 1px solid var(--line); border-radius: 24px; background: var(--surface-2); box-shadow: 0 4px 18px rgb(24 45 40 / 3%); }
.composer-box:focus-within { border-color: var(--green); }
.composer-box textarea { display: block; width: 100%; box-sizing: border-box; border: 0; box-shadow: none; border-radius: 0; background: transparent; color: var(--ink); padding: 6px 2px 12px; resize: none; min-height: 44px; max-height: 160px; font-size: 16px; line-height: 1.6; }
.composer-box textarea:focus-visible { outline-offset: 0; }
.input-row { align-items: center; gap: 6px; }
/* 知识范围：轻量文字按钮，靠图标和箭头表达可切换，不再用白色胶囊压在输入框里 */
.scope-field {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
  max-width: 60%;
  height: 40px;
  padding: 0 8px;
  border-radius: 10px;
  color: var(--ink-2);
  transition: background 0.15s ease, color 0.15s ease;
}
.scope-field:hover { background: var(--hover); }
.scope-field:focus-within { background: var(--surface); color: var(--ink); }
.scope-field.is-scoped { color: var(--green); }
.scope-ico { flex-shrink: 0; opacity: 0.8; }
.scope-caret { flex-shrink: 0; opacity: 0.55; pointer-events: none; }
.scope-select {
  appearance: none;
  -webkit-appearance: none;
  min-width: 0;
  max-width: 100%;
  border: 0;
  padding: 0;
  background: transparent;
  color: inherit;
  font-family: inherit;
  font-size: 13px;
  font-weight: 500;
  line-height: 1;
  text-overflow: ellipsis;
}
.scope-select:focus-visible { outline: none; }
.composer-status { flex: 1; color: var(--muted); font-size: 12px; }
.send-btn { color: var(--surface); background: var(--green); border-radius: 50%; }
.send-btn:hover:not(:disabled) { background: var(--accent); }
.stop-btn { background: var(--ink-2); }
.pending { flex-wrap: nowrap; max-height: 94px; overflow: auto; padding-bottom: 4px; }
.chip { flex-shrink: 0; max-width: min(260px, 100%); font-size: 12px; }
.chip-name { min-width: 0; }
.chip-x { min-width: 44px; min-height: 44px; font-size: 20px; }
.att-thumb, .chip-thumb { outline-offset: 2px; }
.quote { font-size: 15px; overflow-wrap: anywhere; max-height: 55dvh; overflow-y: auto; }
.preview-img { max-height: 65dvh; object-fit: contain; }

@media (max-width: 860px) {
  /* isolation 会生成层叠上下文，抽屉要盖住底部导航就得把整层抬起来 */
  .ask { display: flex; gap: 0; position: relative; z-index: 1000; }
  .rail {
    position: fixed;
    inset: 0 auto 0 0;
    width: min(360px, 92%);
    max-height: none;
    height: 100dvh;
    padding-top: calc(16px + env(safe-area-inset-top, 0px));
    padding-bottom: calc(16px + env(safe-area-inset-bottom, 0px));
    z-index: 1101;
    box-shadow: 12px 0 40px rgb(24 45 40 / 12%);
    transform: translateX(-105%);
    visibility: hidden;
    transition: transform 0.22s ease, visibility 0.22s;
  }
  .rail.open { transform: translateX(0); visibility: visible; }
  .history-mask {
    display: block;
    position: fixed;
    inset: 0;
    z-index: 1100;
    border: 0;
    background: rgb(24 37 33 / 28%);
  }
  .history-trigger, .history-close { display: inline-flex; }
  .history-trigger { height: 44px; padding: 0 12px; }
  .scope-field { height: 44px; }
  .chat { flex: 1; padding: 0; }
  .chat-navigation { display: inline-flex; flex-shrink: 0; }
  .chat-head { padding: calc(6px + env(safe-area-inset-top, 0px)) max(8px, env(safe-area-inset-right, 0px)) 6px max(8px, env(safe-area-inset-left, 0px)); gap: 4px; }
  .history-trigger { width: 44px; padding: 0; justify-content: center; flex-shrink: 0; }
  .history-trigger > span, .history-caret { display: none; }
  .chat .head-subtitle { display: none; }
  .chat .head-title { min-width: 0; }
  .chat .scope-field { height: 44px; }
  .chat .scope-select { font-size: 16px; }
  .chat .composer textarea { font-size: 16px; line-height: 1.6; }
  .bot-head .mini { min-height: 44px; padding-inline: 12px; }
  .token-line { display: none; }
  .head-title { text-align: center; }
  .chat-title { font-size: 16px; }
  .head-subtitle { font-size: 11px; }
  .thread { padding: 0 18px; }
  .thread-content { padding-top: 24px; }
  .intro { padding: 28px 0 20px; }
  .intro-title { font-size: clamp(20px, 5.5vw, 25px); }
  .examples { grid-template-columns: 1fr; max-width: 320px; gap: 8px; }
  .example { padding: 12px 16px; }
  .user-wrap { max-width: 92%; }
  .bot { padding: 0; }
  .composer { padding: 8px 12px max(6px, env(safe-area-inset-bottom)); }
  .composer-box { padding: 10px 12px 8px; border-radius: 22px; }
  .scope-field { max-width: 58%; height: 38px; padding: 0 6px; }
  /* 次要控件保持紧凑；iOS 对 select 不触发输入框式缩放 */
  .scope-select { font-size: 13px; }
  .s-actions .mini { min-height: 44px; padding: 8px 12px; }
}

@media (max-width: 860px) and (max-height: 480px) {
  .head-subtitle { display: none; }
  .chat-head { padding-top: calc(2px + env(safe-area-inset-top, 0px)); padding-bottom: 2px; }
  .composer { padding-top: 4px; }
  .composer-box { padding-block: 4px; }
  .intro { padding-top: 12px; }
}

@media (prefers-reduced-motion: reduce) {
  .rail { transition: none; }
  .dot { animation: none; }
}
</style>
