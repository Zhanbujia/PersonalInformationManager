<script setup lang="ts">
import { computed } from 'vue'

/**
 * 线性图标：1.6px 描边、currentColor，不引第三方图标字体。
 * 只用静态字符串，不接受外部传入的 SVG，避免 v-html 注入面。
 */
const props = withDefaults(defineProps<{ name: string; size?: number; stroke?: number }>(), {
  size: 18,
  stroke: 1.6,
})

const ICONS: Record<string, string> = {
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/>',
  pen: '<path d="M4 20h4L20 8l-4-4L4 16v4Z"/><path d="m14 6 4 4"/>',
  inbox: '<path d="M4 13h4l2 3h4l2-3h4"/><path d="M5 5h14l1 8v6H4v-6l1-8Z"/>',
  folder:
    '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/>',
  chat: '<path d="M4 5h16v11H9l-5 4V5Z"/>',
  todo: '<path d="M4 6h9"/><path d="M4 12h16"/><path d="M4 18h9"/><path d="m16 16 2 2 4-4"/>',
  chart:
    '<path d="M4 20V4"/><path d="M4 20h16"/><path d="M8 16v-4"/><path d="M12 16V8"/><path d="M16 16v-6"/>',
  search: '<circle cx="11" cy="11" r="6"/><path d="m20 20-4-4"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5 19 19M19 5l-1.5 1.5M6.5 17.5 5 19"/>',
  moon: '<path d="M20 14a8 8 0 1 1-10-10 7 7 0 0 0 10 10Z"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  clip: '<path d="m9 12 5-5a3 3 0 0 1 4 4l-7 7a5 5 0 0 1-7-7l7-7"/>',
  send: '<path d="M4 12 20 4l-4 16-4-6-8-2Z"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  file: '<path d="M6 3h8l4 4v14H6V3Z"/><path d="M14 3v4h4"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  trash: '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 14h10l1-14"/>',
  download: '<path d="M12 4v11"/><path d="m7 11 5 5 5-5"/><path d="M4 20h16"/>',
  upload: '<path d="M12 20V8"/><path d="m7 12 5-5 5 5"/><path d="M4 4h16"/>',
  pencil: '<path d="M4 20h4L20 8l-4-4L4 16v4Z"/><path d="m14 6 4 4"/>',
  move: '<path d="M12 3v18"/><path d="M3 12h18"/><path d="m8 7 4-4 4 4"/><path d="m8 17 4 4 4-4"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M15 5H6a2 2 0 0 0-2 2v9"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  right: '<path d="m9 6 6 6-6 6"/>',
  left: '<path d="m15 6-6 6 6 6"/>',
  up: '<path d="m6 15 6-6 6 6"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  refresh: '<path d="M20 12a8 8 0 1 1-2.5-5.8"/><path d="M20 4v5h-5"/>',
  maximize: '<path d="M8 3H3v5"/><path d="M16 3h5v5"/><path d="M3 16v5h5"/><path d="M21 16v5h-5"/>',
  logout: '<path d="M15 4h4v16h-4"/><path d="M11 8l-4 4 4 4"/><path d="M7 12h9"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.5"/><path d="m4 18 5-5 4 4 3-3 4 4"/>',
  spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Z"/>',
  grid: '<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/>',
  list: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  'folder-plus': '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/><path d="M12 11v6M9 14h6"/>',
  alert: '<path d="M12 4 3 20h18L12 4Z"/><path d="M12 10v4"/><path d="M12 17.5v.5"/>',
  clock: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/>',
  sliders: '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
  link: '<path d="M10 13a4 4 0 0 0 6 .5l2-2a4 4 0 0 0-5.7-5.7L11 7"/><path d="M14 11a4 4 0 0 0-6-.5l-2 2A4 4 0 0 0 11.7 18L13 17"/>',
  dot: '<circle cx="12" cy="12" r="3"/>',
  pin: '<path d="M9 3h6l-.8 5.2L19 13H5l4.8-4.8L9 3Z"/><path d="M12 13v8"/>',
  activity: '<path d="M3 12h3.5l2.5-7 4 14 2.5-7H21"/>',
  more: '<circle cx="5" cy="12" r="1.4" stroke="none" fill="currentColor"/><circle cx="12" cy="12" r="1.4" stroke="none" fill="currentColor"/><circle cx="19" cy="12" r="1.4" stroke="none" fill="currentColor"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  book: '<path d="M5 4.5A2.5 2.5 0 0 1 7.5 2H19v17H7.5A2.5 2.5 0 0 0 5 21.5V4.5Z"/><path d="M9 6.5h6M9 10.5h6"/>',
  bold: '<path d="M7 5h5.2a3.3 3.3 0 0 1 0 6.6H7V5Z"/><path d="M7 11.6h6a3.7 3.7 0 0 1 0 7.4H7v-7.4Z"/>',
  italic: '<path d="M10 5h7M7 19h7M14.5 5l-3 14"/>',
  strike: '<path d="M5 12h14"/><path d="M16.5 7.2C16.5 5.5 14.6 4.5 12 4.5S7.5 5.5 7.5 7.3c0 1.4 1.2 2.3 3.6 3"/><path d="M8 16.8c0 1.7 1.9 2.7 4.2 2.7 2.4 0 4.3-1 4.3-2.8 0-1-.5-1.7-1.5-2.2"/>',
  quote: '<path d="M9 6H5v6h4V6Z"/><path d="M9 12c0 3-1.5 5-4 6"/><path d="M19 6h-4v6h4V6Z"/><path d="M19 12c0 3-1.5 5-4 6"/>',
  code: '<path d="m9 7-4 5 4 5"/><path d="m15 7 4 5-4 5"/>',
  ordered: '<path d="M10 6h10M10 12h10M10 18h10"/><path d="M4 5h1.5v3"/><path d="M3.6 17.2c0-1.1 1.9-1.3 1.9-.2 0 .8-1.9 1.2-1.9 2.3h2.1"/>',
  divider: '<path d="M4 12h16"/><path d="M4 6h10M4 18h10"/>',
  tag: '<path d="M4 4h7.2L20 12.8 12.8 20 4 11.2V4Z"/><circle cx="8" cy="8" r="1.3"/>',
}

const inner = computed(() => ICONS[props.name] ?? ICONS.dot)
</script>

<template>
  <svg
    class="ico"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="stroke"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
    v-html="inner"
  />
</template>

<style scoped>
.ico {
  flex-shrink: 0;
  display: block;
}
</style>
