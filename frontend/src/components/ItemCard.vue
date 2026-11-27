<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { Item } from '@/types'
import AppIcon from '@/components/AppIcon.vue'
import { useItemsStore } from '@/stores/items'

const props = withDefaults(
  defineProps<{
    item: Item
    expanded?: boolean
    view?: 'sticky' | 'list'
    /** card=网格里的摘要卡；detail=抽屉里的详情/编辑体 */
    mode?: 'card' | 'detail'
    /** 点击摘要卡时交给父级开抽屉，而不是原地撑开网格 */
    drawer?: boolean
    /** 当前正在右侧抽屉中打开的备忘录 */
    active?: boolean
  }>(),
  { expanded: false, view: 'sticky', mode: 'card', drawer: false, active: false },
)

const emit = defineEmits<{
  (e: 'delete', id: string): void
  (e: 'reanalyze', id: string): void
  (e: 'open', id: string): void
}>()
const store = useItemsStore()

const open = ref(props.expanded ?? false)
watch(
  () => props.expanded,
  (v) => (open.value = v),
)

// ---------- 编辑 ----------
const editing = ref(false)
const saving = ref(false)
const editTitleEl = ref<HTMLInputElement | null>(null)
const draftTitle = ref('')
const draftBody = ref('')
const draftKind = ref('note')
const draftTags = ref('')

const kindOptions = [
  { value: 'note', label: '备忘录' },
  { value: 'idea', label: '想法' },
  { value: 'link', label: '链接' },
  { value: 'todo', label: '待办' },
]

const draftTagList = computed(() =>
  [...new Set(draftTags.value.split(/[,，]/).map((t) => t.trim()).filter(Boolean))],
)
const normalizedDraftBody = computed(() => draftBody.value.trim())
const bodyChanged = computed(() => normalizedDraftBody.value !== props.item.bodyMd.trim())
const draftTagKey = computed(() => [...draftTagList.value].sort().join('\u0000'))
const savedTagKey = computed(() => [...props.item.tags].sort().join('\u0000'))
const dirty = computed(
  () =>
    draftTitle.value.trim() !== (props.item.title ?? '').trim() ||
    normalizedDraftBody.value !== props.item.bodyMd.trim() ||
    draftKind.value !== props.item.kind ||
    draftTagKey.value !== savedTagKey.value,
)
const canSave = computed(() => !saving.value && !!normalizedDraftBody.value && dirty.value)

function syncDraft(): void {
  draftTitle.value = props.item.title ?? ''
  draftBody.value = props.item.bodyMd
  draftKind.value = props.item.kind
  draftTags.value = [...props.item.tags].join(', ')
}

async function startEdit(): Promise<void> {
  syncDraft()
  open.value = true
  editing.value = true
  await nextTick()
  const el = editTitleEl.value
  el?.focus()
  el?.select()
}

function toggleOpen(): void {
  // 编辑中不允许点卡片收起，避免用户误以为草稿已经保存
  if (editing.value) return
  if (props.drawer) {
    emit('open', props.item.id)
    return
  }
  open.value = !open.value
}

// 父级抽屉在关闭前可用它判断是否有未保存草稿
defineExpose({ isDirty: () => editing.value && dirty.value })

async function cancelEdit(): Promise<void> {
  if (dirty.value) {
    try {
      await ElMessageBox.confirm('放弃本次修改？未保存的内容不会保留。', '放弃编辑', {
        confirmButtonText: '放弃修改',
        cancelButtonText: '继续编辑',
      })
    } catch {
      return
    }
  }
  editing.value = false
  syncDraft()
}

async function saveEdit(): Promise<void> {
  if (!normalizedDraftBody.value) {
    ElMessage.warning('正文不能为空')
    return
  }
  if (!dirty.value) {
    editing.value = false
    return
  }
  saving.value = true
  const bodyWillChange = bodyChanged.value
  const patch: Partial<Pick<Item, 'title' | 'bodyMd' | 'kind' | 'tags'>> = {}
  const nextTitle = draftTitle.value.trim()
  // 正文改动会触发重新整理；顺手带上当前标题，避免用户只改正文时标题被模型悄悄改掉
  if (nextTitle !== (props.item.title ?? '').trim() || (bodyWillChange && nextTitle)) {
    patch.title = nextTitle
  }
  if (bodyWillChange) patch.bodyMd = normalizedDraftBody.value
  if (draftKind.value !== props.item.kind) patch.kind = draftKind.value
  if (draftTagKey.value !== savedTagKey.value) {
    patch.tags = draftTagList.value
  }
  try {
    await store.patch(props.item.id, patch)
    editing.value = false
    ElMessage.success(bodyWillChange ? '已保存，正在重新整理' : '已保存')
  } catch (e) {
    const msg = e instanceof Error ? e.message : '保存失败，请稍后重试'
    ElMessage.error(msg)
  } finally {
    saving.value = false
  }
}

