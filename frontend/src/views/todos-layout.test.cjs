const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const { transformSync } = require('esbuild')
const { parse, compileScript } = require('@vue/compiler-sfc')
const vue = require('vue')
const { renderToString } = require('@vue/server-renderer')

const source = fs.readFileSync(__dirname + '/Todos.vue', 'utf8')
const { descriptor } = parse(source)
const compiled = transformSync(compileScript(descriptor, {
  id: 'todos-layout', inlineTemplate: true,
}).content, { loader: 'ts', format: 'cjs' }).code

function setup(patch = {}, done = false) {
  const store = vue.reactive({
    groups: [], completed: [], total: 0, completedTotal: 0,
    offset: 0, completedOffset: 0, pageSize: 50, completedPageSize: 30,
    hasMore: false, loading: false, completedLoading: false,
    error: '', refreshError: '', completedError: '', saving: false,
    busy: {}, errors: {}, ...patch,
  })
  const context = {
    module: { exports: {} },
    exports: {},
    require(name) {
      if (name === 'vue') return vue
      if (name === 'vue-router') return { useRouter: () => ({}) }
      if (name === 'element-plus') return { ElMessage: {} }
      if (name.endsWith('AppIcon.vue')) return { __esModule: true, default: { render: () => null } }
      if (name === '@/stores/items') return { useItemsStore: () => ({}) }
      if (name === '@/stores/todos') return { useTodosStore: () => store }
      throw Error(name)
    },
  }
  vm.runInNewContext(done ? compiled.replace('ref)("open")', 'ref)("done")') : compiled, context)
  const script = descriptor.scriptSetup.content.replace(/^import .*$/gm, '')
  const logic = {
    ref: vue.ref, computed: vue.computed, onMounted() {},
    useRouter: () => ({}), useItemsStore: () => ({}), useTodosStore: () => store,
  }
  vm.runInNewContext(transformSync(script + '\nglobalThis.layout = { visibleGroups, showOpenPager, showCompletedPager, previousOpenOffset, previousCompletedOffset }', {
    loader: 'ts', format: 'cjs',
  }).code, logic)
  return {
    store, ...logic.layout,
    render: () => renderToString(vue.createSSRApp(context.module.exports.default)),
  }
}
const todo = { id: 'one', text: '布局测试任务', priority: 2, status: 'open' }
const group = (todos = []) => ({ bucket: 'today', label: '今天', todos })

test('空分组只显示一个整体空态，单页隐藏分页', async () => {
  const s = setup({ groups: [group(), { bucket: 'later', label: '以后', todos: [] }] })
  const html = await s.render()
  assert.equal(s.visibleGroups.value.length, 0)
  assert.equal((html.match(/class="card card-pad empty small"/g) || []).length, 1)
  assert.doesNotMatch(html, /group-head|pager-bar|这里空着/)
})

test('只渲染非空分组，分页位于列表底部', async () => {
  const html = await setup({ groups: [group([todo]), { bucket: 'later', label: '以后', todos: [] }], total: 51, hasMore: true }).render()
  assert.equal((html.match(/class="group card"/g) || []).length, 1)
  assert.doesNotMatch(html, /empty small/)
  assert.ok(html.indexOf('pager-bar') > html.indexOf('布局测试任务'))
})

test('进行中的加载和错误独立，失败或加载不冒充空态，旧列表保留', async () => {
  for (const patch of [{ loading: true }, { error: '加载失败' }, { refreshError: '刷新失败' }, { loading: true, error: '加载失败' }]) {
    const html = await setup({ groups: [group()], ...patch }).render()
    assert.doesNotMatch(html, /empty small/)
    if (patch.loading) assert.match(html, /正在加载待办/)
    if (patch.error || patch.refreshError) assert.match(html, /role="alert"/)
  }
  const html = await setup({ groups: [group([todo])], loading: true, error: '加载失败' }).render()
  assert.match(html, /布局测试任务/)
  assert.match(html, /正在加载待办/)
  assert.match(html, /加载失败/)
})

test('已完成的加载、错误、空态和底部分页正确分离', async () => {
  const empty = await setup({}, true).render()
  assert.match(empty, /还没有已完成的待办/)
  assert.doesNotMatch(empty, /pager-bar/)
  for (const patch of [{ completedLoading: true }, { completedError: '加载失败' }]) {
    const html = await setup(patch, true).render()
    assert.doesNotMatch(html, /empty small/)
    assert.match(html, patch.completedLoading ? /正在加载已完成待办/ : /role="alert"/)
  }
  const html = await setup({ completed: [todo], completedTotal: 31 }, true).render()
  assert.ok(html.indexOf('pager-bar') > html.indexOf('布局测试任务'))
})

test('分页涵盖单页、多页、hasMore 和总数归零后的越界回退', async () => {
  const s = setup()
  assert.equal(s.showOpenPager.value, false)
  assert.equal(s.showCompletedPager.value, false)
  s.store.hasMore = true
  assert.equal(s.showOpenPager.value, true)
  s.store.hasMore = false
  s.store.total = 51
  s.store.completedTotal = 31
  assert.equal(s.showOpenPager.value, true)
  assert.equal(s.showCompletedPager.value, true)
  s.store.offset = 200
  s.store.completedOffset = 120
  assert.equal(s.previousOpenOffset.value, 50)
  assert.equal(s.previousCompletedOffset.value, 30)
  s.store.total = s.store.completedTotal = 0
  assert.equal(s.previousOpenOffset.value, 0)
  assert.equal(s.previousCompletedOffset.value, 0)
  assert.equal(s.showOpenPager.value, true)
  assert.equal(s.showCompletedPager.value, true)
  assert.match(await s.render(), /本页暂无待办/)
  assert.match(await setup({ completedOffset: 60 }, true).render(), /本页暂无已完成待办/)
})

test('输入日期辅助行、响应式字号及轻量阴影保持生效', async () => {
  const html = await setup().render()
  assert.match(html, /class="add-tools"/)
  assert.match(html, /for="todo-due"/)
  assert.match(descriptor.styles[0].content, /\.add-tools\s*\{[^}]*display: flex/s)
  assert.match(descriptor.styles[0].content, /@media[^]*\.add-tools\s*\{[^}]*grid-template-columns: minmax\(0, 1fr\) auto/s)
  assert.match(descriptor.styles[0].content, /\.text\s*\{\s*font-size: 15px/)
  assert.match(descriptor.styles[0].content, /\.todos \.card\s*\{\s*box-shadow: none/)
  assert.doesNotMatch(descriptor.styles[0].content, /box-shadow: var\(--shadow\)/)
})
