/**
 * 笔记互链的地址约定。
 *
 * 这条约定同时被三处用到：编辑器插入链接、点击拦截、深链（`?note=`）。
 * 三处口径必须完全一致，所以解析逻辑只留这一份，并在这里把边界钉住——
 * 认错一个 URL 的代价是「点了笔记链接跳到别处」或者「点了没反应」。
 */
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { transformSync } = require('esbuild')

function compile(file) {
  const source = fs.readFileSync(file, 'utf8')
  const code = transformSync(source, { loader: 'ts', target: 'node18', format: 'cjs' }).code
  const module = { exports: {} }
  new Function('module', 'exports', 'require', code)(module, exports, require)
  return module.exports
}

const { noteHref, noteIdFromHref, NOTE_LINK_PATH } = compile(path.join(__dirname, 'noteLink.ts'))

const ID = '2f1c9d3e-4b5a-4c6d-8e7f-90a1b2c3d4e5'

test('生成的 href 能被自己解析回来', () => {
  assert.equal(noteHref(ID), `${NOTE_LINK_PATH}${ID}`)
  assert.equal(noteIdFromHref(noteHref(ID)), ID)
})

test('大小写混写的 uuid 归一成小写', () => {
  assert.equal(noteIdFromHref(noteHref(ID.toUpperCase())), ID)
})

test('带其他查询参数也能取到 note', () => {
  assert.equal(noteIdFromHref(`/notebooks?foo=1&note=${ID}&bar=2`), ID)
})

test('外部链接与非笔记链接返回 null', () => {
  assert.equal(noteIdFromHref('https://example.com/p/1'), null)
  assert.equal(noteIdFromHref('/notebooks'), null)
  assert.equal(noteIdFromHref(''), null)
  assert.equal(noteIdFromHref(null), null)
  assert.equal(noteIdFromHref(undefined), null)
})

test('note 值不是 uuid 时不认（避免把随便一段文字当笔记 id）', () => {
  assert.equal(noteIdFromHref('/notebooks?note=hello'), null)
  assert.equal(noteIdFromHref(`/notebooks?note=${ID}-extra`), null)
})

test('百分号编码的值能解码后识别', () => {
  assert.equal(noteIdFromHref(`/notebooks?note=${encodeURIComponent(ID)}`), ID)
})
