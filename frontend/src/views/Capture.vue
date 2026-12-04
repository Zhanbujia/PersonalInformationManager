<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import AppIcon from '@/components/AppIcon.vue'
import { useItemsStore, captureItemsSession, isItemsSessionCurrent } from '@/stores/items'
import { getApiBase } from '@/api/endpoint'

const auth = useAuthStore()
const store = useItemsStore()
const router = useRouter()

const title = ref('')
const text = ref('')
const kind = ref('note')
const submitting = ref(false)
const submittedDraft = ref('')
const textarea = ref<HTMLTextAreaElement | null>(null)

const LEGACY_DRAFT_KEY = 'pim.capture.draft'
interface Draft {
  title: string
  text: string
  kind: string
  savedAt: number
  revision?: string
}
const ownerServer = ref('')
const conflictDraft = ref<Draft | null>(null)
let persistedRaw: string | null = null
let legacyKey = LEGACY_DRAFT_KEY
const tabId = crypto.randomUUID()
let draftSequence = 0
const titleExpanded = ref(false)
const hasContent = computed(() => title.value.length > 0 || text.value.length > 0)
const hasDraft = ref(false)
const draftTime = ref('')
const draftError = ref('')
const legacyAvailable = ref(false)
const legacyRaw = ref('')
const legacyIsBackup = ref(false)
const ownerId = ref<string | null>(null)
let persisted = ''
let storageBlocked = false
let disposed = false
const composing = ref(false)
const recoveryDrafts = new Map<string, Draft>()
const snapshot = () => JSON.stringify({ title: title.value, text: text.value, kind: kind.value })
const draftOwner = () => `${ownerServer.value}:${ownerId.value}`
const draftKey = () => ownerId.value ? `${LEGACY_DRAFT_KEY}:v2:${encodeURIComponent(ownerServer.value)}:${encodeURIComponent(ownerId.value)}` : null

function preserveConflict(raw: string | null): boolean {
  if (raw === persistedRaw) return false
  const key = draftKey()!
  const local: Draft = { title: title.value, text: text.value, kind: kind.value, savedAt: Date.now(), revision: `${tabId}:${++draftSequence}` }
  // 每个 tab 独立备份，不覆盖共享草稿；刷新后仍能手动导入这份副本。
  localStorage.setItem(`${key}:conflict:${tabId}`, JSON.stringify(local))
  conflictDraft.value = raw ? parseDraft(raw) : { title: '', text: '', kind: 'note', savedAt: Date.now() }
  reportDraftError('另一标签页已更新草稿。两份内容均保留，请明确选择后继续保存。')
  return true
}

function resolveDraftConflict(useLocal: boolean) {
  if (!conflictDraft.value) return
  try {
    const raw = localStorage.getItem(draftKey()!)
    // 决策期间另一页再更新时，重新展示最新冲突，不悄悄覆盖。
    const latest = raw ? parseDraft(raw) : null
    if ((latest?.revision ?? '') !== (conflictDraft.value.revision ?? '')) {
      preserveConflict(raw)
      return
    }
    if (raw) localStorage.setItem(`${draftKey()}:conflict:${crypto.randomUUID()}`, raw)
    localStorage.setItem(`${draftKey()}:conflict:${crypto.randomUUID()}`, JSON.stringify({ title: title.value, text: text.value, kind: kind.value, savedAt: Date.now() }))
    persistedRaw = raw
    if (!useLocal) applyDraft(conflictDraft.value)
    conflictDraft.value = null
    persisted = ''
    saveDraft(true)
  } catch { reportDraftError('冲突副本保存失败，两份内容尚未合并，请先复制备份。') }
}

function onDraftStorage(event: StorageEvent) {
  if (event.key !== draftKey() || event.storageArea !== localStorage) return
  try { preserveConflict(localStorage.getItem(draftKey()!)) }
  catch { reportDraftError('跨标签页草稿读取失败，请先复制当前内容备份。') }
}

