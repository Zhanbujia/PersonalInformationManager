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
  class ApiError extends Error { constructor(status, code, message) { super(message); this.status = status; this.code = code } }
  const client = { ApiError, getToken: () => token, http: { get: async () => ({ collections: [], items: [], total: 0, summary: {} }) } }
  let entry = fs.readFileSync(path.join(__dirname, 'library.ts'), 'utf8')
    .replace("import * as client from '@/api/client'", 'const client = globalThis.client')
    .replace("import { http, ApiError, downloadFile } from '@/api/client'", 'const { http, ApiError, downloadFile } = client')
    .replace("import { getApiBase } from '@/api/endpoint'", "const getApiBase = () => '/api'")
  const code = buildSync({ stdin: { contents: entry, loader: 'ts', resolveDir: __dirname }, bundle: true,
    packages: 'external', platform: 'node', format: 'cjs', write: false }).outputFiles[0].text
  const mod = { exports: {} }
  vm.runInNewContext(code, { module: mod, exports: mod.exports, client, URLSearchParams,
    AbortController,
    FormData: class { append() {} }, require: createRequire(path.join(__dirname, '../../package.json')) })
  return { store: mod.exports.useLibraryStore(), client, switchSession: () => { token = 'B' } }
}
const deferred = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b }); return { promise, resolve, reject } }

test('列表最新请求优先，旧finally不关闭新加载态，静默刷新不闪加载', async () => {
  const { store, client } = setup()
  const a = deferred(), b = deferred()
  client.http.get = () => a.promise
  const first = store.fetchFiles()
  store.q = 'new'
  client.http.get = () => b.promise
  const second = store.fetchFiles()
  a.resolve({ items: [{ id: 'old' }], total: 1 }); await first
  assert.equal(store.loading, true)
  b.resolve({ items: [{ id: 'new' }], total: 1 }); await second
  assert.equal(store.files[0].id, 'new')
  const poll = deferred(); client.http.get = () => poll.promise
  const pending = store.fetchFiles(true, true)
  assert.equal(store.loading, false)
  store.q = 'changed-during-debounce'
  poll.resolve({ items: [{ id: 'poll' }], total: 1 }); await pending
  assert.equal(store.files[0].id, 'new')
})

test('逐文件汇总不被刷新错误覆盖，重试只发送失败子集且保留分类', async () => {
  const { store, client } = setup()
  let uploaded = 0
  client.http.upload = async () => {
    uploaded++
    if (uploaded === 2) throw new client.ApiError(409, 'duplicate_content', 'dup')
    if (uploaded === 3) throw new Error('offline')
    return { id: 'ok' }
  }
  client.http.get = async () => { throw new Error('refresh failed') }
  const files = ['a', 'b', 'c', 'd'].map(name => ({ name }))
  const result = await store.uploadFiles(files, 'folder')
  assert.equal(result.ok, 2); assert.equal(result.dup, 1); assert.equal(result.failed, 1)
  assert.equal(result.notAttempted, 0); assert.ok(result.refreshError)
  assert.equal(store.uploading, false)
  const retried = await store.retryFailedUploads()
  assert.equal(uploaded, 5); assert.equal(retried.results.length, 1)
  assert.equal(retried.results[0].file.name, 'c'); assert.equal(retried.collectionId, 'folder')
})

test('会话改变不再发送剩余文件，也不回写旧会话列表', async () => {
  const { store, client, switchSession } = setup()
  let uploads = 0
  client.http.upload = async () => { uploads++; switchSession(); return { id: 'old' } }
  const batch = await store.uploadFiles([{ name: 'one' }, { name: 'two' }], null)
  assert.equal(uploads, 1); assert.equal(batch.notAttempted, 1)
  assert.equal(store.uploadBatch, null); assert.equal(store.uploading, false)
  const response = deferred(); client.http.get = () => response.promise
  const request = store.fetchFiles();
  client.getToken = () => 'C'
  response.resolve({ items: [{ id: 'stale' }], total: 1 }); await request
  assert.equal(store.files.length, 0)
})

test('静默轮询不重叠，上传并发被拒绝，失败子集不可跨会话重试', async () => {
  const { store, client, switchSession } = setup()
  const pending = deferred(); let reads = 0
  client.http.get = () => { reads++; return pending.promise }
  const first = store.fetchFiles(true, true)
  await store.fetchFiles(true, true)
  assert.equal(reads, 1)
  pending.resolve({ items: [], total: 0 }); await first
  const upload = deferred(); client.http.upload = () => upload.promise
  client.http.get = async () => ({ collections: [], items: [], total: 0, summary: {} })
  const uploading = store.uploadFiles([{ name: 'a' }], null)
  await assert.rejects(store.uploadFiles([{ name: 'b' }], null), /已有上传/)
  upload.reject(new Error('failed')); await uploading
  switchSession()
  await assert.rejects(store.retryFailedUploads(), /会话已变化/)
  assert.equal(store.uploadBatch, null)
})

test('导入筛选分页在服务端执行，乱序响应不覆盖新分组', async () => {
  const { store, client } = setup()
  const old = deferred(), latest = deferred(); const urls = []
  client.http.get = url => { urls.push(url); return urls.length === 1 ? old.promise : latest.promise }
  const first = store.fetchImports()
  store.importFilter = 'failed'; store.importPage = 2
  const second = store.fetchImports()
  latest.resolve({ items: [{ id: 'failed' }], total: 25, summary: { total: 100 } }); await second
  old.resolve({ items: [{ id: 'old' }], total: 1, summary: { total: 1 } }); await first
  assert.equal(store.importTasks[0].id, 'failed'); assert.equal(store.importSummary.total, 100)
  assert.match(urls[1], /status=failed/); assert.match(urls[1], /offset=10/)
})

test('上传进度按字节累计，并在上传中实时反映到批次状态', async () => {
  const { store, client } = setup()
  const files = [{ name: 'a', size: 100 }, { name: 'b', size: 300 }]
  const seen = []
  client.http.upload = async (path, form, signal, onProgress) => {
    const cur = () => store.uploadBatch?.results[(store.uploadBatch.currentIndex || 1) - 1]
    onProgress?.({ loaded: 40, total: 100 })
    seen.push({ status: cur()?.status, loaded: cur()?.loaded, bytes: store.uploadBatch?.currentLoaded })
    return { id: 'x' }
  }
  const batch = await store.uploadFiles(files, null)
  assert.equal(batch.bytesTotal, 400)
  assert.equal(batch.bytesDone, 400)
  assert.deepEqual(seen, [
    { status: 'uploading', loaded: 40, bytes: 40 },
    { status: 'uploading', loaded: 40, bytes: 40 },
  ])
})