const KIND_META: Record<string, { label: string; icon: string }> = {
  note: { label: '备忘录', icon: 'pen' },
  idea: { label: '想法', icon: 'spark' },
  link: { label: '链接', icon: 'link' },
  todo: { label: '待办', icon: 'todo' },
}
const kindMeta = computed(() => KIND_META[props.item.kind] ?? { label: props.item.kind, icon: 'dot' })

const statusText = computed(
  () =>
    ({
      pending: '整理中',
      running: '整理中',
      failed: '整理失败',
      done: '',
      skipped: '',
    })[props.item.analysisStatus] ?? '',
)

/** 用后端算好的 start/end 切出高亮片段。
 *  偏移量来自服务端，前端不再自己找字符串——两边各算一次必然对不齐。 */
const bodySegments = computed(() => {
  const spans = props.item.analysis?.keyPoints ?? []
  const text = props.item.bodyMd
  if (!spans.length || !text) return [{ text, mark: false }]

  const valid = spans
    .filter((s) => s.start >= 0 && s.end <= text.length && s.start < s.end)
    .sort((a, b) => a.start - b.start)

  const segments: { text: string; mark: boolean }[] = []
  let cursor = 0
  for (const s of valid) {
    if (s.start < cursor) continue // 重叠片段跳过，避免切乱
    if (s.start > cursor) segments.push({ text: text.slice(cursor, s.start), mark: false })
    segments.push({ text: text.slice(s.start, s.end), mark: true })
    cursor = s.end
  }
  if (cursor < text.length) segments.push({ text: text.slice(cursor), mark: false })
  return segments
})