function draftLabel(ts: number): string {
  return new Date(ts).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

function reportDraftError(message: string) {
  if (draftError.value !== message) ElMessage.error(message)
  draftError.value = message
}

function saveDraft(manual = false): boolean {
  const key = draftKey()
  if (!key) {
    if (hasContent.value) reportDraftError('未登录，草稿尚未保存。请先复制内容备份。')
    return !hasContent.value
  }
  if (storageBlocked) {
    reportDraftError('原草稿无法读取，为避免覆盖已停止自动保存。请复制当前内容备份后重新打开。')
    return false
  }
  if (conflictDraft.value) return false
  try { if (preserveConflict(localStorage.getItem(key))) return false }
  catch { reportDraftError('读取草稿版本失败，请先复制备份。'); return false }
  const current = snapshot()
  if (current === persisted && !draftError.value) {
    if (manual) ElMessage.success('草稿已保存到本机')
    return true
  }
  try {
    const savedAt = Date.now()
    // 空表单也写入快照，避免清空后离页又恢复旧内容。
    const raw = JSON.stringify({ title: title.value, text: text.value, kind: kind.value, savedAt, revision: `${tabId}:${++draftSequence}` })
    localStorage.setItem(`${key}:conflict:${tabId}`, raw)
    // localStorage 没有 CAS；独立 tab 副本确保即使同时写入也不会丢失任一份。
    if (preserveConflict(localStorage.getItem(key))) return false
    localStorage.setItem(key, raw)
    persistedRaw = raw
    persisted = current
    if (ownerId.value) recoveryDrafts.delete(draftOwner())
    hasDraft.value = hasContent.value
    draftTime.value = draftLabel(savedAt)
    draftError.value = ''
    if (manual) ElMessage.success('草稿已保存到本机')
    return true
  } catch {
    reportDraftError('草稿保存失败（存储不可用或已满），请重试或复制内容备份。')
    return false
  }
}

function parseDraft(raw: string): Draft {
  const draft = JSON.parse(raw)
  if (!draft || typeof draft.text !== 'string' || typeof draft.title !== 'string' ||
      !kinds.some((k) => k.value === draft.kind)) throw new Error('草稿格式无效')
  return { ...draft, savedAt: Number.isFinite(draft.savedAt) ? draft.savedAt : Date.now() }
}

function applyDraft(draft: Draft) {
  const wasRestoring = restoring
  restoring = true
  title.value = draft.title
  text.value = draft.text
  kind.value = draft.kind
  titleExpanded.value = !!draft.title
  hasDraft.value = hasContent.value
  draftTime.value = draftLabel(draft.savedAt)
  restoring = wasRestoring
}

function restoreDraft(): void {
  const key = draftKey()
  if (!key) return
  try {
    const raw = localStorage.getItem(key)
    persistedRaw = raw
    if (raw) applyDraft(parseDraft(raw))
    persisted = snapshot()
    const recovery = ownerId.value ? recoveryDrafts.get(draftOwner()) : undefined
    if (recovery) {
      applyDraft(recovery)
      draftError.value = '已恢复当前页面内未落盘的内容，请重试保存。'
    }
    const candidates = [`${key}:conflict:${tabId}`,
      ...Object.keys(localStorage).filter(k => k.startsWith(`${key}:conflict:`)),
      `${LEGACY_DRAFT_KEY}:${encodeURIComponent(ownerId.value!)}`, LEGACY_DRAFT_KEY]
    /**
     * 只提示「比当前草稿更新且内容不同」的备份。
     *
     * 每次编辑都会写一份本 tab 快照，若不比较时间，几天前的旧副本会一直被当成
     * 「旧版草稿」弹出来，用户反而容易把旧内容导回来。旧版无账号归属草稿没有
     * 可比时间，单独保留原来的提示。
     */
    const baseTime = raw ? (() => { try { return parseDraft(raw).savedAt } catch { return 0 } })() : 0
    const currentShape = snapshot()
    const backups = candidates
      .filter(k => k.startsWith(`${key}:conflict:`))
      .map(kap => {
        try {
          const draft = parseDraft(localStorage.getItem(kap) || '')
          return { kap, draft }
        } catch { return null }
      })
      .filter((x): x is { kap: string; draft: Draft } => !!x)
      .filter(x => x.draft.savedAt > baseTime
        && JSON.stringify({ title: x.draft.title, text: x.draft.text, kind: x.draft.kind }) !== currentShape)
      .sort((a, b) => b.draft.savedAt - a.draft.savedAt)
    const legacyCandidate = [`${LEGACY_DRAFT_KEY}:${encodeURIComponent(ownerId.value!)}`, LEGACY_DRAFT_KEY]
      .find(k => !!localStorage.getItem(k))
    if (backups.length) {
      legacyKey = backups[0]!.kap
      legacyIsBackup.value = true
    } else if (legacyCandidate) {
      legacyKey = legacyCandidate
      legacyIsBackup.value = false
    } else {
      legacyKey = LEGACY_DRAFT_KEY
      legacyIsBackup.value = false
    }
    legacyRaw.value = localStorage.getItem(legacyKey) || ''
    legacyAvailable.value = !!legacyRaw.value
  } catch {
    storageBlocked = true
    reportDraftError('读取草稿失败，原数据未覆盖。请勿清理浏览器数据，当前输入请另行备份。')
  }
}

function importLegacyDraft() {
  if (submitting.value || !ownerId.value) return
  const prompt = legacyIsBackup.value
    ? '当前内容会另存一份副本，然后用这份更新的本机备份替换编辑器。是否继续？'
    : '旧版草稿没有账号归属，仅在确认属于你时导入。当前编辑内容将被替换，是否继续？'
  if (!window.confirm(prompt)) return
  if (!saveDraft()) return
  try {
    const draft = parseDraft(legacyRaw.value)
    const previous = { title: title.value, text: text.value, kind: kind.value, savedAt: Date.now() }
    localStorage.setItem(`${draftKey()}:conflict:${crypto.randomUUID()}`, JSON.stringify(previous))
    applyDraft(draft)
    if (!saveDraft()) {
      applyDraft(previous)
      return
    }
    // 只有新账号草稿落盘成功后才删除旧数据。
    localStorage.removeItem(legacyKey)
    legacyAvailable.value = false
    ElMessage.success(legacyIsBackup.value ? '已恢复本机备份' : '旧版草稿已导入当前账号')
  } catch {
    reportDraftError('旧版草稿导入或清理失败，旧数据仍保留，请勿清理浏览器数据。')
  }
}

function clearDraft(ask = true): boolean {
  if (ask && !window.confirm('丢弃当前正文、标题和本机草稿？此操作无法撤销。')) return false
  const key = draftKey()
  try {
    if (conflictDraft.value || (key && preserveConflict(localStorage.getItem(key)))) return false
    if (key) {
      localStorage.removeItem(key)
      localStorage.removeItem(`${key}:conflict:${tabId}`)
    }
    persistedRaw = null
    if (ownerId.value) recoveryDrafts.delete(draftOwner())
  } catch {
    reportDraftError('草稿删除失败，内容仍保留，请重试。')
    return false
  }
  restoring = true
  title.value = ''
  text.value = ''
  kind.value = 'note'
  titleExpanded.value = false
  hasDraft.value = false
  draftTime.value = ''
  draftError.value = ''
  persisted = snapshot()
  storageBlocked = false
  restoring = false
  return true
}

// 同步监听保证切页、切后台及中文输入期间不依赖防抖定时器。
watch([title, text, kind], () => {
  if (!restoring) saveDraft()
}, { flush: 'sync' })
let restoring = false
watch(() => [auth.user?.id ?? null, getApiBase()] as const, ([id, server]) => {
  if (ownerId.value === id && ownerServer.value === server) return
  if (ownerId.value && !saveDraft()) {
    recoveryDrafts.set(draftOwner(), { title: title.value, text: text.value, kind: kind.value, savedAt: Date.now() })
    window.prompt('原账号草稿保存失败，请复制以下内容备份后再继续。不会将其写入新账号。', `${title.value}\n\n${text.value}`)
  }
  restoring = true
  ownerId.value = id
  ownerServer.value = server
  persistedRaw = null
  conflictDraft.value = null
  title.value = ''
  text.value = ''
  kind.value = 'note'
  titleExpanded.value = false
  hasDraft.value = false
  draftTime.value = ''
  draftError.value = ''
  legacyAvailable.value = false
  legacyRaw.value = ''
  legacyIsBackup.value = false
  storageBlocked = false
  persisted = snapshot()
  restoreDraft()
  restoring = false
}, { flush: 'sync' })

function beforeUnload(event: BeforeUnloadEvent) {
  if (!saveDraft() || submitting.value || uploading.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}
function onVisibilityChange() {
  if (document.visibilityState === 'hidden') saveDraft()
}
function onPageHide() { saveDraft() }

onBeforeRouteLeave(() => {
  if (submitting.value || uploading.value) {
    ElMessage.warning('正在提交或上传，请等待完成后再离开')
    return false
  }
  if (!saveDraft()) {
    if (!hasContent.value) return true
    return window.confirm('草稿尚未安全保存。请确认已经复制备份，仍要离开吗？原有草稿不会被删除。')
  }
  return true
})
onBeforeUnmount(() => {
  saveDraft()
  disposed = true
  window.removeEventListener('beforeunload', beforeUnload)
  window.removeEventListener('pagehide', onPageHide)
  window.removeEventListener('storage', onDraftStorage)
  document.removeEventListener('visibilitychange', onVisibilityChange)
})

const kinds = [
  { value: 'note', label: '备忘录', icon: 'pen', hint: '随手一句' },
  { value: 'idea', label: '想法', icon: 'spark', hint: '一个念头' },
  { value: 'link', label: '链接', icon: 'link', hint: '先存再说' },
  { value: 'todo', label: '待办', icon: 'todo', hint: '要做的事' },
]

/** 最近记的只显示文字记录：文件在资料库有自己的列表，两边不互相污染。 */
const recent = computed(() => store.list.filter((i) => i.kind !== 'file').slice(0, 5))
const canSubmit = computed(() => text.value.trim().length > 0 && ownerServer.value === getApiBase() && !!ownerId.value && !submitting.value && !uploading.value && !composing.value && !conflictDraft.value && snapshot() !== submittedDraft.value)
const activeKind = computed(() => kinds.find((k) => k.value === kind.value) ?? kinds[0])

const KIND_ICON: Record<string, string> = {
  note: 'pen',
  idea: 'spark',
  link: 'link',
  todo: 'todo',
}

onMounted(() => {
  store.filters = {}
  store.fetch(true).catch(() => void 0)
  restoring = true
  ownerId.value = auth.user?.id ?? null
  ownerServer.value = getApiBase()
  persisted = snapshot()
  restoreDraft()
  restoring = false
  window.addEventListener('beforeunload', beforeUnload)
  window.addEventListener('pagehide', onPageHide)
  window.addEventListener('storage', onDraftStorage)
  document.addEventListener('visibilitychange', onVisibilityChange)
})

async function submit() {
  if (!canSubmit.value || !ownerId.value) return
  const session = captureItemsSession()
  const submittedOwner = ownerId.value
  const submittedSnapshot = snapshot()
  saveDraft()
  submitting.value = true
  try {
    const created = await store.create(text.value, kind.value, title.value)
    if (disposed || ownerId.value !== submittedOwner || !isItemsSessionCurrent(session)) return
    if (created === null) {
      ElMessage.warning('这条之前记过了，草稿保留，已带你去原文')
      submitting.value = false
      if (store.lastDuplicate) await router.push(`/notes?focus=${store.lastDuplicate}`)
      return
    }
    submittedDraft.value = submittedSnapshot
    // 只清理本次提交的快照；账号切换或后续输入不能被异步响应清空。
    if (snapshot() === submittedSnapshot && !clearDraft(false)) {
      ElMessage.warning('记录已提交，但本机草稿未删除；请勿重复提交，可重试丢弃草稿')
    }
    ElMessage.success({ message: '已记下，正在后台整理', duration: 2200 })
    if (store.refreshError) ElMessage.warning(store.refreshError)
    submitting.value = false
    await nextTick()
    textarea.value?.focus()
  } catch (err) {
    if (!disposed && ownerId.value === submittedOwner && isItemsSessionCurrent(session)) {
      saveDraft()
      ElMessage.error(`${(err as Error).message || '提交失败'}；内容仍保留，可稍后重试`)
    }
  } finally {
    submitting.value = false
  }
}

const fileInput = ref<HTMLInputElement | null>(null)
const uploading = ref(false)
const accept =
  '.pdf,.docx,.xlsx,.pptx,.txt,.md,.markdown,.csv,.tsv,.json,.log,.yaml,.yml,.html,.htm,.xml,.png,.jpg,.jpeg,.webp,.gif,.bmp,.heic,.heif'

function pickFile() {
  if (!uploading.value && !submitting.value && ownerId.value) fileInput.value?.click()
}

async function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = '' // 清空，允许再次选择同一个文件
  if (!file || uploading.value || submitting.value || !ownerId.value) return
  const extension = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()
  if (!accept.split(',').includes(extension)) {
    ElMessage.error('暂不支持该文件格式，请选择支持的文档或图片')
    return
  }
  const session = captureItemsSession()
  const uploadOwner = ownerId.value
  saveDraft()
  uploading.value = true
  try {
    const created = await store.upload(file)
    if (disposed || ownerId.value !== uploadOwner || !isItemsSessionCurrent(session)) return
    if (created === null) {
      uploading.value = false
      ElMessage.warning('这个文件之前上传过了，已带你去原记录')
      if (store.lastDuplicate) {
        router.push({ name: 'library', query: { open: store.lastDuplicate } })
      }
      return
    }
    ElMessage.success(/\.(png|jpe?g|webp|gif|bmp|heic|heif)$/i.test(file.name)
      ? '图片已存入资料库（暂不支持 OCR 文字抽取）'
      : '文件已存入资料库，正在后台解析和整理')
    if (store.refreshError) ElMessage.warning(store.refreshError)
  } catch (err) {
    ElMessage.error((err as Error).message)
  } finally {
    uploading.value = false
  }
}

function onKeydown(e: KeyboardEvent) {
  // Ctrl/Cmd + Enter 提交：记东西的人大多在键盘上
  if (!e.isComposing && !composing.value && (e.metaKey || e.ctrlKey) && e.key === 'Enter') {
    e.preventDefault()
    submit()
  }
}

function statusLabel(s: string) {
  return { pending: '整理中', running: '整理中', failed: '整理失败', done: '', skipped: '' }[s] ?? s
}

function relTime(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime()
  const min = Math.floor(diff / 60000)
  if (min < 1) return '刚刚'
  if (min < 60) return `${min} 分钟前`
  const h = Math.floor(min / 60)
  if (h < 24) return `${h} 小时前`
  const d = Math.floor(h / 24)
  if (d < 30) return `${d} 天前`
  return new Date(iso).toLocaleDateString('zh-CN')
}
</script>

<template>
  <div class="page capture-grid">
    <div class="composer-wrap">
      <div class="card composer">
        <div class="composer-head">
          <span class="prompt-ico"><AppIcon :name="activeKind.icon" :size="17" /></span>
          <div>
            <div class="prompt-title">{{ activeKind.label }} · {{ activeKind.hint }}</div>
            <div class="prompt-sub tiny muted">不用整理格式，写完交给后台分类</div>
          </div>
        </div>

        <button class="title-toggle" type="button" :aria-expanded="titleExpanded" aria-controls="capture-title" :disabled="submitting" @click="titleExpanded = !titleExpanded">
          {{ titleExpanded ? '收起标题' : title ? `标题：${title}` : '添加标题（可选）' }}
          <span aria-hidden="true">{{ titleExpanded ? '−' : '+' }}</span>
        </button>
        <label v-show="titleExpanded" id="capture-title" class="title-field">
          <span class="title-label">标题</span>
          <input
            v-model="title"
            :readonly="submitting"
            @input="title = ($event.target as HTMLInputElement).value"
            @compositionstart="composing = true"
            @compositionend="composing = false"
            type="text"
            maxlength="60"
            placeholder="手填一个标题；留空则整理后自动生成"
            aria-label="标题（可选）"
            @keydown="onKeydown"
          />
          <span class="tiny muted title-hint">可留空</span>
        </label>

        <textarea
          ref="textarea"
          v-model="text"
          :readonly="submitting"
          @input="text = ($event.target as HTMLTextAreaElement).value"
          @compositionstart="composing = true"
          @compositionend="composing = false"
          :aria-busy="submitting"
          rows="7"
          :placeholder="
            kind === 'todo'
              ? '例如：明天下午三点前把季度报表发给张经理'
              : kind === 'link'
                ? '粘贴一个链接，顺手写一句为什么想存它…'
                : '一句想法、一段摘录、一件要做的事……直接写下来。'
          "
          aria-label="写点什么"
          @keydown="onKeydown"
        />

        <div class="type-row">
          <button
            v-for="k in kinds"
            :key="k.value"
            class="type-chip"
            :class="{ active: kind === k.value }"
            :aria-pressed="kind === k.value"
            :disabled="submitting"
            type="button"
            @click="((kind = k.value), textarea?.focus())"
          >
            <AppIcon :name="k.icon" :size="14" />
            {{ k.label }}
          </button>
        </div>

        <div class="draft-status" :class="{ 'save-error': draftError }" :role="draftError ? 'alert' : 'status'" aria-live="polite">
          <span>{{ draftError || (submitting ? '正在记下，请稍候…' : hasDraft ? `已自动保存到本机 · ${draftTime}` : '正文必填 · 标题可选 · 草稿仅存本机') }}</span>
          <button v-if="draftError" class="more" type="button" @click="saveDraft(true)">重试保存</button>
        </div>
        <div v-if="conflictDraft" class="legacy-draft" role="alert">
          <span>本页内容保留在编辑框；另一标签页版本：</span>
          <pre style="white-space: pre-wrap; overflow-wrap: anywhere; max-width: 100%">{{ conflictDraft.title }}\n{{ conflictDraft.text }}</pre>
          <button class="btn" type="button" @click="resolveDraftConflict(true)">保留本页版本（另一份留作副本）</button>
          <button class="btn" type="button" @click="resolveDraftConflict(false)">使用另一版本（本页留作副本）</button>
        </div>
        <div v-if="store.refreshError" class="legacy-draft" role="status">
          {{ store.refreshError }} <button class="btn" type="button" @click="store.fetch(true).then(() => store.refreshError = '', () => undefined)">只刷新列表</button>
        </div>
        <div v-if="legacyAvailable" class="legacy-draft">
          <span>{{ legacyIsBackup ? '发现比当前更新的本机备份，可恢复查看。' : '发现旧版无账号归属草稿，确认属于你后可导入。' }}</span>
          <button class="btn" type="button" :disabled="submitting" @click="importLegacyDraft">{{ legacyIsBackup ? '恢复这份备份' : '导入旧草稿' }}</button>
        </div>
        <div class="editor-foot">
          <span class="tiny muted keyboard-hint">Ctrl / Cmd + Enter 提交</span>
          <div class="foot-right">
            <button v-if="hasDraft || hasContent || draftError" class="btn draft-discard" type="button" :disabled="submitting" title="丢弃暂存并清空当前内容" @click="clearDraft()">
              丢弃暂存
            </button>
            <button class="btn draft-btn" type="button" :disabled="submitting" title="暂存当前内容，下次打开可继续写" @click="saveDraft(true)">
              <AppIcon name="clip" :size="14" />
              暂存
            </button>
            <button class="btn file-btn" type="button" :disabled="uploading || submitting || !ownerId" @click="pickFile">
              <AppIcon name="upload" :size="14" />
              {{ uploading ? '上传中…' : '上传文件 → 资料库' }}
            </button>
            <button class="btn primary" :disabled="!canSubmit" @click="submit">
              {{ submitting ? '记下中…' : '记下' }}
              <AppIcon name="send" :size="14" />
            </button>
          </div>
          <input ref="fileInput" type="file" :accept="accept" hidden @change="onFileChange" />
        </div>
      </div>

      <p class="file-note tiny muted">
        <AppIcon name="folder" :size="13" />
        文字进「备忘录」，文档 / 图片进「资料库」；图片暂不做 OCR 文字抽取。
      </p>
    </div>

    <aside class="side">
      <section class="card flush recent">
        <div class="recent-head">
          <div>
            <h2>最近记的</h2>
            <span class="tiny muted">只显示文字记录</span>
          </div>
          <button class="more" @click="router.push('/notes')">全部 →</button>
        </div>

        <div v-if="!recent.length" class="empty">
          <div class="empty-ico"><AppIcon name="pen" :size="20" /></div>
          <div class="empty-title">还没有备忘录</div>
          <div class="empty-hint">左边写一句试试，几秒后就会出现在这里。</div>
        </div>

        <ul v-else class="list">
          <li
            v-for="item in recent"
            :key="item.id"
            class="list-row rec-row"
            @click="router.push(`/notes?focus=${item.id}`)"
          >
            <span class="rec-ico"><AppIcon :name="KIND_ICON[item.kind] || 'dot'" :size="15" /></span>
            <span class="row-main">
              <span class="row-title">{{ item.title || item.bodyMd.slice(0, 40) || '（无标题）' }}</span>
              <span class="row-meta">
                <span>{{ relTime(item.capturedAt) }}</span>
                <span v-if="statusLabel(item.analysisStatus)" class="pending">
                  · {{ statusLabel(item.analysisStatus) }}
                </span>
              </span>
            </span>
            <AppIcon name="right" :size="14" class="rec-arrow" />
          </li>
        </ul>
      </section>

      <div class="card card-pad capture-tips">
        <div class="section-head"><h2>记完会发生什么</h2></div>
        <ul class="tips">
          <li><span class="dot ok" />自动分类、打标签；标题留空才自动生成</li>
          <li><span class="dot ok" />抽成可检索的片段，问答时能引用</li>
          <li><span class="dot ok" />含"要做的事"会自动变成待办</li>
          <li><span class="dot" />手填的标题不会被覆盖；手改过的内容也一样</li>
        </ul>
      </div>
    </aside>
  </div>
</template>

<style scoped>
.capture-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.5fr) minmax(300px, 1fr);
  gap: 16px;
  align-items: start;
}
.composer-wrap {
  min-width: 0;
}
.composer {
  padding: 18px 20px 16px;
}
.composer-head {
  display: flex;
  align-items: center;
  gap: 11px;
  margin-bottom: 12px;
}
.prompt-ico {
  width: 34px;
  height: 34px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  border-radius: 10px;
  background: var(--green-soft);
  color: var(--green);
}
.prompt-title {
  font-size: 13.5px;
  font-weight: 600;
}
.prompt-sub {
  margin-top: 1px;
}
.title-toggle {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  max-width: 100%;
  min-height: 44px;
  padding: 6px 0;
  border: 0;
  background: transparent;
  color: var(--ink-2);
  font-size: 13px;
  overflow-wrap: anywhere;
  text-align: left;
}
.draft-status {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 12px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}
.save-error { color: var(--danger); }
.save-error .more { color: inherit; flex-shrink: 0; min-height: 44px; }
.legacy-draft {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
  font-size: 12px;
  color: var(--ink-2);
}
.composer button:focus-visible {
  outline: 2px solid var(--green);
  outline-offset: 3px;
}
.composer button:disabled { cursor: not-allowed; opacity: 0.55; }
.title-field {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}
.title-label {
  flex-shrink: 0;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink-2);
}
.title-field input {
  flex: 1;
  min-width: 0;
  height: 38px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  padding: 0 12px;
  font-size: 14px;
  color: var(--ink);
  background: var(--surface-2);
  transition: border-color 0.15s, background 0.15s;
}
.title-field input::placeholder {
  color: var(--muted);
}
.title-field input:focus {
  outline: none;
  border-color: var(--green);
  background: var(--surface);
}
.title-hint {
  flex-shrink: 0;
}
.composer textarea {
  display: block;
  width: 100%;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  padding: 14px 15px;
  min-height: 210px;
  font-size: 15px;
  line-height: 1.8;
  resize: vertical;
  background: var(--surface-2);
  transition: border-color 0.15s, background 0.15s;
}
.composer textarea::placeholder {
  color: var(--muted);
}
.composer textarea:focus {
  outline: none;
  border-color: var(--green);
  background: var(--surface);
}
.type-row {
  display: flex;
  gap: 7px;
  align-items: center;
  flex-wrap: wrap;
  margin-top: 14px;
}
.type-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 36px;
  padding: 6px 13px;
  border: 1px solid var(--line);
  border-radius: 20px;
  background: var(--surface);
  color: var(--muted);
  font-size: 12.5px;
  transition: all 0.12s;
}
.type-chip:hover {
  border-color: var(--green);
  color: var(--green);
}
.type-chip.active {
  background: var(--green-soft);
  border-color: var(--green-soft);
  color: var(--green);
  font-weight: 600;
}
.editor-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
  flex-wrap: wrap;
}
.foot-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.draft-btn {
  color: var(--ink-2);
  border-color: var(--line);
}
.draft-btn:hover:not(:disabled) {
  border-color: var(--green);
  color: var(--green);
  background: var(--green-soft);
}
.draft-discard {
  color: var(--muted);
  border-color: transparent;
  padding-inline: 8px;
}
.draft-discard:hover:not(:disabled) {
  color: var(--danger);
  background: transparent;
}
.file-btn {
  border-style: dashed;
  color: var(--muted);
}
.file-btn:hover:not(:disabled) {
  border-style: dashed;
}
.file-note {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 10px 2px 0;
}

