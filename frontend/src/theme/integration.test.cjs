const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const vm = require('node:vm')
const { createRequire } = require('node:module')
const { buildSync } = require('esbuild')
const { createRenderer, defineComponent, h, ref, onMounted, onUnmounted, nextTick } = require('vue')
const { createPinia } = require('pinia')
const { parse: parseSfc } = require('vue/compiler-sfc')
const { parse: parseTemplate } = require('@vue/compiler-dom')
const postcss = require('postcss')

const frontend = path.resolve(__dirname, '../..')
const localRequire = createRequire(path.join(frontend, 'package.json'))
const read = relative => fs.readFileSync(path.join(__dirname, relative), 'utf8')

function evaluate(code, globals = {}, requireModule = localRequire) {
  const mod = { exports: {} }
  vm.runInNewContext(code, { module: mod, exports: mod.exports, require: requireModule, ...globals })
  return mod.exports
}

async function buildRegistry(t, seventh = false) {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'theme-integration-'))
  t.after(() => fs.rmSync(temporary, { recursive: true, force: true }))
  const themeTree = path.join(temporary, 'theme')
  fs.cpSync(__dirname, themeTree, { recursive: true, filter: source => !source.endsWith('.test.cjs') })
  assert.equal(fs.readFileSync(path.join(themeTree, 'index.ts'), 'utf8'), read('index.ts'))
  if (seventh) {
    const directory = path.join(themeTree, 'seventh-fixture')
    fs.mkdirSync(directory)
    fs.writeFileSync(path.join(directory, 'manifest.ts'),
      "import original from '../illustration-studio/manifest'; export default { ...original, id: 'seventh-fixture', name: '临时第七主题' }")
  }
  // 使用真实 Vite glob 插件；无替换 glob、手工枚举、开发服务器或磁盘构建产物。
  const { build } = await import('vite')
  const result = await build({
    configFile: false, root: temporary, cacheDir: path.join(temporary, '.vite'), logLevel: 'silent',
    build: {
      write: false, minify: false, ssr: path.join(themeTree, 'index.ts'),
      rollupOptions: { output: { format: 'cjs', inlineDynamicImports: true } },
    },
  })
  assert.ok(!Array.isArray(result))
  const entry = result.output.find(output => output.type === 'chunk' && output.isEntry)
  assert.ok(entry, '应生成可由 Node 求值的入口 bundle')
  assert.doesNotMatch(entry.code, /import\.meta\.glob/)
  return evaluate(entry.code)
}

function createEnvironment() {
  const variables = new Map(), storage = new Map(), listeners = new Set()
  const root = {
    dataset: {}, style: { setProperty: (key, value) => variables.set(key, value) },
    classList: { toggle(name, enabled) { this[name] = enabled } },
  }
  return {
    root, variables, listeners,
    window: {
      localStorage: {
        getItem: key => storage.get(key) ?? null,
        setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key),
      },
      matchMedia: () => ({ matches: false,
        addEventListener: (_, fn) => listeners.add(fn), removeEventListener: (_, fn) => listeners.delete(fn) }),
    },
    document: { documentElement: root },
  }
}

function loadStore(registryApi, environment) {
  // esbuild 不实现 Vite glob；仅把入口边界接到刚经真实 Vite 构建的注册表。
  const code = buildSync({
    entryPoints: [path.join(frontend, 'src/stores/theme.ts')], bundle: true,
    packages: 'external', platform: 'node', format: 'cjs', write: false,
    external: ['../theme'],
  }).outputFiles[0].text
  return evaluate(code, environment, id => id === '../theme' ? registryApi : localRequire(id))
}

function memoryRenderer() {
  const node = (type, text = '') => ({ type, text, props: {}, children: [], parent: null })
  const remove = child => {
    if (!child.parent) return
    const siblings = child.parent.children
    siblings.splice(siblings.indexOf(child), 1)
    child.parent = null
  }
  return {
    container: node('root'),
    renderer: createRenderer({
      createElement: type => node(type), createText: text => node('#text', text),
      createComment: text => node('#comment', text),
      setText: (target, text) => { target.text = text },
      setElementText(target, text) {
        for (const child of target.children) child.parent = null
        target.children = []; target.text = text
      },
      parentNode: target => target.parent,
      nextSibling: target => target.parent?.children[target.parent.children.indexOf(target) + 1] ?? null,
      patchProp: (target, key, _old, value) => { target.props[key] = value },
      insert(child, parent, anchor = null) {
        remove(child)
        const index = anchor === null ? parent.children.length : parent.children.indexOf(anchor)
        assert.ok(index >= 0, '插入锚点必须属于父节点')
        parent.children.splice(index, 0, child); child.parent = parent
      },
      remove,
    }),
  }
}