/** 便签正面的摘要：优先用模型总结，没有就用原文前 110 字。 */
const excerpt = computed(() => {
  const summary = props.item.analysis?.summary?.trim()
  if (summary) return summary
  const text = props.item.bodyMd.replace(/[#>*`_\[\]]/g, '').replace(/\s+/g, ' ').trim()
  return text.length > 110 ? `${text.slice(0, 110)}…` : text
})

/** 有些标题就是正文第一句（模型从原文取的），展开时正文已经完整展示，标题不再重复一遍。 */
const titleEchoesBody = computed(() => {
  const title = props.item.title?.trim()
  if (!title) return false
  const key = (s: string) => s.replace(/[\s，。：:；;、,.!！?？…\-—]/g, '').toLowerCase()
  const normalized = key(title)
  if (!normalized) return false
  return key(props.item.bodyMd.slice(0, normalized.length + 12)).startsWith(normalized)
})

const capturedAt = computed(() =>
  new Date(props.item.capturedAt).toLocaleString('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }),
)
const exactTime = computed(() =>
  new Date(props.item.capturedAt).toLocaleString('zh-CN', { hour12: false }),
)
</script>

<template>
  <article
    class="note-item"
    :class="[
      view,
      `kind-${item.kind}`,
      {
        open,
        active: active && mode === 'card',
        failed: item.analysisStatus === 'failed',
        'detail-mode': mode === 'detail',
      },
    ]"
  >
    <button
      v-if="mode !== 'detail'"
      class="note-face"
      type="button"
      :aria-expanded="open"
      @click="toggleOpen"
    >
      <template v-if="view === 'sticky'">
        <div class="sticky-top">
          <span class="kind-icon"><AppIcon :name="kindMeta.icon" :size="15" /></span>
          <span class="kind-label">{{ kindMeta.label }}</span>
          <span v-if="statusText" class="status">{{ statusText }}</span>
          <time class="sticky-time" :title="exactTime">{{ capturedAt }}</time>
        </div>
        <h3 v-if="!open || !titleEchoesBody" class="note-title">
          {{ item.title || item.bodyMd.slice(0, 40) || '（无标题）' }}
        </h3>
        <p v-if="!open" class="note-excerpt">{{ excerpt || '内容还在整理…' }}</p>
        <div class="sticky-foot" :class="{ compact: open }">
          <template v-if="!open">
            <div v-if="item.tags.length" class="note-tags">
              <span v-for="t in item.tags.slice(0, 3)" :key="t" class="tag">{{ t }}</span>
            </div>
            <span v-else class="sticky-hint">点开看原文</span>
          </template>
          <AppIcon class="face-chev" :name="open ? 'up' : 'down'" :size="14" />
        </div>
      </template>

      <template v-else>
        <span class="kind-icon"><AppIcon :name="kindMeta.icon" :size="16" /></span>
        <span class="list-main">
          <span class="list-title-row">
            <span v-if="!open || !titleEchoesBody" class="note-title">
              {{ item.title || item.bodyMd.slice(0, 40) || '（无标题）' }}
            </span>
            <span v-if="statusText" class="status">{{ statusText }}</span>
          </span>
          <span v-if="!open" class="note-excerpt single">{{ excerpt || '内容还在整理…' }}</span>
        </span>
        <span class="list-side">
          <time :title="exactTime">{{ capturedAt }}</time>
          <AppIcon class="face-chev" :name="open ? 'up' : 'right'" :size="14" />
        </span>
      </template>
    </button>

    <div
      v-if="(open || mode === 'detail') && editing"
      class="detail edit-detail"
      @keydown.esc.stop.prevent="cancelEdit"
    >
      <div class="edit-form">
        <label class="edit-field">
          <span>标题</span>
          <input
            ref="editTitleEl"
            v-model="draftTitle"
            class="edit-input"
            maxlength="200"
            placeholder="留空则显示正文开头"
            @keydown.ctrl.enter.prevent="saveEdit"
            @keydown.meta.enter.prevent="saveEdit"
          />
        </label>
        <label class="edit-field">
          <span>正文</span>
          <textarea
            v-model="draftBody"
            class="edit-textarea"
            rows="8"
            maxlength="50000"
            placeholder="写下想法、摘录或链接…"
            @keydown.ctrl.enter.prevent="saveEdit"
            @keydown.meta.enter.prevent="saveEdit"
          />
        </label>
        <div class="edit-row">
          <label class="edit-field edit-kind">
            <span>类型</span>
            <select v-model="draftKind" class="edit-input">
              <option v-for="k in kindOptions" :key="k.value" :value="k.value">{{ k.label }}</option>
            </select>
          </label>
          <label class="edit-field edit-tags">
            <span>标签</span>
            <input
              v-model="draftTags"
              class="edit-input"
              placeholder="用逗号分隔，例如：密码, 配置"
            />
          </label>
        </div>
        <div v-if="bodyChanged" class="edit-hint">
          正文修改后会重新整理，原有分析、向量和关联会刷新。
        </div>
        <div class="edit-actions">
          <button class="btn primary sm" :disabled="!canSave" @click="saveEdit">
            <AppIcon v-if="!saving" name="check" :size="13" />
            {{ saving ? '保存中…' : '保存' }}
          </button>
          <button class="btn sm" :disabled="saving" @click="cancelEdit">取消</button>
          <span class="edit-kbd tiny muted">Ctrl/⌘ + Enter 保存 · Esc 取消</span>
        </div>
      </div>
    </div>

    <div v-else-if="open || mode === 'detail'" class="detail">
      <div class="detail-label tiny muted">原文</div>
      <div class="body">
        <template v-if="mode === 'detail'">{{ item.bodyMd }}</template>
        <template v-else>
          <template v-for="(seg, i) in bodySegments" :key="i">
            <mark v-if="seg.mark">{{ seg.text }}</mark>
            <span v-else>{{ seg.text }}</span>
          </template>
        </template>
      </div>

      <div v-if="item.tags.length" class="tags">
        <span v-for="t in item.tags" :key="t" class="tag">{{ t }}</span>
      </div>

      <div v-if="item.links?.length" class="links">
        <div class="small muted">相关记录</div>
        <ul>
          <li v-for="l in item.links" :key="l.itemId">
            <RouterLink :to="`/notes?focus=${l.itemId}`">
              {{ l.title || l.itemId.slice(0, 8) }}
            </RouterLink>
            <span class="small muted"> · 相似度 {{ (l.score * 100).toFixed(0) }}%</span>
          </li>
        </ul>
      </div>

      <div class="actions">
        <button class="btn sm edit-btn" @click="startEdit">
          <AppIcon name="pen" :size="13" /> 编辑
        </button>
        <button class="btn sm" @click="emit('reanalyze', item.id)">
          <AppIcon name="refresh" :size="13" /> 重新整理
        </button>
        <button class="btn sm danger" @click="emit('delete', item.id)">
          <AppIcon name="trash" :size="13" /> 删除
        </button>
      </div>
    </div>
  </article>
</template>

<style scoped>
.note-item {
  --note-accent: var(--green);
  --note-soft: var(--green-soft);
  position: relative;
  min-width: 0;
  border: 1px solid var(--line);
  background: var(--surface);
  transition: transform 0.16s ease, box-shadow 0.16s ease, border-color 0.16s ease;
}
.note-item.kind-idea {
  --note-accent: var(--gold);
  --note-soft: var(--gold-soft);
}
.note-item.kind-link {
  --note-accent: #5578a3;
  --note-soft: #eaf0f7;
}
.note-item.kind-todo {
  --note-accent: var(--warn);
  --note-soft: var(--warn-soft);
}
:global([data-theme='dark']) .note-item.kind-link {
  --note-soft: #1e2c3a;
}
.note-item.failed {
  border-color: var(--warn);
}
.note-item.active {
  border-color: var(--note-accent);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--note-accent) 18%, transparent), var(--shadow);
}
.note-item.list.active {
  background: var(--note-soft);
}
.note-item.detail-mode {
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
  overflow: visible;
  display: block;
}
.note-item.detail-mode::before,
.note-item.detail-mode::after {
  display: none;
}
.note-item.detail-mode .detail {
  padding: 0;
}
.note-item.detail-mode .detail-label {
  margin: 0 0 7px;
  font-size: 10px;
  letter-spacing: 0.1em;
  text-transform: uppercase;
}
.note-item.detail-mode .body {
  padding-top: 0;
  border-top: 0;
  font-size: 14px;
  line-height: 1.85;
  color: var(--ink);
}
.note-item.detail-mode .tags {
  margin-top: 14px;
}
.note-item.detail-mode .links {
  margin-top: 14px;
}
.note-item.detail-mode .actions {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}

