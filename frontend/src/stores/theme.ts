import { defineStore } from 'pinia'
import { DEFAULT_THEME_ID, themeRegistry, type ThemeMode, type ResolvedTheme } from '../theme'
import { createThemeRuntime, type ThemeState } from '../theme/runtime'

export type { ThemeMode } from '../theme/contract'

const runtimes = new WeakMap<object, ReturnType<typeof createThemeRuntime>>()
function runtime(state: ThemeState) {
  let instance = runtimes.get(state)
  if (!instance) {
    let storage: Storage | undefined
    let media: MediaQueryList | undefined
    try { storage = window.localStorage } catch { /* 某些 WebView 禁用存储。 */ }
    try { media = window.matchMedia?.('(prefers-color-scheme: dark)') } catch { /* 无系统偏好时使用浅色。 */ }
    instance = createThemeRuntime(themeRegistry, state, { root: document.documentElement, storage, media })
    runtimes.set(state, instance)
  }
  return instance
}

export const useThemeStore = defineStore('theme', {
  state: () => ({
    themeId: DEFAULT_THEME_ID,
    mode: 'system' as ThemeMode,
    resolved: 'light' as ResolvedTheme,
    storageWarning: false,
  }),
  getters: {
    availableThemes: () => themeRegistry.availableThemes,
  },
  actions: {
    init() { runtime(this).init() },
    applyMode() { runtime(this).applyMode() },
    setMode(mode: ThemeMode) { runtime(this).setMode(mode) },
    setTheme(id: string) { runtime(this).setTheme(id) },
    toggle() { runtime(this).toggle() },
    dispose() { runtimes.get(this)?.dispose(); runtimes.delete(this) },
  },
})
