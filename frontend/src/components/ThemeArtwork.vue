<script setup lang="ts">
import { computed } from 'vue'
import { useThemeStore } from '@/stores/theme'
import { themeRegistry } from '@/theme'
const props = withDefaults(defineProps<{ variant?: 'hero' | 'sidebar' }>(), {
  variant: 'hero',
})
const theme = useThemeStore()
const manifest = computed(() => themeRegistry.get(theme.themeId))
const artworkUrl = computed(() => props.variant === 'sidebar'
  ? manifest.value.sidebarArtworkUrl
  : manifest.value.artworkUrl)
</script>

<template>
  <div v-if="manifest.decoration.placement !== 'none'" class="theme-artwork" aria-hidden="true">
    <img v-if="artworkUrl" :src="artworkUrl" alt="" />
    <div v-else aria-hidden="true" v-html="manifest.decorativeSvg" />
  </div>
</template>

<style scoped>
.theme-artwork { width: 180px; max-width: 100%; margin: 16px auto; pointer-events: none; user-select: none; contain: layout paint; }
.theme-artwork img, .theme-artwork :deep(svg) { display: block; width: 100%; height: auto; }
</style>
