const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const { transformSync } = require('esbuild')
const { ref } = require('vue')
function setup() {
  const source = fs.readFileSync(__dirname + '/Todos.vue', 'utf8').split('<script setup lang="ts">')[1].split('</script>')[0]
    .replace(/^import .*$/gm, '')
  const messages = []
  const store = { saving: false, create: async () => {}, fetch: async () => {}, groups: [], open: [], today: [], completed: [], busy: {}, errors: {} }
  const context = {
    ref, onMounted() {},
    computed: (fn) => ({ get value() { return fn() } }),
    useRouter: () => ({ push: async () => {} }),
    useItemsStore: () => ({ get: async () => ({}) }),
    useTodosStore: () => store,
    captureTodosSession: () => 'A', isTodosSessionCurrent: () => true,
    ElMessage: { error: m => messages.push(m), success: () => {}, warning: () => {} },
  }
  vm.createContext(context)
  vm.runInContext(transformSync(source + '\nglobalThis.actions = { add, onKeydown, text, due, composing, draftVersion }', { loader: 'ts', format: 'cjs' }).code, context)
  return { ...context.actions, store, messages }
}
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r }); return { promise, resolve } }
test('IME Enter和229不提交，普通Enter只提交一次', async () => {
  const s = setup(); let writes = 0
  s.text.value = '待办'; s.store.create = async () => { writes++ }
  for (const event of [{ key: 'Enter', isComposing: true }, { key: 'Enter', keyCode: 229 }]) s.onKeydown(event)
  s.composing.value = true; s.onKeydown({ key: 'Enter' }); s.composing.value = false
  assert.equal(writes, 0)
  let prevented = false
  s.onKeydown({ key: 'Enter', preventDefault() { prevented = true } })
  await Promise.resolve()
  assert.equal(writes, 1); assert.equal(prevented, true)
})
test('成功只清除原快照，期间编辑过的草稿保留', async () => {
  const s = setup(); const wait = deferred()
  s.text.value = '原草稿'; s.due.value = '2026-12-04'
  s.store.create = () => wait.promise
  const saving = s.add()
  s.text.value = '新草稿'; s.draftVersion.value++
  wait.resolve(); await saving
  assert.equal(s.text.value, '新草稿'); assert.equal(s.due.value, '2026-12-04')
  s.store.create = async () => {}; await s.add()
  assert.equal(s.text.value, ''); assert.equal(s.due.value, '')
})
test('编辑后恢复相同文本仍保留，失败草稿不丢失', async () => {
  const s = setup(); const wait = deferred()
  s.text.value = '草稿'; s.store.create = () => wait.promise
  const saving = s.add(); s.draftVersion.value += 2
  wait.resolve(); await saving
  assert.equal(s.text.value, '草稿')
  s.store.create = async () => { throw Error('写入失败') }
  await s.add(); assert.equal(s.text.value, '草稿'); assert.equal(s.messages[0], '写入失败')
})
