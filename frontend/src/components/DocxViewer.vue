<template>
  <div class="vwr" :class="{ 'vwr-fs': fs }">
    <div v-if="fs" class="vwr-bar">
      <span class="vwr-note">Word 预览</span>
      <span class="vwr-spacer" />
      <button class="btn sm" @click="setFs(false)">退出全屏</button>
    </div>

    <div class="vwr-tip" v-if="state === 'loading'">正在解析 Word 文档…</div>
    <div class="vwr-tip" v-else-if="state === 'error'">{{ errorMessage }}</div>

    <div v-else class="vwr-body docx-body" v-html="html" />
  </div>
</template>

<script setup lang="ts">
/**
 * Word（.docx）预览：mammoth 在前端把 docx 转成 HTML。
 *
 * 只还原「文字 + 标题层级 + 列表 + 表格 + 内嵌图片」，页眉页脚、文本框、
 * 复杂浮动排版会丢——这已经覆盖了绝大多数笔记型文档。需要 100% 版式的
 * 可以在详情里点「下载」用 WPS 看。
 */
import { onUnmounted, ref, watch } from 'vue'
import mammoth from 'mammoth'
import DOMPurify from 'dompurify'
import { fetchBytes } from '@/api/client'
import { useFullscreen } from '@/native/fullscreen'

const props = defineProps<{ fileId: string; fileName?: string }>()
const { fs, setFs, toggle } = useFullscreen()

const state = ref<'loading' | 'ready' | 'error'>('loading')
const errorMessage = ref('')
const html = ref('')
let loadVersion = 0

async function load(): Promise<void> {
  const version = ++loadVersion
  state.value = 'loading'
  html.value = ''
  try {
    const bytes = await fetchBytes(`/items/${props.fileId}/file`)
    if (version !== loadVersion) return
    const buffer = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)
    const result = await mammoth.convertToHtml(
      { arrayBuffer: buffer as ArrayBuffer },
      {
        // 内嵌图片转 data URI 直接显示，避免再走一次鉴权请求
        convertImage: mammoth.images.imgElement(async (image) => {
          const base64 = await image.read('base64')
          return { src: `data:${image.contentType};base64,${base64}` }
        }),
      },
    )
    if (version !== loadVersion) return
    // mammoth 不保证输出安全，进入 v-html 前必须净化。
    html.value = DOMPurify.sanitize(result.value, { USE_PROFILES: { html: true } })
      || '<p class="muted">（文档里没有可显示的内容）</p>'
    state.value = 'ready'
  } catch (e) {
    if (version !== loadVersion) return
    state.value = 'error'
    errorMessage.value = `Word 解析失败：${(e as Error)?.message || '文件可能已损坏'}，可下载后用 WPS 打开`
  }
}

watch(() => props.fileId, () => void load())
void load()
onUnmounted(() => {
  loadVersion += 1
  html.value = ''
})

defineExpose({ toggleFullscreen: toggle })
</script>

<style scoped>
.docx-body {
  padding: 18px clamp(14px, 4vw, 36px);
  background: var(--surface);
  color: var(--ink);
  font-size: 15px;
  line-height: 1.85;
  word-break: break-word;
}
.docx-body :deep(h1),
.docx-body :deep(h2),
.docx-body :deep(h3) {
  line-height: 1.4;
  margin: 1.1em 0 0.5em;
}
.docx-body :deep(h1) {
  font-size: 1.5em;
}
.docx-body :deep(h2) {
  font-size: 1.28em;
}
.docx-body :deep(h3) {
  font-size: 1.12em;
}
.docx-body :deep(p) {
  margin: 0.65em 0;
}
.docx-body :deep(ul),
.docx-body :deep(ol) {
  padding-left: 1.5em;
  margin: 0.6em 0;
}
.docx-body :deep(li) {
  margin: 0.25em 0;
}
.docx-body :deep(table) {
  border-collapse: collapse;
  width: 100%;
  margin: 0.9em 0;
  font-size: 0.94em;
}
.docx-body :deep(td),
.docx-body :deep(th) {
  border: 1px solid var(--line-2);
  padding: 6px 8px;
  vertical-align: top;
}
.docx-body :deep(img) {
  max-width: 100%;
  height: auto;
  border-radius: var(--r-sm);
}
.docx-body :deep(blockquote) {
  margin: 0.8em 0;
  padding: 0.2em 0 0.2em 1em;
  border-left: 3px solid var(--line-2);
  color: var(--ink-2);
}
</style>