test('真实 Vue 内存挂载：6×2 切换保持业务实例、草稿和模拟编辑状态（非 Tiptap DOM 选区验收）', async t => {
  const api = await buildRegistry(t)
  const environment = createEnvironment()
  const { useThemeStore } = loadStore(api, environment)
  const pinia = createPinia()
  const store = useThemeStore(pinia)
  t.after(() => { store.dispose(); store.$dispose(); pinia._e.stop() })
  store.init()
  let setups = 0, mounts = 0, unmounts = 0, editorInstances = 0, parentRenders = 0
  let business
  const BusinessEditor = defineComponent({
    name: 'BusinessEditorFixture',
    setup() {
      setups++
      const draft = ref('初始正文')
      // 仅模拟编辑器拥有的对象身份，不构造 Tiptap 或浏览器 Selection。
      const editor = { instance: ++editorInstances, selection: { anchor: 2, head: 7 }, undo: [] }
      business = { draft, editor }
      onMounted(() => { mounts++ })
      onUnmounted(() => { unmounts++ })
      return () => h('textarea', { value: draft.value, onInput: event => {
        editor.undo.push(draft.value); draft.value = event.target.value
      } })
    },
  })
  const Parent = defineComponent({
    setup() {
      const theme = useThemeStore()
      return () => {
        parentRenders++
        return h('section', { 'data-style': theme.themeId, 'data-theme': theme.resolved }, [h(BusinessEditor)])
      }
    },
  })
  const { renderer, container } = memoryRenderer()
  const app = renderer.createApp(Parent)
  app.use(pinia); app.mount(container)
  t.after(() => app.unmount())
  const section = container.children[0], textarea = section.children[0]
  const { editor } = business, { selection, undo } = editor
  textarea.props.onInput({ target: { value: '尚未保存的输入草稿' } })
  await nextTick()
  assert.deepEqual(undo, ['初始正文'])
  const themes = store.availableThemes
  assert.equal(themes.length, 6)
  let combinations = 0
  for (const manifest of themes) for (const mode of ['dark', 'light']) {
    const renders = parentRenders
    store.setTheme(manifest.id); store.setMode(mode)
    await nextTick()
    combinations++
    assert.ok(parentRenders > renders, `${manifest.id}/${mode} 必须真实触发父组件更新`)
    assert.equal(section.props['data-style'], manifest.id)
    assert.equal(section.props['data-theme'], mode)
    assert.equal(environment.root.dataset.style, manifest.id)
    assert.equal(environment.root.dataset.theme, mode)
    assert.equal(environment.root.classList.dark, mode === 'dark')
    for (const name of api.TOKEN_NAMES) {
      assert.equal(environment.variables.get(`--theme-${name}`), manifest.tokens[mode][name])
    }
    assert.equal(container.children[0], section)
    assert.equal(section.children[0], textarea)
    assert.equal(business.editor, editor)
    assert.equal(editor.selection, selection)
    assert.deepEqual(selection, { anchor: 2, head: 7 })
    assert.equal(editor.undo, undo)
    assert.deepEqual(undo, ['初始正文'])
    assert.equal(business.draft.value, '尚未保存的输入草稿')
    assert.equal(textarea.props.value, business.draft.value)
    assert.equal(setups, 1); assert.equal(mounts, 1)
    assert.equal(editorInstances, 1); assert.equal(unmounts, 0)
  }
  assert.equal(combinations, 12)
  app.unmount()
  assert.equal(unmounts, 1)
  store.dispose()
  assert.equal(environment.listeners.size, 0)
})

test('独立 os.tmpdir 主题副本：真实 Vite glob 自动发现第七 manifest，真实 store 可选择', async t => {
  const originalDirectories = fs.readdirSync(__dirname).sort()
  const api = await buildRegistry(t, true)
  const registry = api.themeRegistry
  assert.equal(registry.availableThemes.length, 7)
  assert.equal(new Set(Array.from(registry.availableThemes, item => item.id)).size, 7)
  assert.equal(registry.has('seventh-fixture'), true)
  assert.equal(registry.get('seventh-fixture').name, '临时第七主题')
  const environment = createEnvironment()
  const pinia = createPinia()
  const store = loadStore(api, environment).useThemeStore(pinia)
  t.after(() => { store.dispose(); store.$dispose(); pinia._e.stop() })
  store.init()
  assert.equal(store.availableThemes.length, 7)
  store.setTheme('seventh-fixture')
  for (const mode of ['light', 'dark']) {
    store.setMode(mode)
    assert.equal(store.themeId, 'seventh-fixture')
    assert.equal(environment.root.dataset.style, 'seventh-fixture')
    assert.equal(environment.root.dataset.theme, mode)
    for (const name of api.TOKEN_NAMES) {
      assert.equal(environment.variables.get(`--theme-${name}`), registry.get('seventh-fixture').tokens[mode][name])
    }
  }
  assert.deepEqual(fs.readdirSync(__dirname).sort(), originalDirectories)
  assert.equal(fs.existsSync(path.join(__dirname, 'seventh-fixture')), false)
})

