<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import { useItemsStore } from '@/stores/items'

const store = useItemsStore()
const router = useRouter()

const title = ref('')
const text = ref('')
const kind = ref('note')
const submitting = ref(false)
const textarea = ref<HTMLTextAreaElement | null>(null)

/** 暂存：只放 localStorage，不入库——避免产生"假记录"，刷新/重开页面仍可继续写。 */
const DRAFT_KEY = 'pim.capture.draft'
interface Draft {
  title: string
  text: string
  kind: string
  savedAt: number
}
/** 有暂存且尚未被处理时为 true，用于展示"丢弃"入口 */
const hasDraft = ref(false)
const draftTime = ref('')

function draftLabel(ts: number): string {
  const d = new Date(ts)
  const today = new Date()
  const sameDay = d.toDateString() === today.toDateString()
  const hh = String(d.getHours()).padStart(2, '0')
  const mm = String(d.getMinutes()).padStart(2, '0')
  return sameDay ? `今天 ${hh}:${mm}` : `${d.getMonth() + 1}/${d.getDate()} ${hh}:${mm}`
}

function saveDraft(): void {
  if (!text.value.trim() && !title.value.trim()) {
    ElMessage.info('还没有可暂存的内容')
    return
  }
  const draft: Draft = { title: title.value, text: text.value, kind: kind.value, savedAt: Date.now() }
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify(draft))
    hasDraft.value = true
    draftTime.value = draftLabel(draft.savedAt)
    ElMessage.success({ message: '已暂存，下次打开可继续写', duration: 2000 })
  } catch {
    ElMessage.error('暂存失败，浏览器存储不可用')
  }
}

function clearDraft(alsoClearForm = false): void {
  localStorage.removeItem(DRAFT_KEY)
  hasDraft.value = false
  draftTime.value = ''
  if (alsoClearForm) {
    title.value = ''
    text.value = ''
  }
}

function restoreDraft(): void {
  try {
    const raw = localStorage.getItem(DRAFT_KEY)
    if (!raw) return
    const draft = JSON.parse(raw) as Draft
    if (typeof draft.text !== 'string' || typeof draft.title !== 'string') return
    if (!draft.text.trim() && !draft.title.trim()) return
    title.value = draft.title
    text.value = draft.text
    if (kinds.some((k) => k.value === draft.kind)) kind.value = draft.kind
    hasDraft.value = true
    draftTime.value = draftLabel(draft.savedAt || Date.now())
    ElMessage.info({ message: `已恢复 ${draftTime.value} 的暂存`, duration: 2600 })
  } catch {
    // 坏数据直接忽略，不阻断页面
  }
}

const kinds = [
  { value: 'note', label: '备忘录', icon: 'pen', hint: '随手一句' },
  { value: 'idea', label: '想法', icon: 'spark', hint: '一个念头' },
  { value: 'link', label: '链接', icon: 'link', hint: '先存再说' },
  { value: 'todo', label: '待办', icon: 'todo', hint: '要做的事' },
]

/** 最近记的只显示文字记录：文件在资料库有自己的列表，两边不互相污染。 */
const recent = computed(() => store.list.filter((i) => i.kind !== 'file').slice(0, 5))
const canSubmit = computed(() => text.value.trim().length > 0 && !submitting.value)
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
  restoreDraft()
})

async function submit() {
  if (!canSubmit.value) return
  submitting.value = true
  try {
    const created = await store.create(text.value, kind.value, title.value)
    if (created === null) {
      ElMessage.warning('这条之前记过了，已带你去原文')
      if (store.lastDuplicate) router.push(`/notes?focus=${store.lastDuplicate}`)
      return
    }
    text.value = ''
    title.value = ''
    clearDraft()
    ElMessage.success({
      message: '已记下，正在后台整理',
      duration: 2200,
    })
    await nextTick()
    textarea.value?.focus()
  } catch (err) {
    ElMessage.error((err as Error).message)
  } finally {
    submitting.value = false
  }
}

const fileInput = ref<HTMLInputElement | null>(null)
const uploading = ref(false)
const accept =
  '.pdf,.docx,.xlsx,.pptx,.txt,.md,.markdown,.csv,.tsv,.json,.log,.yaml,.yml,.html,.htm,.xml'

function pickFile() {
  if (!uploading.value) fileInput.value?.click()
}

async function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = '' // 清空，允许再次选择同一个文件
  if (!file) return
  uploading.value = true
  try {
    const created = await store.upload(file)
    if (created === null) {
      ElMessage.warning('这个文件之前上传过了，已带你去原记录')
      if (store.lastDuplicate) {
        router.push({ name: 'library', query: { open: store.lastDuplicate } })
      }
      return
    }
    ElMessage.success('文件已存入资料库，正在后台解析和整理')
  } catch (err) {
    ElMessage.error((err as Error).message)
  } finally {
    uploading.value = false
  }
}

function onKeydown(e: KeyboardEvent) {
  // Ctrl/Cmd + Enter 提交：记东西的人大多在键盘上
  if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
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

        <label class="title-field">
          <span class="title-label">标题</span>
          <input
            v-model="title"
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
            @click="((kind = k.value), textarea?.focus())"
          >
            <AppIcon :name="k.icon" :size="14" />
            {{ k.label }}
          </button>
        </div>

        <div class="editor-foot">
          <span class="tiny muted keyboard-hint">
            ⌘/Ctrl + Enter 提交
            <template v-if="hasDraft"> · 有暂存（{{ draftTime }}）</template>
          </span>
          <div class="foot-right">
            <button v-if="hasDraft" class="btn draft-discard" type="button" title="丢弃暂存并清空当前内容" @click="clearDraft(true)">
              丢弃暂存
            </button>
            <button class="btn draft-btn" type="button" :disabled="submitting" title="暂存当前内容，下次打开可继续写" @click="saveDraft">
              <AppIcon name="clip" :size="14" />
              暂存
            </button>
            <button class="btn file-btn" type="button" :disabled="uploading" @click="pickFile">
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
        文字会进「备忘录」，文档 / 图片会进「资料库」，互不打乱。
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
    padding: 14px;
    min-width: 0;
  }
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
    min-height: 180px;
    height: 30dvh;
    max-height: 360px;
    font-size: 16px;
    line-height: 1.75;
  }
  .type-row {
    gap: 6px;
    margin-top: 12px;
  }
  .type-chip {
    min-height: 44px;
  }
  .editor-foot {
    margin-top: 12px;
    padding-top: 12px;
    justify-content: flex-end;
  }
  .foot-right {
    width: 100%;
    justify-content: space-between;
  }
  .foot-right .btn {
    min-height: 44px;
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