/* ---------- 便签 ---------- */
.note-item.sticky {
  border-radius: 14px 14px 4px 14px;
  background: linear-gradient(155deg, var(--surface) 62%, var(--note-soft));
  box-shadow: var(--shadow);
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.note-item.sticky::before {
  content: '';
  position: absolute;
  inset: 0 0 auto;
  height: 3px;
  background: var(--note-accent);
  opacity: 0.75;
}
.note-item.sticky::after {
  content: '';
  position: absolute;
  right: 0;
  bottom: 0;
  width: 22px;
  height: 22px;
  background: linear-gradient(135deg, transparent 50%, var(--bg) 50%);
  border-radius: 0 0 3px 0;
}
/* 抽屉里的详情体不再套一层便签装饰，避免卡片里再出现一张卡 */
.note-item.sticky.detail-mode,
.note-item.sticky.detail-mode:hover {
  display: block;
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
  overflow: visible;
  transform: none;
}
.note-item.sticky.detail-mode::before,
.note-item.sticky.detail-mode::after {
  display: none;
}
.note-item.sticky:hover,
.note-item.sticky.open {
  transform: translateY(-3px);
  box-shadow: var(--shadow-lg);
  border-color: var(--line-2);
}
.note-face {
  display: block;
  width: 100%;
  text-align: left;
  border: 0;
  background: none;
  padding: 18px 18px 14px;
  color: inherit;
}
.sticky-top,
.sticky-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.kind-icon {
  width: 26px;
  height: 26px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  border-radius: 8px;
  background: var(--note-soft);
  color: var(--note-accent);
}
.kind-label {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--note-accent);
}
.status {
  font-size: 11px;
  color: var(--warn);
  white-space: nowrap;
}
.sticky-time {
  margin-left: auto;
  font-size: 11px;
  color: var(--muted);
  white-space: nowrap;
}
.note-title {
  display: block;
  margin: 13px 0 7px;
  font-size: 15px;
  font-weight: 650;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.note-excerpt {
  display: block;
  margin: 0;
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--ink-2);
  overflow-wrap: anywhere;
}
.note-excerpt.single {
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.sticky-foot {
  margin-top: 14px;
}
.note-item.open .note-title {
  margin-bottom: 0;
}
.note-item.open .sticky-foot {
  margin-top: 4px;
  justify-content: flex-end;
}
.note-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  min-width: 0;
}
.note-tags .tag {
  margin: 0;
}
.sticky-hint {
  font-size: 11px;
  color: var(--muted);
}
.face-chev {
  margin-left: auto;
  flex-shrink: 0;
  color: var(--muted);
}