test('真实 CSS 桥接：所有变量引用存在、依赖无环且接入应用入口', () => {
  const code = buildSync({
    stdin: { contents: "export * from './contract'; export { default as manifests } from './builtin.manifest'", loader: 'ts', resolveDir: __dirname },
    bundle: true, loader: { '.css': 'empty', '.svg': 'dataurl' }, packages: 'external', platform: 'node', format: 'cjs', write: false,
  }).outputFiles[0].text
  const { TOKEN_NAMES, manifests } = evaluate(code)
  const tokens = new Set(Array.from(TOKEN_NAMES, name => `--theme-${name}`))
  const css = postcss.parse(read('bridge.css'))
  const references = value => Array.from(value.matchAll(/var\(\s*(--[\w-]+)/g), match => match[1])
  const edges = new Map()
  css.walkDecls(declaration => {
    if (!declaration.prop.startsWith('--')) return
    if (!edges.has(declaration.prop)) edges.set(declaration.prop, new Set())
    for (const dependency of references(declaration.value)) edges.get(declaration.prop).add(dependency)
  })
  assert.ok(edges.size > 50, '必须检查真实兼容桥接，而非空样本')
  css.walkDecls(declaration => {
    for (const variable of references(declaration.value)) {
      assert.ok(tokens.has(variable) || edges.has(variable), `${declaration.prop} 引用了未定义的 ${variable}`)
    }
  })
  const visited = new Set(), active = new Set()
  function visit(variable) {
    assert.ok(!active.has(variable), `CSS 变量存在循环：${[...active, variable].join(' -> ')}`)
    if (visited.has(variable)) return
    active.add(variable)
    for (const dependency of edges.get(variable) ?? []) visit(dependency)
    active.delete(variable); visited.add(variable)
  }
  for (const variable of edges.keys()) visit(variable)
  for (const manifest of manifests) for (const mode of ['light', 'dark']) {
    for (const name of TOKEN_NAMES) {
      assert.ok(manifest.tokens[mode][name]?.trim(), `${manifest.id}/${mode}/${name} 缺失`)
      assert.deepEqual(references(manifest.tokens[mode][name]), [], '终端 token 不应继续引用变量')
    }
  }
  assert.match(read('../main.ts'), /import\s+['"]\.\/theme\/bridge\.css['"]/)
})

function templateOf(relative) {
  const { descriptor, errors } = parseSfc(read(relative))
  assert.deepEqual(errors, [])
  assert.ok(descriptor.template)
  return { descriptor, ast: parseTemplate(descriptor.template.content) }
}

function walkElements(node, visitor, ancestors = []) {
  if (node.type === 1) visitor(node, ancestors)
  for (const child of node.children ?? []) walkElements(child, visitor, node.type === 1 ? [...ancestors, node] : ancestors)
}

test('真实 App 无主题 key/路由主题条件，ThemeArtwork 是独立装饰组件', () => {
  const { descriptor, ast } = templateOf('../App.vue')
  const script = descriptor.scriptSetup.content
  assert.match(script, /import\s+ThemeArtwork\s+from\s+['"]@\/components\/ThemeArtwork\.vue['"]/)
  let routes = 0, artworks = 0
  walkElements(ast, (node, ancestors) => {
    for (const prop of node.props) {
      if (prop.type === 7 && prop.name === 'bind' && prop.arg?.content === 'key') {
        assert.doesNotMatch(prop.exp?.content ?? '', /theme|resolved|mode|data-style/i, `${node.tag} 不应按主题重建`)
      }
    }
    if (node.tag === 'RouterView') {
      routes++
      for (const element of [...ancestors, node]) for (const prop of element.props) {
        if (prop.type === 7 && ['if', 'else-if', 'for', 'bind'].includes(prop.name)) {
          if (prop.name === 'bind' && prop.arg?.content !== 'key') continue
          assert.doesNotMatch(prop.exp?.content ?? '', /\btheme\b/, '业务路由不可由主题条件销毁')
        }
      }
      assert.ok(!ancestors.some(element => element.tag === 'ThemeArtwork'))
    }
    if (node.tag === 'ThemeArtwork') {
      artworks++
      assert.equal(node.children.length, 0, '插画不能包裹业务内容')
    }
  })
  assert.ok(routes > 0); assert.ok(artworks > 0)
  assert.doesNotMatch(descriptor.template.content, /v-html/)
  const artwork = templateOf('../components/ThemeArtwork.vue')
  assert.match(artwork.descriptor.scriptSetup.content, /themeRegistry\.get\(theme\.themeId\)/)
  assert.doesNotMatch(artwork.descriptor.scriptSetup.content, /@\/views|NoteEditor|@tiptap|vue-router/)
  let decorativeNodes = 0
  walkElements(artwork.ast, node => {
    assert.ok(!['RouterView', 'slot', 'NoteEditor', 'textarea'].includes(node.tag))
    if (node.props.some(prop => prop.type === 7 && prop.name === 'html')) {
      decorativeNodes++
      assert.ok(node.props.some(prop => prop.name === 'aria-hidden' && prop.value?.content === 'true'))
      assert.ok(node.props.some(prop => prop.type === 7 && prop.name === 'html' && prop.exp?.content === 'manifest.decorativeSvg'))
    }
  })
  assert.equal(decorativeNodes, 1)
})
