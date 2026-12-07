/** PDF 字节缓存：重复打开不再重复下载，会话切换后失效。 */
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

function load() {
  const { buildSync } = require('esbuild')
  const source = fs.readFileSync(path.join(__dirname, 'client.ts'), 'utf8')
    .replace("import { getApiBase, isNativeApp } from './endpoint'",
      "const getApiBase = () => '/api'\nconst isNativeApp = () => false")
  const code = buildSync({
    stdin: { contents: source, loader: 'ts', resolveDir: __dirname },
    bundle: true, platform: 'node', format: 'cjs', write: false,
  }).outputFiles[0].text
  const store = new Map()
  let calls = 0
  let payload = new Uint8Array([1, 2, 3])
  const sandbox = {
    module: { exports: {} },
    exports: {},
    localStorage: {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: (k) => store.delete(k),
    },
    fetch: async () => {
      calls++
      await new Promise((r) => setTimeout(r, 5))
      return {
        ok: true, status: 200,
        arrayBuffer: async () => payload.buffer.slice(0),
      }
    },
    URL, FormData, AbortController, setTimeout, clearTimeout, console,
  }
  sandbox.exports = sandbox.module.exports
  vm.runInNewContext(code, sandbox)
  return {
    client: sandbox.module.exports,
    calls: () => calls,
    setPayload: (arr) => { payload = arr },
  }
}

test('同一路径重复取字节只下载一次', async () => {
  const { client, calls } = load()
  await client.fetchBytesCached('/items/a/file')
  await client.fetchBytesCached('/items/a/file')
  assert.equal(calls(), 1)
  // 不同路径仍各取一次
  await client.fetchBytesCached('/items/b/file')
  assert.equal(calls(), 2)
})

test('并发请求合并成一次下载', async () => {
  const { client, calls } = load()
  const [a, b] = await Promise.all([
    client.fetchBytesCached('/items/a/file'),
    client.fetchBytesCached('/items/a/file'),
  ])
  assert.equal(calls(), 1)
  assert.deepEqual([...a], [...b])
})

test('会话切换后缓存失效，重新下载', async () => {
  const { client, calls } = load()
  await client.fetchBytesCached('/items/a/file')
  client.resetSession()
  await client.fetchBytesCached('/items/a/file')
  assert.equal(calls(), 2)
})
