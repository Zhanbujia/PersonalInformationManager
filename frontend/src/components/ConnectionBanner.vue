<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'

/**
 * 网络状态提示。
 *
 * 只做提示，不拦截请求：离线时页面里的错误态照常出现，这里补一句"为什么失败"，
 * 避免用户在没网时反复点保存以为程序坏了。恢复后短暂显示"已恢复"再自动收起。
 * 固定定位 + pointer-events:none，不参与布局，也不会挡住点击。
 */
const offline = ref(typeof navigator !== 'undefined' ? !navigator.onLine : false)
const recovered = ref(false)
let timer = 0

function onOffline() {
  window.clearTimeout(timer)
  recovered.value = false
  offline.value = true
}

function onOnline() {
  if (!offline.value) return
  offline.value = false
  recovered.value = true
  window.clearTimeout(timer)
  timer = window.setTimeout(() => { recovered.value = false }, 2400)
}

onMounted(() => {
  window.addEventListener('offline', onOffline)
  window.addEventListener('online', onOnline)
})

onUnmounted(() => {
  window.clearTimeout(timer)
  window.removeEventListener('offline', onOffline)
  window.removeEventListener('online', onOnline)
})
</script>

<template>
  <Transition name="net">
    <div
      v-if="offline || recovered"
      class="net-banner"
      :class="offline ? 'is-off' : 'is-ok'"
      role="status"
      aria-live="polite"
    >
      <span class="net-dot" aria-hidden="true" />
      <span>{{ offline ? '当前离线，改动会在恢复后同步' : '已恢复连接' }}</span>
    </div>
  </Transition>
</template>

<style scoped>
.net-banner {
  position: fixed;
  top: calc(12px + env(safe-area-inset-top, 0px));
  left: 50%;
  z-index: 1400;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  max-width: calc(100vw - 32px);
  padding: 7px 13px;
  transform: translateX(-50%);
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--surface);
  color: var(--ink);
  box-shadow: 0 6px 18px color-mix(in srgb, var(--ink) 18%, transparent);
  font-size: 12px;
  line-height: 1.5;
  pointer-events: none;
  white-space: nowrap;
}
/* 手机上放到标签栏上方：顶部是标题与日期，浮条压上去会盖住内容 */
@media (max-width: 860px) {
  .net-banner {
    top: auto;
    bottom: calc(74px + env(safe-area-inset-bottom, 0px));
  }
  .net-enter-from, .net-leave-to { transform: translate(-50%, 8px); }
}
.net-banner.is-off { border-color: color-mix(in srgb, var(--warn) 45%, var(--line)); color: var(--ink); }
.net-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--warn); flex-shrink: 0; }
.net-banner.is-ok .net-dot { background: var(--success); }
.net-enter-active, .net-leave-active { transition: opacity .18s ease, transform .18s ease; }
.net-enter-from, .net-leave-to { opacity: 0; transform: translate(-50%, -8px); }
@media (prefers-reduced-motion: reduce) { .net-enter-active, .net-leave-active { transition: none; } }
</style>
