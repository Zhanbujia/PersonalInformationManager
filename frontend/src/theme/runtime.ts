import { isThemeMode, TOKEN_NAMES, TOKEN_VARIABLES, type ThemeMode, type ResolvedTheme } from './contract'
import type { ThemeRegistry } from './registry'

export const PREFERENCE_KEY = 'pim.theme.preference'
export const LEGACY_KEY = 'pim.theme'
export const PREFERENCE_VERSION = 1
export interface ThemeState { themeId: string; mode: ThemeMode; resolved: ResolvedTheme; storageWarning?: boolean }
export interface ThemeEnvironment {
  root: Pick<HTMLElement, 'dataset' | 'classList' | 'style'>
  storage?: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>
  media?: MediaQueryList
}

export function createThemeRuntime(registry: ThemeRegistry, state: ThemeState, env: ThemeEnvironment) {
  let initialized = false
  let listening = false
  const defaults = () => ({ themeId: registry.defaultId, mode: 'system' as ThemeMode })
  function read() {
    try {
      const saved = env.storage?.getItem(PREFERENCE_KEY)
      if (saved !== null && saved !== undefined) {
        const parsed: unknown = JSON.parse(saved)
        if (!parsed || typeof parsed !== 'object') return defaults()
        const p = parsed as Record<string, unknown>
        if (p.version !== PREFERENCE_VERSION) return defaults()
        return { themeId: registry.has(p.themeId) ? p.themeId : registry.defaultId,
          mode: isThemeMode(p.mode) ? p.mode : 'system' as ThemeMode }
      }
      const legacy = env.storage?.getItem(LEGACY_KEY)
      return { themeId: registry.defaultId, mode: isThemeMode(legacy) ? legacy : 'system' as ThemeMode }
    } catch { return defaults() }
  }
  function persist() {
    try {
      if (!env.storage) { state.storageWarning = true; return }
      env.storage.setItem(PREFERENCE_KEY, JSON.stringify({ version: PREFERENCE_VERSION, themeId: state.themeId, mode: state.mode }))
      env.storage.removeItem(LEGACY_KEY)
      state.storageWarning = false
    } catch { state.storageWarning = true }
  }
  function applyMode() {
    state.themeId = registry.get(state.themeId).id
    if (!isThemeMode(state.mode)) state.mode = 'system'
    state.resolved = state.mode === 'system' ? (env.media?.matches ? 'dark' : 'light') : state.mode
    const manifest = registry.get(state.themeId)
    const root = env.root
    for (const name of TOKEN_NAMES) root.style.setProperty(TOKEN_VARIABLES[name], manifest.tokens[state.resolved][name])
    root.dataset.style = manifest.id
    root.dataset.theme = state.resolved
    root.classList.toggle('dark', state.resolved === 'dark')
    root.style.colorScheme = state.resolved
  }
  const onChange = () => { if (initialized && state.mode === 'system') applyMode() }
  return {
    init() {
      if (initialized) return
      const preference = read()
      state.themeId = preference.themeId
      state.mode = preference.mode
      applyMode()
      persist()
      initialized = true
      if (env.media?.addEventListener) { env.media.addEventListener('change', onChange); listening = true }
      else if (env.media?.addListener) { env.media.addListener(onChange); listening = true }
    },
    applyMode,
    setMode(mode: unknown) { state.mode = isThemeMode(mode) ? mode : 'system'; applyMode(); persist() },
    setTheme(id: unknown) { state.themeId = registry.get(id).id; applyMode(); persist() },
    toggle() { this.setMode(state.resolved === 'dark' ? 'light' : 'dark') },
    dispose() {
      initialized = false
      if (!listening) return
      if (env.media?.removeEventListener) env.media.removeEventListener('change', onChange)
      else env.media?.removeListener?.(onChange)
      listening = false
    },
  }
}
