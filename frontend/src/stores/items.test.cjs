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
  class ApiError extends Error { constructor(status, code, message, detail) { super(message); Object.assign(this, { status, code, detail }) } }
  const client = { ApiError, getToken: () => token, http: {} }
  const entry = fs.readFileSync(path.join(__dirname, 'items.ts'), 'utf8')
    .replace("import * as client from '@/api/client'", 'const client = globalThis.client')
    .replace("import { http, ApiError } from '@/api/client'", 'const { http, ApiError } = client')
    .replace("import { getApiBase } from '@/api/endpoint'", "const getApiBase = () => '/api'")
  const code = buildSync({ stdin: { contents: entry, loader: 'ts', resolveDir: __dirname }, bundle: true, packages: 'external', platform: 'node', format: 'cjs', write: false }).outputFiles[0].text
  const mod = { exports: {} }
  vm.runInNewContext(code, { module: mod, exports: mod.exports, client, URLSearchParams, FormData: class { append() {} }, require: createRequire(path.join(__dirname, '../../package.json')) })
  return { store: mod.exports.useItemsStore(), client, switchSession: () => { token = 'B' } }
}
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r }); return { promise, resolve } }

test('写入成功但刷新失败仍返回成功，不重发写请求', async () => {
  const { store, client } = setup()
  let writes = 0
  client.http.post = async () => { writes++; return { id: 'created' } }
  client.http.upload = client.http.post
  client.http.get = async () => { throw Error('offline') }
  assert.equal((await store.create('正文')).id, 'created')
  assert.match(store.refreshError, /已保存/)
  assert.equal((await store.upload({})).id, 'created')
  assert.equal(writes, 2)
})
test('重复内容单独返回原记录，不刷新列表', async () => {
  const { store, client } = setup()
  client.http.post = async () => { throw new client.ApiError(409, 'duplicate_content', '重复', { duplicateOf: 'old' }) }
  assert.equal(await store.create('正文'), null)
  assert.equal(store.lastDuplicate, 'old')
})
test('旧请求和旧会话不回写列表，最新请求维护loading', async () => {
  const { store, client, switchSession } = setup()
  const a = deferred(), b = deferred()
  client.http.get = () => a.promise
  const first = store.fetch()
  client.http.get = () => b.promise
  const second = store.fetch()
  a.resolve({ items: [{ id: 'old' }], total: 1 }); await first
  assert.equal(store.loading, true)
  switchSession()
  b.resolve({ items: [{ id: 'new' }], total: 1 }); await second
  assert.equal(store.list.length, 0)
})
test('编辑发送contentVersion且409不改列表', async () => {
  const { store, client } = setup()
  store.list = [{ id: 'one', title: '当前' }]
  client.http.patch = async (url, body) => { assert.equal(body.contentVersion, 4); throw new client.ApiError(409, 'content_conflict', '冲突') }
  await assert.rejects(store.patch('one', { title: '本地', contentVersion: 4 }), /冲突/)
  assert.equal(store.list[0].title, '当前')
})
