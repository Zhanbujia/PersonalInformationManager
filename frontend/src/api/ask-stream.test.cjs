const { test } = require('node:test')
const assert = require('node:assert/strict')
const { buildSync } = require('esbuild')
const { createRequire } = require('node:module')
const path = require('node:path')
const vm = require('node:vm')
const fs = require('node:fs')
const root = path.resolve(__dirname, '..')

function load(file, streaming) {
  const entry = fs.readFileSync(path.join(root, file), 'utf8')
    .replace(/import \{ .*? \} from ['"](?:@\/api\/client|\.\/client)['"]/g,
      'const { http, getToken, authHeaders, ApiError = class extends Error {} } = globalThis.__askClient')
    .replace(/import \{ getApiBase \} from ['"](?:@\/api\/endpoint|\.\/endpoint)['"]/g,
      'const getApiBase = () => "/api"')
    .replace(/import \{ streamAsk \} from '@\/api\/sse'/,
      'const streamAsk = globalThis.__askStream')
  const code = buildSync({ stdin: { contents: entry, loader: 'ts', resolveDir: root },
    bundle: true, packages: 'external', platform: 'node', format: 'cjs', write: false }).outputFiles[0].text
  const mod = { exports: {} }
  const context = { module: mod, exports: mod.exports, require: createRequire(path.join(root, '../package.json')),
    TextDecoder, AbortController, DOMException, Response, fetch: (...args) => globalThis.fetch(...args),
    __askStream: streaming, __askClient: globalThis.__askClient }
  vm.runInNewContext(code, context)
  return mod.exports
}

test('SSE：CRLF分块、done终止、EOF拒绝', async () => {
  globalThis.__askClient = { authHeaders: () => ({}), getToken: () => 'A' }
  const { streamAsk } = load('api/sse.ts')
  const original = globalThis.fetch
  try {
    const bytes = new TextEncoder()
    globalThis.fetch = async () => new Response(new ReadableStream({ start(c) {
      for (const part of ['event: token\r\ndata: {"t":"文字"}\r', '\n\r\n',
        'event: done\r\ndata: {}\r\n\r\n']) c.enqueue(bytes.encode(part))
      c.close()
    } }))
    const events = []
    for await (const ev of streamAsk({}, new AbortController().signal)) events.push(ev.event)
    assert.deepEqual(events, ['token', 'done'])
    globalThis.fetch = async () => new Response('event: token\ndata: {"t":"partial"}\n\n')
    await assert.rejects(async () => {
      for await (const _ of streamAsk({}, new AbortController().signal)) {}
    }, /未收到完成确认/)
  } finally { globalThis.fetch = original }
})

test('store：完成、失败、中断、停止、恢复不重发及旧流隔离', async () => {
  const { createPinia, setActivePinia } = require('pinia')
  let token = 'A'
  let calls = 0
  let mode = 'done'
  let release
  globalThis.__askClient = { getToken: () => token,
    http: { get: async () => ({ sessions: [] }) } }
  const stream = async function* (_, signal) {
    calls++
    yield { event: 'meta', data: { sessionId: 'server-session' } }
    if (mode === 'wait') await new Promise(resolve => { release = resolve })
    if (mode === 'error') { yield { event: 'error', data: { message: '失败' } }; return }
    yield { event: 'token', data: { t: '部分回答' } }
    if (signal.aborted) throw new DOMException('停止', 'AbortError')
    if (mode === 'done' || mode === 'wait') yield { event: 'done', data: {} }
  }
  const { useAskStore } = load('stores/ask.ts', stream)
  setActivePinia(createPinia())
  const store = useAskStore()
  await store.send('问题', ['分类'])
  assert.equal(store.messages.at(-1).status, 'completed')
  mode = 'eof'
  await store.send('恢复我')
  assert.equal(store.messages.at(-1).status, 'interrupted')
  const before = calls
  assert.equal(store.restoreQuestion(store.messages.at(-1).id).query, '恢复我')
  assert.equal(calls, before)
  mode = 'error'
  await store.send('错误')
  assert.equal(store.messages.at(-1).status, 'failed')
  mode = 'wait'
  let task = store.send('停止')
  await new Promise(resolve => setImmediate(resolve))
  store.stop(); release(); await task
  assert.equal(store.messages.at(-1).status, 'stopped')
  task = store.send('旧会话')
  await new Promise(resolve => setImmediate(resolve))
  store.newSession(); release(); await task
  assert.equal(store.messages.length, 0)
  assert.equal(store.streaming, false)
  task = store.send('旧账号')
  await new Promise(resolve => setImmediate(resolve))
  const oldAnswer = store.messages.at(-1)
  token = 'B'; store.reset(); release(); await task
  assert.equal(oldAnswer.content, '')
  assert.equal(store.messages.length, 0)
})
