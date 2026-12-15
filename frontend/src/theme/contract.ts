export type ThemeMode = 'light' | 'dark' | 'system'
export type ResolvedTheme = 'light' | 'dark'

export const TOKEN_NAMES = [
  'bg', 'surface', 'surface-raised', 'surface-muted', 'text', 'text-muted',
  'border', 'primary', 'primary-hover', 'primary-soft', 'on-primary',
  'accent', 'accent-soft', 'success', 'warning', 'danger', 'focus-ring',
  'shadow', 'shadow-raised', 'radius-sm', 'radius-md', 'radius-lg',
  'font-body', 'font-heading', 'page-background', 'decoration-opacity',
  'sidebar-bg', 'sidebar-text', 'sidebar-muted', 'sidebar-hover', 'sidebar-selected',
  'border-style', 'control-shadow', 'panel-radius', 'material-blur', 'icon-stroke',
  'motion-duration', 'decoration-pattern', 'layout-density', 'panel-accent', 'panel-image',
] as const
export type ThemeToken = typeof TOKEN_NAMES[number]
export type ThemeTokens = Readonly<Record<ThemeToken, string>>
export const TOKEN_VARIABLES = Object.freeze(Object.fromEntries(
  TOKEN_NAMES.map(name => [name, `--theme-${name}`]),
)) as Readonly<Record<ThemeToken, string>>

export interface ThemeManifest {
  readonly id: string
  readonly name: string
  readonly description: string
  // 可信本地静态插画；包级 CSS 可通过 manifest 的副作用 import 加载。
  readonly decorativeSvg: string
  readonly artworkUrl?: string
  readonly sidebarArtworkUrl?: string
  readonly decoration: {
    readonly kind: string
    readonly placement: 'corners' | 'background' | 'none'
  }
  readonly tokens: Readonly<Record<ResolvedTheme, ThemeTokens>>
}

export const DEFAULT_THEME_ID = 'looseleaf'

export function isThemeMode(value: unknown): value is ThemeMode {
  return value === 'light' || value === 'dark' || value === 'system'
}

// 仅接受无引用、无样式、无可执行节点的静态 SVG 子集，不依赖浏览器 DOM。
export function validateDecorativeSvg(svg: string): void {
  const tags = new Set(['svg', 'g', 'path', 'circle', 'ellipse', 'rect', 'line', 'polyline', 'polygon'])
  const attributes = new Set(['xmlns', 'viewBox', 'fill', 'stroke', 'stroke-width', 'stroke-linecap',
    'stroke-linejoin', 'opacity', 'fill-opacity', 'stroke-opacity', 'transform', 'd', 'cx', 'cy',
    'r', 'rx', 'ry', 'x', 'y', 'x1', 'y1', 'x2', 'y2', 'width', 'height', 'points'])
  if (typeof svg !== 'string' || svg.length > 100000 || /[&]|url\s*\(/i.test(svg)) throw new Error('无效的主题 SVG')
  const stack: string[] = []
  let cursor = 0
  let roots = 0
  for (const match of svg.matchAll(/<([^<>]+)>/g)) {
    if (svg.slice(cursor, match.index).trim()) throw new Error('无效的主题 SVG 文本')
    cursor = match.index! + match[0].length
    const tag = /^(\/)?([a-z]+)([\s\S]*?)(\/)?$/.exec(match[1])
    if (!tag || !tags.has(tag[2])) throw new Error('主题 SVG 包含不允许的节点')
    const [, closing, name, raw, selfClosing] = tag
    if (closing) {
      if (raw.trim() || selfClosing || stack.pop() !== name) throw new Error('主题 SVG 节点未闭合')
      continue
    }
    if (!stack.length && (name !== 'svg' || ++roots !== 1)) throw new Error('主题 SVG 必须具有唯一根节点')
    if (stack.length && name === 'svg') throw new Error('主题 SVG 不允许嵌套根节点')
    let rest = raw
    const seen = new Set<string>()
    while (rest.trim()) {
      const attr = /^\s+([\w-]+)\s*=\s*(?:"([^"<>]*)"|'([^'<>]*)')/.exec(rest)
      if (!attr || !attributes.has(attr[1]) || seen.has(attr[1])) throw new Error('主题 SVG 包含不允许的属性')
      const content = attr[2] ?? attr[3]
      if (attr[1] === 'xmlns' && content !== 'http://www.w3.org/2000/svg') throw new Error('无效的 SVG 命名空间')
      if (attr[1] !== 'xmlns' && /[\\:]|\/\//.test(content)) throw new Error('主题 SVG 不允许外链')
      seen.add(attr[1]); rest = rest.slice(attr[0].length)
    }
    if (!selfClosing) stack.push(name)
  }
  if (roots !== 1 || stack.length || svg.slice(cursor).trim()) throw new Error('无效的主题 SVG 结构')
}

export function validateManifest(value: ThemeManifest): void {
  validateDecorativeSvg(value?.decorativeSvg)
  if (!value || !/^[a-z][a-z0-9-]*$/.test(value.id) || !value.name?.trim()
    || typeof value.description !== 'string' || !value.decoration?.kind?.trim()
    || !['corners', 'background', 'none'].includes(value.decoration.placement)) {
    throw new Error('无效的主题 manifest')
  }
  if (!value.tokens || Object.keys(value.tokens).sort().join(',') !== 'dark,light') {
    throw new Error(`主题 ${value.id} 必须提供 light/dark`)
  }
  for (const mode of ['light', 'dark'] as const) {
    const tokens = value.tokens[mode]
    if (!tokens || Object.keys(tokens).sort().join(',') !== [...TOKEN_NAMES].sort().join(',')) {
      throw new Error(`主题 ${value.id}/${mode} token 契约不完整`)
    }
    for (const key of TOKEN_NAMES) {
      if (typeof tokens[key] !== 'string' || !tokens[key].trim() || /[;{}]|(?:url|var|env|expression)\s*\(/i.test(tokens[key])) {
        throw new Error(`主题 ${value.id}/${mode} token ${key} 无效`)
      }
    }
  }
}
