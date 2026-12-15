<script setup lang="ts">
import { computed } from 'vue'
import { useThemeStore } from '@/stores/theme'
import { DEFAULT_THEME_ID, type ThemeMode, type ThemeManifest } from '@/theme'
import AppIcon from './AppIcon.vue'
const theme = useThemeStore()
// 自动发现的顺序取决于文件系统，展示层固定为“默认主题优先”，避免每次构建位置漂移。
const themes = computed(() => {
  const all = [...theme.availableThemes]
  const index = all.findIndex(item => item.id === DEFAULT_THEME_ID)
  if (index > 0) all.unshift(all.splice(index, 1)[0])
  return all
})
const selected = computed(() => theme.availableThemes.find(item => item.id === theme.themeId))
const modes: { id: ThemeMode; label: string; hint: string }[] = [
  { id: 'light', label: '浅色', hint: '清爽明亮' },
  { id: 'dark', label: '深色', hint: '静谧专注' },
  { id: 'system', label: '跟随系统', hint: '自动适应' },
]
function preview(item: ThemeManifest) {
  const tokens = item.tokens[theme.resolved]
  return { '--preview-bg': tokens.bg, '--preview-paper': tokens.surface, '--preview-ink': tokens.text,
    '--preview-primary': tokens.primary, '--preview-accent': tokens.accent, '--preview-sidebar': tokens['sidebar-bg'] }
}
</script>

<template>
  <div class="theme-switcher" aria-label="全站外观设置">
    <div class="section-heading"><span>选择空间风格</span><span class="live-indicator">即时应用 · 保留当前内容</span></div>
    <div class="theme-gallery" role="group" aria-label="切换全站风格">
      <button v-for="item in themes" :key="item.id" type="button" :data-theme-id="item.id"
        class="theme-choice" :class="{ selected: theme.themeId === item.id }"
        :aria-pressed="theme.themeId === item.id" :aria-label="item.name" @click="theme.setTheme(item.id)">
        <span class="theme-preview" :style="preview(item)" aria-hidden="true">
          <span class="preview-rail"><i></i><i></i><i></i></span>
          <span class="preview-sheet"><span class="preview-rule"></span><span class="preview-title"></span><span class="preview-line"></span><span class="preview-note"></span></span>
          <img v-if="item.artworkUrl" :src="item.artworkUrl" alt="" loading="lazy" />
          <span v-else class="preview-art" v-html="item.decorativeSvg"></span>
          <span v-if="theme.themeId === item.id" class="preview-check"><AppIcon name="check" :size="14" /></span>
        </span>
        <span class="choice-caption"><span>{{ item.name }}</span><span class="choice-swatches" :style="preview(item)" aria-hidden="true"><i></i><i></i><i></i></span></span>
      </button>
    </div>
    <p class="theme-description" aria-live="polite">{{ selected?.description }}</p>
    <div class="mode-section">
      <div class="section-heading"><span>明暗氛围</span><span class="live-indicator">与风格独立设置</span></div>
      <div class="mode-options" role="group" aria-label="选择明暗模式">
        <button v-for="mode in modes" :key="mode.id" type="button" :class="{ active: theme.mode === mode.id }"
          :aria-pressed="theme.mode === mode.id" @click="theme.setMode(mode.id)">
          <span class="mode-symbol" :class="mode.id" aria-hidden="true"></span>
          <span>{{ mode.label }}<small>{{ mode.hint }}</small></span>
          <AppIcon v-if="theme.mode === mode.id" name="check" :size="14" />
        </button>
      </div>
    </div>
    <span v-if="theme.storageWarning" class="theme-warning" role="status">当前外观已应用，但未能保存，下次打开可能恢复默认。</span>
  </div>
</template>

