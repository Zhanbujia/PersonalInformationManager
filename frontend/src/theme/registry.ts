import { DEFAULT_THEME_ID, validateManifest, type ThemeManifest } from './contract'

export function createThemeRegistry(manifests: readonly ThemeManifest[], defaultId = DEFAULT_THEME_ID) {
  const entries = new Map<string, ThemeManifest>()
  for (const manifest of manifests) {
    validateManifest(manifest)
    if (entries.has(manifest.id)) throw new Error(`重复主题 ID: ${manifest.id}`)
    const copy = Object.freeze({
      ...manifest,
      decoration: Object.freeze({ ...manifest.decoration }),
      tokens: Object.freeze({
        light: Object.freeze({ ...manifest.tokens.light }),
        dark: Object.freeze({ ...manifest.tokens.dark }),
      }),
    })
    entries.set(copy.id, copy)
  }
  if (!entries.has(defaultId)) throw new Error(`缺少默认主题: ${defaultId}`)
  return Object.freeze({
    defaultId,
    availableThemes: Object.freeze([...entries.values()]),
    has: (id: unknown): id is string => typeof id === 'string' && entries.has(id),
    get: (id: unknown): ThemeManifest => entries.get(typeof id === 'string' ? id : '') ?? entries.get(defaultId)!,
  })
}

export type ThemeRegistry = ReturnType<typeof createThemeRegistry>
