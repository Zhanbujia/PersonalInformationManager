const { test } = require('node:test')
const assert = require('node:assert/strict')
const { buildSync } = require('esbuild')
const { createRequire } = require('node:module')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

function setup() {
  let token = 'A', base = '/api', user = 'account-A'
  const storage = new Map()
  const doc = { hidden: false }
  const timers = new Map()
  let serial = 0
  const calls = []
  const client = { getToken: () => token,
    http: { get: async (url) => {
      calls.push(url)
      if (url.includes('preview')) return { periodStart: '2026-11-01', periodEnd: '2026-11-07' }
      if (url.includes('jobs')) return { status: 'running' }
      return { items: [], hasMore: false }
    } }, api: async () => ({ jobId: 7 }) }
  const entry = fs.readFileSync(path.join(__dirname, 'digests.ts'), 'utf8')
    .replace("import * as client from '@/api/client'", 'const client = globalThis.client')
    .replace("import { getApiBase } from '@/api/endpoint'", 'const getApiBase = globalThis.getApiBase')
  const code = buildSync({ stdin: { contents: entry, loader: 'ts', resolveDir: __dirname },
    bundle: true, packages: 'external', platform: 'node', format: 'cjs', write: false }).outputFiles[0].text
  const mod = { exports: {} }
  vm.runInNewContext(code, { module: mod, exports: mod.exports,
    require: createRequire(path.join(__dirname, '../../package.json')), client, getApiBase: () => base,
    document: doc, crypto: { randomUUID: () => `request-${++serial}` },
    localStorage: { getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key) },
    setTimeout: fn => { const id = ++serial; timers.set(id, fn); return id },
    clearTimeout: id => timers.delete(id) })
  return { c: mod.exports.useDigestController(() => user), client, doc, timers, storage, calls,
    account: value => { user = value }, token: value => { token = value }, base: value => { base = value } }
}
const flush = () => new Promise(resolve => setImmediate(resolve))
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r }); return { promise, resolve } }

test('周期乱序不覆盖，加载和提交冻结，离页停止轮询', async () => {
  const { c, client, timers } = setup()
  const weekly = deferred(), monthly = deferred(), post = deferred()
  client.http.get = url => url.includes('preview') ? (url.includes('weekly') ? weekly.promise : monthly.promise)
    : Promise.resolve(url.includes('jobs') ? { status: 'running' } : { items: [], hasMore: false })
  let posts = 0
  client.api = () => { posts++; return post.promise }
  c.start()
  await c.submit()
  assert.equal(posts, 0)
  c.switchKind('monthly')
  monthly.resolve({ periodStart: 'monthly', periodEnd: 'end' }); await flush()
  weekly.resolve({ periodStart: 'weekly', periodEnd: 'end' }); await flush()
  assert.equal(c.range.value.periodStart, 'monthly')
  const submission = c.submit()
  c.switchKind('weekly')
  await c.submit()
  assert.equal(c.kind.value, 'monthly')
  assert.equal(posts, 1)
  post.resolve({ jobId: 7 }); await submission; await flush()
  assert.equal(timers.size, 1)
  c.stop()
  assert.equal(timers.size, 0)
})

test('网络失败保留任务，恢复仅查原任务，明确失败后才允许重新生成', async () => {
  const { c, client, timers } = setup()
  c.start(); await flush()
  let posts = 0
  client.api = async () => { posts++; return { jobId: 7 } }
  const get = client.http.get
  client.http.get = async url => { if (url.includes('jobs')) throw new Error('offline'); return get(url) }
  await c.submit(); await flush()
  assert.equal(c.pending.value.jobId, 7)
  assert.match(c.error.value, /查询中断/)
  assert.equal(timers.size, 0)
  c.stop(); c.start(); await flush()
  assert.equal(c.pending.value.jobId, 7)
  assert.equal(posts, 1)
  client.http.get = async url => url.includes('jobs') ? { status: 'failed', error: 'model failed' } : get(url)
  c.resume(); await flush()
  assert.equal(c.pending.value.failed, 'model failed')
  c.acknowledgeFailure()
  assert.equal(c.pending.value, null)
  c.stop()
})

test('提交响应丢失后重用请求键；旧账号响应不回写；服务器账号隔离', async () => {
  const { c, client, account, token, base, storage } = setup()
  c.start(); await flush()
  const keys = []
  client.api = async (_, init) => { keys.push(init.headers['Idempotency-Key']); throw new Error('offline') }
  await c.submit()
  c.stop(); c.start(); await flush()
  await c.submit()
  assert.equal(keys[0], keys[1])
  const response = deferred()
  client.api = () => response.promise
  const submitting = c.submit()
  account('account-B'); token('B'); c.start(); await flush()
  response.resolve({ jobId: 99 }); await submitting
  assert.equal(c.pending.value, null)
  account('account-A'); token('new-A'); c.start(); await flush()
  assert.equal(c.pending.value.requestKey, keys[0])
  base('/other-api'); c.start(); await flush()
  assert.equal(c.pending.value, null)
  assert.equal(storage.size, 1)
  c.stop()
})

test('在途查询离页不回写、前台续查与服务端历史分页', async () => {
  const { c, client, doc, timers } = setup()
  c.start(); await flush()
  const job = deferred()
  const offsets = []
  const get = client.http.get
  client.http.get = url => {
    if (url.includes('jobs')) return job.promise
    if (url.includes('paginated')) {
      offsets.push(url)
      return Promise.resolve({ items: [{ id: offsets.length === 1 ? 'one' : 'two' }], hasMore: true })
    }
    return get(url)
  }
  await c.loadList()
  await c.loadList(true)
  assert.match(offsets[1], /offset=1/)
  await c.submit(); await flush()
  c.stop()
  job.resolve({ status: 'failed', error: 'old' }); await flush()
  assert.equal(c.pending.value.failed, undefined)
  doc.hidden = true; c.start(); await flush()
  assert.equal(timers.size, 0)
  client.http.get = async url => url.includes('jobs') ? { status: 'running' } : get(url)
  doc.hidden = false; c.resume(); await flush()
  assert.equal(timers.size, 1)
  c.stop()
})