<style scoped>
.theme-switcher { display: grid; gap: 14px; color: var(--ink); width: 100%; }
.section-heading { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 12px; font-weight: 650; }
.live-indicator { font-size: 11px; color: var(--muted); font-weight: 400; }
.theme-gallery { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.theme-choice { min-width: 0; text-align: left; padding: 5px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); color: var(--ink); font: inherit; cursor: pointer; transition: transform .18s ease, border-color .18s ease; }
.theme-choice:hover { transform: translateY(-2px); border-color: var(--green); }
.theme-choice.selected { border-color: var(--green); box-shadow: 0 0 0 1px var(--green); }
.theme-preview { display: block; position: relative; height: 104px; overflow: hidden; border-radius: 8px; background: var(--preview-bg); color: var(--preview-ink); }
.preview-rail { position: absolute; inset: 0 auto 0 0; width: 23%; background: var(--preview-sidebar); padding: 21px 6px; }
.preview-rail i { display: block; height: 4px; margin-bottom: 9px; background: var(--preview-ink); opacity: .22; border-radius: 2px; }
.preview-rail i:first-child { background: var(--preview-accent); opacity: 1; }
.preview-sheet { position: absolute; inset: 6px 0 0 25%; background: var(--preview-paper); border-radius: 5px 0 0; padding: 9px; }
.preview-rule, .preview-title, .preview-line, .preview-note { display: block; background: var(--preview-ink); border-radius: 2px; }
.preview-rule { height: 1px; opacity: .15; margin-bottom: 17px; }
.preview-title { height: 6px; width: 42%; opacity: .8; }
.preview-line { height: 3px; width: 30%; opacity: .23; margin-top: 7px; }
.preview-note { height: 19px; width: 70%; margin-top: 12px; background: var(--preview-accent); opacity: .4; }
.theme-preview > img, .preview-art { position: absolute; width: 55%; height: 78px; object-fit: contain; right: -5px; top: 12px; pointer-events: none; }
.preview-art :deep(svg) { width: 100%; height: 100%; }
.preview-check { position: absolute; top: 6px; right: 6px; border-radius: 50%; background: var(--green); color: var(--on-primary); width: 22px; height: 22px; display: grid; place-items: center; }
.choice-caption { display: flex; justify-content: space-between; align-items: center; gap: 5px; padding: 9px 3px 5px; font-size: 11px; line-height: 1.5; }
.choice-swatches { display: flex; flex-shrink: 0; gap: 2px; }
.choice-swatches i { width: 6px; height: 6px; border-radius: 50%; background: var(--preview-primary); }
.choice-swatches i:nth-child(2) { background: var(--preview-accent); }
.choice-swatches i:nth-child(3) { background: var(--preview-sidebar); border: 1px solid var(--line); }
.theme-description { margin: 0; min-height: 32px; font-size: 12px; line-height: 1.65; color: var(--muted); }
.mode-section { display: grid; gap: 12px; border-top: 1px solid var(--line); padding-top: 17px; }
.mode-options { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.mode-options button { display: flex; align-items: center; gap: 9px; padding: 10px; min-height: 56px; border: 1px solid var(--line); border-radius: 9px; background: var(--surface); color: var(--ink); font: inherit; text-align: left; cursor: pointer; font-size: 12px; }
.mode-options button.active { background: var(--green-soft); border-color: var(--green); }
.mode-options small { display: block; font-size: 10px; color: var(--muted); margin-top: 3px; }
.mode-options button > svg { margin-left: auto; flex-shrink: 0; }
.mode-symbol { flex-shrink: 0; width: 20px; height: 20px; border-radius: 50%; border: 1px solid var(--muted); background: var(--surface); }
.mode-symbol.dark { background: var(--ink); box-shadow: inset 6px -3px 0 var(--surface); }
.mode-symbol.system { background: linear-gradient(90deg, var(--surface) 50%, var(--ink) 50%); }
.theme-warning { font-size: 12px; color: var(--warn); }
button:focus-visible { outline: 2px solid var(--theme-focus-ring); outline-offset: 3px; }
@media(max-width: 540px) { .theme-gallery { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; } .theme-preview { height: 88px; } .mode-options { gap: 6px; } .mode-options button { position: relative; padding: 9px 6px 9px 8px; gap: 6px; min-height: 60px; } .mode-options button > svg { position: absolute; top: 6px; right: 6px; margin: 0; } .mode-options button span:nth-of-type(2) { min-width: 0; } .live-indicator { font-size: 10px; } }
@media(prefers-reduced-motion: reduce) { .theme-choice { transition: none; } .theme-choice:hover { transform: none; } }
</style>
