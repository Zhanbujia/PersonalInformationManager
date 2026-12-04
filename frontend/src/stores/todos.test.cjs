const { test } = require('node:test')
const assert = require('node:assert/strict')
const { buildSync } = require('esbuild')
const { createRequire } = require('node:module')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const { createPinia, setActivePinia } = require('pinia')
function setup() {
  setActivePinia(createPinia())
  let token = 'A'
  const client = { getToken: () => token, http: {} }
  const entry = fs.readFileSync(path.join(__dirname, 'todos.ts'), 'utf8')
    .replace("import * as client from '@/api/client'", 'const client = globalThis.client')
    .replace("import { getApiBase } from '@/api/endpoint'", "const getApiBase = () => '/api'")
  const code = buildSync({ stdin: { contents: entry, loader: 'ts', resolveDir: __dirname }, bundle: true, packages: 'external', platform: 'node', format: 'cjs', write: false }).outputFiles[0].text
  const mod = { exports: {} }
  vm.runInNewContext(code, { module: mod, exports: mod.exports, client, crypto: require('node:crypto'), require: createRequire(path.join(__dirname, '../../package.json')) })
  return { store: mod.exports.useTodosStore(), client, switchSession: () => { token = 'B' } }
}
const todo = { id: 'one', text: '待办', status: 'open', dueDate: null, priority: 2 }
const page = (items = [todo], total = items.length, hasMore = false) => ({ items, groups: [{ bucket: 'someday', label: '没有期限', todos: items }], total, hasMore })
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r }); return { promise, resolve } }

test('创建成功刷新失败仍成功，分组和open保留写入结果', async () => {
  const { store, client } = setup()
  client.http.post = async () => todo
  client.http.get = async () => { throw Error('offline') }
  assert.equal((await store.create('待办')).id, 'one')
  assert.equal(store.open.length, 1)
  assert.equal(store.groups[0].todos.length, 1)
  assert.match(store.refreshError, /已保存/)
})
test('不确定写失败后相同操作重用clientId，成功后生成新键', async () => {
  const { store, client } = setup()
  const ids = []
  client.http.get = async () => page()
  client.http.post = async (_, body) => { ids.push(body.clientId); if (ids.length === 1) throw Error('offline'); return todo }
  await assert.rejects(store.create('待办'))
  await store.create('待办')
  await store.create('待办')
  assert.equal(ids[0], ids[1])
  assert.notEqual(ids[1], ids[2])
})
test('提交锁阻止并发，逐条完成锁和失败反馈可重试', async () => {
  const { store, client } = setup()
  const wait = deferred()
  let writes = 0
  client.http.post = () => { writes++; return wait.promise }
  client.http.get = async () => page()
  const first = store.create('待办')
  await assert.rejects(store.create('待办'), /正在保存/)
  wait.resolve(todo); await first
  assert.equal(writes, 1)
  const patch = deferred()
  client.http.patch = () => { writes++; return patch.promise }
  const toggle = store.toggle(todo)
  await store.toggle(todo)
  assert.equal(store.busy.one, true)
  patch.resolve({ ...todo, status: 'done' }); await toggle
  assert.equal(writes, 2)
  client.http.patch = async () => { throw Error('写失败') }
  await assert.rejects(store.toggle(todo), /写失败/)
  assert.equal(store.errors.one, '写失败')
  assert.equal(store.busy.one, undefined)
})
test('完成成功而刷新失败不抛错，不恢复已完成项', async () => {
  const { store, client } = setup()
  store.open = [todo]; store.groups = page().groups; store.total = 1
  client.http.patch = async () => ({ ...todo, status: 'done' })
  client.http.get = async () => { throw Error('offline') }
  await store.toggle(todo)
  assert.equal(store.open.length, 0)
  assert.equal(store.groups[0].todos.length, 0)
  assert.equal(store.total, 0)
  assert.match(store.refreshError, /已保存/)
})
test('分页参数和total/hasMore，不受200或500限制', async () => {
  const { store, client } = setup()
  client.http.get = async url => {
    if (url.startsWith('/todos?')) return { items: [{ ...todo, id: 'summary' }] }
    assert.match(url, /limit=50&offset=500/)
    return page([todo], 701, true)
  }
  await store.fetch(500)
  assert.equal(store.total, 701)
  assert.equal(store.hasMore, true)
  assert.equal(store.offset, 500)
  assert.equal(store.open[0].id, 'summary')
  assert.equal(store.groups[0].todos[0].id, 'one')
})
test('旧请求与旧会话不回写，最新请求维护loading', async () => {
  const { store, client, switchSession } = setup()
  const a = deferred(), b = deferred()
  client.http.get = () => a.promise
  const first = store.fetch()
  client.http.get = () => b.promise
  const second = store.fetch()
  a.resolve(page()); await first
  assert.equal(store.loading, true)
  switchSession(); b.resolve(page()); await second
  assert.equal(store.open.length, 0)
  assert.equal(store.loading, false)
})
test('中央会话接口存在时实际调用并拒绝过期会话', async () => {
  const { store, client } = setup()
  let current = true, assertions = 0
  client.captureSession = () => 'central-A'
  client.isSessionCurrent = s => { assert.equal(s, 'central-A'); return current }
  client.assertSession = s => { assertions++; assert.equal(s, 'central-A') }
  const wait = deferred()
  client.http.post = () => wait.promise
  const saving = store.create('待办')
  current = false; wait.resolve(todo); await saving
  assert.equal(assertions, 1)
  assert.equal(store.open.length, 0)
})
test('写入前发起的旧刷新不能复活已完成项', async () => {
  const { store, client } = setup()
  const old = deferred(), fresh = deferred()
  client.http.get = () => old.promise
  const loading = store.fetch()
  store.open = [todo]; store.groups = page().groups; store.total = 1
  client.http.patch = async () => ({ ...todo, status: 'done' })
  client.http.get = () => fresh.promise
  const saving = store.toggle(todo)
  await Promise.resolve()
  old.resolve(page()); await loading
  assert.equal(store.open.length, 0)
  fresh.resolve(page([], 0)); await saving
  assert.equal(store.open.length, 0)
})
test('旧会话写入响应不污染当前列表', async () => {
  const { store, client, switchSession } = setup()
  const wait = deferred()
  client.http.post = () => wait.promise
  const saving = store.create('待办')
  switchSession(); wait.resolve(todo); await saving
  assert.equal(store.open.length, 0)
})
