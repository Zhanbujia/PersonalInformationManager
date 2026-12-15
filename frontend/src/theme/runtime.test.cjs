const { test } = require('node:test')
const assert = require('node:assert/strict')
const { buildSync } = require('esbuild')
const { createRequire } = require('node:module')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

function load(contents) {
  const code = buildSync({ stdin: { contents, loader: 'ts', resolveDir: __dirname },
    bundle: true, loader: { '.css': 'empty', '.svg': 'dataurl' }, packages: 'external', platform: 'node', format: 'cjs', write: false }).outputFiles[0].text
  const mod = { exports: {} }
  vm.runInNewContext(code, { module: mod, exports: mod.exports,
    require: createRequire(path.join(__dirname, '../../package.json')) })
  return mod.exports
}
const api = load(`export * from './contract'; export * from './registry'; export * from './runtime';
  export { default as manifests } from './builtin.manifest'`)
const registry = api.createThemeRegistry(api.manifests)

function contrast(a, b) {
  const luminance = color => {
    assert.match(color, /^#[0-9a-f]{6}$/i)
    const channels = color.slice(1).match(/../g).map(v => parseInt(v, 16) / 255)
      .map(v => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
    return channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722
  }
  const x = luminance(a), y = luminance(b)
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)
}

test('六包 ID、自动发现边界、根选择器皮肤与原创静态插画', () => {
  assert.deepEqual(Array.from(registry.availableThemes, m => m.id), [
    'looseleaf', 'illustration-studio', 'watercolor-garden', 'holographic-prism', 'space-terminal', 'explorer-notebook',
  ])
  assert.equal(new Set(api.manifests.map(m => m.decorativeSvg)).size, 6)
  const index = fs.readFileSync(path.join(__dirname, 'index.ts'), 'utf8')
  assert.ok(index.includes("'./*/manifest.ts'")); assert.ok(!index.includes('./*.manifest.ts'))
  for (const m of api.manifests) {
    api.validateDecorativeSvg(m.decorativeSvg)
    const source = fs.readFileSync(path.join(__dirname, m.id, 'manifest.ts'), 'utf8')
    assert.ok(source.includes("import './skin.css'"))
    const css = fs.readFileSync(path.join(__dirname, m.id, 'skin.css'), 'utf8')
    assert.ok(css.startsWith(`html[data-style='${m.id}'] {`))
    // 独立主题包现在持有组件形态；逐规则验证作用域，不能泄漏至其他主题。
    const root = require('postcss').parse(css)
    root.walkRules(rule => {
      assert.ok(rule.selector.startsWith(`html[data-style='${m.id}']`), rule.selector)
    })
    root.walkDecls(declaration => {
      if (declaration.prop.startsWith('--')) assert.match(declaration.prop, /^--(?:theme|skin)-[a-z-]+$/)
    })
    assert.doesNotMatch(css, /url\s*\(/i)
  }
})

test('明暗主题精确 WCAG 对比度均达到 4.5，不四舍五入或放宽阈值', () => {
  for (const m of api.manifests) for (const mode of ['light', 'dark']) {
    const t = m.tokens[mode]
    for (const [a, b] of [['primary', 'surface'], ['text', 'surface'], ['text-muted', 'surface'], ['primary', 'on-primary'],
      ['primary-hover', 'on-primary'], ['sidebar-text', 'sidebar-selected'], ['sidebar-muted', 'sidebar-bg']]) {
      const ratio = contrast(t[a], t[b])
      assert.ok(ratio >= 4.5, `${m.id}/${mode} ${a}/${b}: ${ratio}`)
    }
    assert.notEqual(t['font-heading'], t['font-body'])
  }
})

test('拒绝脚本、事件、foreignObject、外链、CSS 引用与重复 ID', () => {
  for (const svg of [
    '<svg><script/></svg>', '<svg onload="alert(1)"></svg>', '<svg><foreignObject/></svg>',
    '<svg><image href="https://invalid.test/x"/></svg>', '<svg><use href="#x"/></svg>',
    '<svg style="background:url(x)"></svg>', '<svg><path fill="url(#x)"/></svg>',
    '<svg><g id="x"/><g id="x"/></svg>', '<svg><animate/></svg>', '<svg><g></svg>',
    '<svg/><svg/>', '<svg><path onclick="x"/></svg>', '<svg>&#60;script&#62;</svg>',
    '<svg><defs/></svg>', '<svg><path id="single"/></svg>', '', undefined, null,
  ]) assert.throws(() => api.validateManifest({ ...api.manifests[0], decorativeSvg: svg }))
})

function setup({ saved, legacy, broken = false, oldMedia = false, noMedia = false } = {}) {
  const values = new Map()
  if (saved !== undefined) values.set(api.PREFERENCE_KEY, saved)
  if (legacy !== undefined) values.set(api.LEGACY_KEY, legacy)
  const listeners = new Set()
  const style = { values: new Map(), setProperty(k, v) { this.values.set(k, v) } }
  const root = { dataset: {}, style, classList: { dark: false, toggle(_, enabled) { this.dark = enabled } } }
  const storage = {
    getItem(k) { if (broken) throw Error('禁止访问'); return values.get(k) ?? null },
    setItem(k, v) { if (broken) throw Error('配额不足'); values.set(k, v) },
    removeItem(k) { if (broken) throw Error('禁止访问'); values.delete(k) },
  }
  const media = { matches: false }
  if (oldMedia) {
    media.addListener = fn => listeners.add(fn)
    media.removeListener = fn => listeners.delete(fn)
  } else {
    media.addEventListener = (_, fn) => listeners.add(fn)
    media.removeEventListener = (_, fn) => listeners.delete(fn)
  }
  const state = { themeId: registry.defaultId, mode: 'system', resolved: 'light' }
  const runtime = api.createThemeRuntime(registry, state, { root, storage, media: noMedia ? undefined : media })
  return { runtime, state, root, media, values, listeners,
    change(dark) { media.matches = dark; for (const fn of listeners) fn({ matches: dark }) } }
}

test('六套 manifest 的双模式完整契约、不可变注册表与非法包拒绝', () => {
  assert.equal(registry.availableThemes.length, 6)
  assert.equal(registry.defaultId, 'looseleaf')
  for (const manifest of registry.availableThemes) {
    api.validateManifest(manifest)
    assert.ok(Object.isFrozen(manifest.tokens.light))
    for (const mode of ['light', 'dark']) {
      assert.deepEqual(Object.keys(manifest.tokens[mode]).sort(), [...api.TOKEN_NAMES].sort())
      for (const value of Object.values(manifest.tokens[mode])) assert.ok(value.trim())
    }
  }
  const original = api.manifests[0]
  for (const alter of [
    m => { delete m.tokens.light.bg },
    m => { m.tokens.dark.extra = 'red' },
    m => { delete m.tokens.dark },
    m => { m.tokens.light.bg = '' },
    m => { m.tokens.light.bg = 123 },
    m => { m.tokens.light.bg = 'url(https://invalid.test)' },
    m => { m.tokens.light.bg = 'var(--bg)' },
    m => { m.tokens.light.surface = 'var(--missing-token)' },
    m => { m.decoration.placement = 'invalid' },
  ]) {
    const invalid = JSON.parse(JSON.stringify(original)); alter(invalid)
    assert.throws(() => api.createThemeRegistry([invalid]))
  }
  assert.throws(() => api.createThemeRegistry([original, original]))
  assert.throws(() => api.createThemeRegistry([]))
  const extra = { ...original, id: 'custom-theme' }
  assert.ok(api.createThemeRegistry([...api.manifests, extra]).has('custom-theme'))
})

test('旧 pim.theme 三种值迁移，新版本优先，迁移成功后删除旧键', () => {
  for (const mode of ['light', 'dark', 'system']) {
    const s = setup({ legacy: mode }); s.runtime.init()
    assert.equal(s.state.mode, mode)
    assert.equal(s.state.themeId, 'looseleaf')
    assert.equal(s.values.has(api.LEGACY_KEY), false)
    assert.deepEqual(JSON.parse(s.values.get(api.PREFERENCE_KEY)), { version: 1, themeId: 'looseleaf', mode })
  }
  const s = setup({ legacy: 'dark', saved: JSON.stringify({ version: 1, themeId: 'watercolor-garden', mode: 'light' }) })
  s.runtime.init()
  assert.equal(s.state.themeId, 'watercolor-garden')
  assert.equal(s.state.mode, 'light')
})

test('Looseleaf 仅作为无偏好默认，六包既有合法选择和模式均保留', () => {
  const fresh = setup(); fresh.runtime.init()
  assert.equal(fresh.state.themeId, 'looseleaf')
  for (const manifest of api.manifests) for (const mode of ['light', 'dark', 'system']) {
    const preference = { version: 1, themeId: manifest.id, mode }
    const s = setup({ saved: JSON.stringify(preference) }); s.runtime.init()
    assert.equal(s.state.themeId, manifest.id)
    assert.equal(s.state.mode, mode)
    assert.deepEqual(JSON.parse(s.values.get(api.PREFERENCE_KEY)), preference)
  }
})

test('非法版本、JSON、字段与运行时输入回退，未污染合法字段', () => {
  for (const saved of ['broken', 'null', '42', '[]', '{"version":2,"mode":"dark"}', '{"version":1,"themeId":"bad","mode":"bad"}']) {
    const s = setup({ saved, legacy: 'dark' }); s.runtime.init()
    assert.equal(s.state.themeId, registry.defaultId)
    assert.equal(s.state.mode, 'system')
  }
  const s = setup({ saved: '{"version":1,"themeId":"watercolor-garden","mode":false}' })
  s.runtime.init(); assert.equal(s.state.themeId, 'watercolor-garden'); assert.equal(s.state.mode, 'system')
  s.runtime.setMode('invalid'); s.runtime.setTheme('__proto__')
  assert.equal(s.state.mode, 'system'); assert.equal(s.state.themeId, registry.defaultId)
  const legacy = setup({ legacy: 'invalid' }); legacy.runtime.init(); assert.equal(legacy.state.mode, 'system')
})

test('所有主题/明暗完整写入根变量与属性，模式独立且快速切换无旧覆盖', () => {
  const s = setup(); s.runtime.init()
  for (const manifest of registry.availableThemes) {
    s.runtime.setTheme(manifest.id)
    for (const mode of ['dark', 'light']) {
      s.runtime.setMode(mode)
      assert.equal(s.root.dataset.style, manifest.id)
      assert.equal(s.root.dataset.theme, mode)
      assert.equal(s.root.classList.dark, mode === 'dark')
      assert.equal(s.root.style.colorScheme, mode)
      assert.equal(s.root.style.values.size, api.TOKEN_NAMES.length)
      for (const name of api.TOKEN_NAMES) assert.equal(s.root.style.values.get(`--theme-${name}`), manifest.tokens[mode][name])
    }
  }
  s.runtime.setMode('dark'); s.runtime.setTheme('watercolor-garden')
  assert.equal(s.state.mode, 'dark')
  for (let i = 0; i < 100; i++) s.runtime.setTheme(registry.availableThemes[i % registry.availableThemes.length].id)
  assert.equal(s.state.themeId, 'holographic-prism')
  assert.equal(s.root.dataset.style, 'holographic-prism')
  s.runtime.toggle(); assert.equal(s.state.mode, 'light')
})

test('幂等初始化、单一系统监听、固定模式不响应、dispose 与重新初始化', () => {
  for (const oldMedia of [false, true]) {
    const s = setup({ oldMedia }); s.runtime.init(); s.runtime.init()
    assert.equal(s.listeners.size, 1)
    s.change(true); assert.equal(s.state.resolved, 'dark')
    s.runtime.toggle(); assert.equal(s.state.mode, 'light')
    s.change(false); s.change(true); assert.equal(s.state.resolved, 'light')
    s.runtime.setMode('system'); assert.equal(s.state.resolved, 'dark')
    const staleListener = [...s.listeners][0]
    s.runtime.dispose(); s.runtime.dispose(); assert.equal(s.listeners.size, 0)
    s.change(false); staleListener(); assert.equal(s.state.resolved, 'dark')
    s.runtime.init(); assert.equal(s.listeners.size, 1); assert.equal(s.state.resolved, 'light')
    s.runtime.dispose()
    for (let i = 0; i < 30; i++) {
      s.runtime.init(); s.runtime.init(); assert.equal(s.listeners.size, 1)
      s.runtime.dispose(); s.runtime.dispose(); assert.equal(s.listeners.size, 0)
    }
  }
})

test('存储读写异常与缺失 matchMedia 均可初始化及切换', () => {
  const s = setup({ broken: true, noMedia: true })
  assert.doesNotThrow(() => { s.runtime.init(); s.runtime.setMode('dark'); s.runtime.setTheme('holographic-prism') })
  assert.equal(s.root.dataset.theme, 'dark'); assert.equal(s.root.dataset.style, 'holographic-prism')
  s.runtime.setMode('system'); assert.equal(s.state.resolved, 'light')
  s.runtime.dispose()
})

test('迁移写入失败时保留旧值，不提前删除', () => {
  const root = setup().root
  let removed = false
  const state = { themeId: registry.defaultId, mode: 'system', resolved: 'light' }
  const runtime = api.createThemeRuntime(registry, state, { root, storage: {
    getItem: key => key === api.LEGACY_KEY ? 'dark' : null,
    setItem() { throw Error('配额不足') }, removeItem() { removed = true },
  } })
  runtime.init(); assert.equal(state.mode, 'dark'); assert.equal(removed, false)
})

test('持久化失败、存储缺失提示警告，写入恢复后清除', () => {
  const s = setup()
  let fail = true
  const state = { themeId: registry.defaultId, mode: 'system', resolved: 'light', storageWarning: false }
  const runtime = api.createThemeRuntime(registry, state, { root: s.root, storage: {
    getItem: () => null,
    setItem() { if (fail) throw Error('配额不足') },
    removeItem() {},
  } })
  runtime.init(); assert.equal(state.storageWarning, true)
  fail = false; runtime.setMode('dark'); assert.equal(state.storageWarning, false)
  api.createThemeRuntime(registry, state, { root: s.root }).init()
  assert.equal(state.storageWarning, true)
})

test('store 保留兼容 API，复用运行时并可 dispose，第七包无业务代码改动', () => {
  const storeSource = fs.readFileSync(path.join(__dirname, '../stores/theme.ts'), 'utf8')
    .replace("from '../theme'", "from '../theme/test-registry'")
  const replacement = `import manifests from './builtin.manifest'; import { createThemeRegistry } from './registry';
    export * from './contract'; export const themeRegistry = createThemeRegistry([...manifests, { ...manifests[0], id: 'seventh-theme' }])`
  // 只替换 Vite glob 边界，使用真实 Pinia 与真实运行时。
  const entry = storeSource.replace("import { DEFAULT_THEME_ID, themeRegistry, type ThemeMode, type ResolvedTheme } from '../theme/test-registry'",
    replacement.replace("'./builtin.manifest'", "'../theme/builtin.manifest'").replace("'./registry'", "'../theme/registry'").replace("'./contract'", "'../theme/contract'")
      + "; import { DEFAULT_THEME_ID, type ThemeMode, type ResolvedTheme } from '../theme/contract'")
  const built = buildSync({ stdin: { contents: entry, loader: 'ts', resolveDir: path.join(__dirname, '../stores') },
    bundle: true, loader: { '.css': 'empty', '.svg': 'dataurl' }, packages: 'external', platform: 'node', format: 'cjs', write: false }).outputFiles[0].text
  const s = setup()
  const req = createRequire(path.join(__dirname, '../../package.json'))
  const { createPinia } = req('pinia')
  const mod = { exports: {} }
  const win = { matchMedia: () => s.media }
  Object.defineProperty(win, 'localStorage', { get() { throw Error('禁止访问') } })
  vm.runInNewContext(built, { module: mod, exports: mod.exports, require: req, window: win,
    document: { documentElement: s.root } })
  const store = mod.exports.useThemeStore(createPinia())
  store.init(); store.init(); assert.equal(s.listeners.size, 1)
  assert.equal(store.availableThemes.length, 7)
  assert.equal(store.storageWarning, true)
  store.setTheme('seventh-theme'); assert.equal(store.themeId, 'seventh-theme')
  store.setTheme('watercolor-garden'); store.setMode('dark'); store.applyMode()
  assert.equal(store.themeId, 'watercolor-garden'); assert.equal(store.resolved, 'dark')
  store.toggle(); assert.equal(store.resolved, 'light')
  store.dispose(); assert.equal(s.listeners.size, 0)
  for (let i = 0; i < 20; i++) {
    store.init(); store.init(); assert.equal(s.listeners.size, 1)
    store.setTheme('seventh-theme'); assert.equal(store.themeId, 'seventh-theme')
    store.dispose(); store.dispose(); assert.equal(s.listeners.size, 0)
  }
})