/* ---------- 列表 ---------- */
.note-item.list {
  display: flex;
  flex-direction: column;
  border: 0;
  border-bottom: 1px solid var(--line);
  border-radius: 0;
  background: transparent;
  box-shadow: none;
}
.note-item.list:last-child {
  border-bottom: 0;
}
.note-item.list:hover,
.note-item.list.open {
  background: var(--surface-2);
}
.note-item.list .note-face {
  display: flex;
  align-items: center;
  gap: 13px;
  padding: 13px 4px;
}
.note-item.list .kind-icon {
  width: 34px;
  height: 34px;
  border-radius: 10px;
}
.list-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.list-title-row {
  display: flex;
  align-items: baseline;
  gap: 7px;
  min-width: 0;
}
.note-item.list .note-title {
  margin: 0;
  font-size: 13.5px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.list-side {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
  font-size: 11px;
  color: var(--muted);
}

/* ---------- 展开详情（两种视图共用） ---------- */
.detail {
  padding: 0 18px 18px;
}
.note-item.list .detail {
  padding: 0 4px 16px 51px;
}
.detail-label {
  margin-top: 6px;
}
.body {
  white-space: pre-wrap;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--ink-2);
  padding-top: 8px;
  border-top: 1px dashed var(--line);
}
.body mark {
  background: var(--gold-soft);
  color: var(--ink);
  padding: 0 2px;
  border-radius: 3px;
}
.tags {
  margin-top: 10px;
}
.links {
  margin-top: 12px;
}
.links ul {
  margin: 4px 0 0;
  padding-left: 18px;
  font-size: 13px;
}
.links a {
  color: var(--green);
  text-decoration: none;
}
.actions {
  margin-top: 14px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.edit-btn {
  color: var(--green);
  border-color: color-mix(in srgb, var(--green) 35%, var(--line));
}

/* ---------- 编辑表单 ---------- */
.edit-form {
  margin-top: 6px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.edit-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
  font-size: 12px;
  color: var(--muted);
}
.edit-field > span {
  font-weight: 600;
  letter-spacing: 0.02em;
}
.edit-input,
.edit-textarea {
  width: 100%;
  min-width: 0;
  border: 1px solid var(--line-2);
  border-radius: 8px;
  background: var(--surface);
  color: var(--ink);
  font: inherit;
  font-size: 13.5px;
  padding: 8px 10px;
}
.edit-input {
  height: 36px;
}
.edit-textarea {
  min-height: 156px;
  line-height: 1.7;
  resize: vertical;
}
.edit-input:focus,
.edit-textarea:focus {
  outline: none;
  border-color: var(--green);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--green) 14%, transparent);
}
.edit-row {
  display: flex;
  gap: 10px;
}
.edit-kind {
  flex: 0 0 112px;
}
.edit-tags {
  flex: 1;
}
.edit-hint {
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--gold-soft);
  color: var(--ink-2);
  font-size: 12px;
  line-height: 1.55;
}
.edit-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.edit-kbd {
  margin-left: auto;
}
@media (max-width: 520px) {
  .edit-row {
    flex-direction: column;
  }
  .edit-kind {
    flex-basis: auto;
  }
  .edit-kbd {
    width: 100%;
    margin-left: 0;
  }
}

@media (max-width: 860px) {
  .note-item.sticky .note-face {
    padding: 15px 15px 12px;
  }
  .note-item.sticky.open {
    grid-column: auto;
  }
  .note-item.list .note-face {
    gap: 10px;
    padding: 12px 2px;
  }
  .list-side time {
    display: none;
  }
  .detail,
  .note-item.list .detail {
    padding-inline: 2px;
  }
}
</style>