.side {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}
.tips {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.tips li {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 12.5px;
  color: var(--ink-2);
  line-height: 1.7;
}
.tips li .dot {
  margin-top: 8px;
}

.recent-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 14px 16px 10px;
}
.recent-head h2 {
  font-size: 13.5px;
}
.recent-head .tiny {
  display: block;
  margin-top: 2px;
}
.more {
  border: none;
  background: none;
  color: var(--muted);
  font-size: 12px;
  padding: 2px;
}
.more:hover {
  color: var(--green);
}
/* ul 默认有 40px 左内边距，不重置会让「最近记的」整块文字往右缩一截 */
.recent .list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.rec-row {
  cursor: pointer;
  padding: 11px 16px;
  display: flex;
  align-items: center;
  gap: 10px;
}
.rec-ico {
  width: 28px;
  height: 28px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  border-radius: 8px;
  background: var(--surface-2);
  color: var(--muted);
}
.row-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.row-title {
  font-size: 13px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.row-meta {
  font-size: 11px;
  color: var(--muted);
  display: flex;
  gap: 4px;
}
.rec-arrow {
  color: var(--muted);
  flex-shrink: 0;
}
.pending {
  color: var(--warn);
}

@media (max-width: 1020px) {
  .capture-grid {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 860px) {
  .hide-sm,
  .keyboard-hint {
    display: none;
  }
  .capture-grid,
  .side {
    gap: 12px;
    min-width: 0;
  }
  .composer {
    display: flex;
    flex-direction: column;
    padding: 14px;
    min-width: 0;
    background: linear-gradient(165deg, var(--surface), var(--surface-2));
  }
  .composer-head { order: 0; margin-bottom: 4px; }
  .prompt-sub { display: none; }
  .title-toggle { order: 1; width: 100%; }
  .composer textarea { order: 2; }
  .title-field { order: 3; margin: 12px 0 0; }
  .type-row { order: 4; }
  .draft-status { order: 5; }
  .legacy-draft { order: 6; }
  .editor-foot { order: 7; }
  .title-field {
    gap: 8px;
  }
  .title-field input {
    height: 44px;
    font-size: 16px;
  }
  .title-hint {
    display: none;
  }
  .composer textarea {
    min-height: 240px;
    height: 42dvh;
    max-height: none;
    box-sizing: border-box;
    scroll-margin-block: 16px;
    font-size: 16px;
    line-height: 1.75;
  }
  .type-row {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 2px;
    margin-top: 10px;
    padding: 3px;
    border-radius: 12px;
    background: var(--surface-2);
  }
  .type-chip {
    justify-content: center;
    gap: 4px;
    min-width: 0;
    min-height: 44px;
    padding: 4px 2px;
    border-color: transparent;
    border-radius: 9px;
    background: transparent;
    font-size: 12px;
  }
  .type-chip.active { background: var(--surface); border-color: var(--line); }
  .editor-foot {
    margin-top: 12px;
    padding-top: 12px;
    justify-content: flex-end;
  }
  .foot-right {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
    width: 100%;
  }
  .foot-right .btn {
    justify-content: center;
    min-width: 0;
    min-height: 44px;
    padding: 8px;
    white-space: normal;
  }
  .foot-right .primary { grid-column: 2; grid-row: 1; }
  .draft-btn { grid-column: 1; grid-row: 1; }
  .file-btn { grid-column: 1; grid-row: 2; font-size: 12px; }
  .draft-discard { grid-column: 2; grid-row: 2; font-size: 12px; }
  .editor-foot {
    position: sticky;
    bottom: 0;
    z-index: 2;
    padding-bottom: 6px;
    background: var(--surface);
    border-radius: 0 0 10px 10px;
  }
  .file-note {
    font-size: 11px;
  }
  .recent {
    order: -1;
  }
  .capture-tips {
    background: transparent;
    border: 0;
    border-top: 1px solid var(--line);
    border-radius: 0;
    box-shadow: none;
    padding: 12px 2px;
  }
  .tips {
    gap: 5px;
  }
  .rec-row .row-title {
    overflow-wrap: anywhere;
  }
  .recent-head .more {
    min-height: 44px;
    min-width: 44px;
  }
}
</style>
