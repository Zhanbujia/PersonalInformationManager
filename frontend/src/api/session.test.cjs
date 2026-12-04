/**
 * 会话代次测试：退出/换账号后，旧请求必须被判定过期。
 *
 * 只加载 client.ts（真实实现），不渲染页面、不联网。
 */
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

function loadClient() {
  const { buildSync } = require('esbuild')
  const source = fs.readFileSync(path.join(__dirname, 'client.ts'), 'utf8')
    .replace("import { getApiBase, isNativeApp } from './endpoint'",
      "const getApiBase = () => '/api'\nconst isNativeApp = () => false")
  const code = buildSync({
    stdin: { contents: source, loader: 'ts', resolveDir: __dirname },
    bundle: true, platform: 'node', format: 'cjs', write: false,
  }).outputFiles[0].text
  const store = new Map()
  const sandbox = {
    module: { exports: {} },
    exports: {},
    localStorage: {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: (k) => store.delete(k),
    },
    URL,
    fetch: () => { throw new Error('测试不应联网') },
    setTimeout,
    clearTimeout,
  }
  sandbox.exports = sandbox.module.exports
  require('node:vm').runInNewContext(code, sandbox)
  return { client: sandbox.module.exports, store }
}

test('退出后旧代次失效，新代次可用', () => {
  const { client } = loadClient()
  const before = client.captureSession()
  assert.equal(client.isSessionCurrent(before), true)
  client.resetSession()
  assert.equal(client.isSessionCurrent(before), false)
  assert.throws(() => client.assertSession(before), /登录状态已变化/)
  assert.doesNotThrow(() => client.assertSession(client.captureSession()))
})

test('重复退出是安全的，且只有当前代次能通过', () => {
  const { client } = loadClient()
  client.resetSession()
  const current = client.captureSession()
  client.resetSession()
  client.resetSession()
  assert.equal(client.isSessionCurrent(current), false)
  assert.equal(client.isSessionCurrent(client.captureSession()), true)
})

test('会话切换会通知所有已注册的业务清理，单个失败不影响其它', () => {
  const { client } = loadClient()
  const calls = []
  client.onSessionReset(() => calls.push('items'))
  client.onSessionReset(() => { calls.push('broken'); throw new Error('清理失败') })
  client.onSessionReset(() => calls.push('ask'))
  client.resetSession()
  assert.deepEqual(calls, ['items', 'broken', 'ask'])
  assert.equal(client.captureSession(), 1)
})

test('取消注册后不再收到清理通知', () => {
  const { client } = loadClient()
  let count = 0
  const off = client.onSessionReset(() => count++)
  client.resetSession()
  off()
  client.resetSession()
  assert.equal(count, 1)
})
