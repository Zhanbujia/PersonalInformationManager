<template>
  <Teleport to="body" :disabled="!fs">
  <div class="vwr" :class="{ 'vwr-fs': fs }">
    <div v-if="fs" class="vwr-bar">
      <span class="vwr-ind">{{ Math.round(zoom * 100) }}%</span>
      <button class="btn sm" aria-label="缩小" @click="zoomBy(1 / 1.25)">－</button>
      <button class="btn sm" aria-label="放大" @click="zoomBy(1.25)">＋</button>
      <button class="btn sm" @click="resetZoom">适应宽度</button>
      <span class="vwr-spacer" />
      <button class="btn sm" @click="setFs(false)">退出全屏</button>
    </div>

    <div class="vwr-tip" v-if="state === 'loading'">正在加载图片…</div>
    <div class="vwr-tip" v-else-if="state === 'error'">{{ errorMessage }}</div>

    <div
      v-if="url && state !== 'error'"
      v-show="state === 'ready'"
      ref="stageEl"
      class="img-stage"
      :class="{ dark: fs }"
      style="touch-action: pan-x pan-y"
      @pointerdown="onPointerDown"
      @pointermove="onPointerMove"
      @pointerup="onPointerUp"
      @pointercancel="onPointerUp"
      @wheel="onWheel"
    >
      <img
        :src="url"
        class="img-el"
        :style="{ width: zoom * 100 + '%' }"
        alt="图片预览"
        @load="onImgLoad"
        @error="onImgError"
      />
    </div>
  </div>
  </Teleport>
</template>

<script setup lang="ts">
/**
 * 图片预览：按宽度自适应 + 双指缩放 + 双击缩放 + 全屏。
 *
 * 缩放同样用「容器内图片宽度 = zoom*100%」实现，放大后的平移交给原生滚动，
 * 不自己维护变换矩阵，手感更接近手机相册。
 */
import { onUnmounted, ref } from 'vue'
import { fetchBlobUrl } from '@/api/client'
import { useFullscreen } from '@/native/fullscreen'

const props = defineProps<{ fileId: string; fileName?: string }>()

const { fs, setFs, toggle } = useFullscreen()

const state = ref<'loading' | 'ready' | 'error'>('loading')
const errorMessage = ref('')
const url = ref('')
const zoom = ref(1)
const stageEl = ref<HTMLElement | null>(null)
let objectUrl = ''
let disposed = false

async function load(): Promise<void> {
  state.value = 'loading'
  errorMessage.value = ''
  revoke()
  try {
    const loadedUrl = await fetchBlobUrl(`/items/${props.fileId}/file`)
    if (disposed) {
      URL.revokeObjectURL(loadedUrl)
      return
    }
    objectUrl = loadedUrl
    url.value = objectUrl
  } catch (e) {
    if (disposed) return
    state.value = 'error'
    errorMessage.value = `图片加载失败：${(e as Error)?.message || '未知错误'}`
  }
}

function onImgLoad(): void {
  if (!disposed) state.value = 'ready'
}

function onImgError(): void {
  if (disposed) return
  state.value = 'error'
  errorMessage.value = '图片已损坏或当前设备不支持该格式（如 HEIC/HEIF），可下载后用相册打开'
}

function revoke(): void {
  if (objectUrl) {
    URL.revokeObjectURL(objectUrl)
    objectUrl = ''
  }
}

// ---- 缩放 ----
function clampZoom(v: number): number {
  return Math.min(5, Math.max(1, v))
}

function zoomBy(f: number): void {
  const el = stageEl.value
  if (!el) return
  const ns = clampZoom(zoom.value * f)
  const cx = el.clientWidth / 2
  const cy = el.clientHeight / 2
  const prevScrollW = el.scrollWidth
  const prevScrollH = el.scrollHeight
  const rx = (el.scrollLeft + cx) / Math.max(1, prevScrollW)
  const ry = (el.scrollTop + cy) / Math.max(1, prevScrollH)
  zoom.value = ns
  void Promise.resolve().then(() => {
    el.scrollLeft = rx * el.scrollWidth - cx
    el.scrollTop = ry * el.scrollHeight - cy
  })
}

function resetZoom(): void {
  zoom.value = 1
}

const pointers = new Map<number, { x: number; y: number }>()
let startDist = 0
let startZoom = 1
let lastTap = 0
let lastTapPos = { x: 0, y: 0 }

function onPointerDown(e: PointerEvent): void {
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  if (pointers.size === 2) {
    const [a, b] = [...pointers.values()]
    startDist = Math.hypot(a.x - b.x, a.y - b.y) || 1
    startZoom = zoom.value
  } else if (pointers.size === 1) {
    const now = Date.now()
    if (now - lastTap < 300 && Math.hypot(e.clientX - lastTapPos.x, e.clientY - lastTapPos.y) < 40) {
      zoom.value = zoom.value > 1.5 ? 1 : 2
      lastTap = 0
    } else {
      lastTap = now
      lastTapPos = { x: e.clientX, y: e.clientY }
    }
  }
}

function onPointerMove(e: PointerEvent): void {
  if (!pointers.has(e.pointerId)) return
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  if (pointers.size === 2 && startDist > 0) {
    const [a, b] = [...pointers.values()]
    zoom.value = clampZoom(startZoom * (Math.hypot(a.x - b.x, a.y - b.y) / startDist))
  }
}

function onPointerUp(e: PointerEvent): void {
  pointers.delete(e.pointerId)
  if (pointers.size < 2) startDist = 0
}

function onWheel(e: WheelEvent): void {
  if (!e.ctrlKey) return
  e.preventDefault()
  zoomBy(e.deltaY < 0 ? 1.15 : 1 / 1.15)
}

onUnmounted(() => {
  disposed = true
  revoke()
  pointers.clear()
})
void load()

defineExpose({ toggleFullscreen: toggle })
</script>

<style scoped>
.img-stage {
  flex: 1;
  min-height: 0;
  overflow: auto;
  -webkit-overflow-scrolling: touch;
  display: block;
  background: rgba(0, 0, 0, 0.04);
  text-align: center;
}
.img-stage.dark {
  background: #10160f;
}
.img-el {
  display: block;
  height: auto;
  margin: 0 auto;
  background: #fff;
}
</style>
