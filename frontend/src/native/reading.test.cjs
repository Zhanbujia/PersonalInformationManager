/** 阅读位置持久化：跨关闭/重启续读，按账号隔离，坏数据不炸页面。 */
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

function load() {
  const { buildSync } = require('esbuild')
  const source = fs.readFileSync(path.join(__dirname, 'reading.ts'), 'utf8')
    .replace("import { getApiBase } from '@/api/endpoint'", "const getApiBase = () => 'https://x/api'")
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
    JSON,
    Date,
    Math,
  }
  sandbox.exports = sandbox.module.exports
  vm.runInNewContext(code, sandbox)
  return { reading: sandbox.module.exports, store }
}

test('位置可以保存后读回，且不同账号互不串', () => {
  const { reading } = load()
  reading.saveReading('u1', 'f1', {
    body: { original: 120, parsed: 40 },
    readerBody: { original: 0, parsed: 0 },
    iframe: 10,
    readerIframe: 0,
    pdfPage: 7,
    pdfTop: 320,
    mode: 'parsed',
  })
  const got = reading.loadReading('u1', 'f1')
  assert.equal(got.pdfPage, 7)
  assert.equal(got.pdfTop, 320)
  assert.equal(got.body.original, 120)
  assert.equal(got.mode, 'parsed')
  assert.equal(reading.loadReading('u2', 'f1'), null)
})

test('损坏的记录返回 null，不抛异常', () => {
  const { reading, store } = load()
  reading.saveReading('u1', 'f1', {
    body: { original: 1, parsed: 0 }, readerBody: { original: 0, parsed: 0 },
    iframe: 0, readerIframe: 0, pdfPage: 2, pdfTop: 0,
  })
  const key = [...store.keys()].find((k) => k.startsWith('pim.read:'))
  store.set(key, '{not json')
  assert.equal(reading.loadReading('u1', 'f1'), null)
})

test('只保留最近 200 条，旧条目会被清理', () => {
  const { reading, store } = load()
  for (let i = 0; i < 260; i++) {
    reading.saveReading('u1', `f${i}`, {
      body: { original: i, parsed: 0 }, readerBody: { original: 0, parsed: 0 },
      iframe: 0, readerIframe: 0, pdfPage: 1, pdfTop: 0,
    })
  }
  const entries = [...store.keys()].filter((k) => k.startsWith('pim.read:') && !k.endsWith('index'))
  assert.ok(entries.length <= 200, `实际保留 ${entries.length} 条`)
  assert.equal(reading.loadReading('u1', 'f259')?.pdfPage, 1)
  assert.equal(reading.loadReading('u1', 'f0'), null)
})
