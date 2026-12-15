const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { transformSync } = require('esbuild')

function load() {
  const source = fs.readFileSync(path.join(__dirname, 'noteText.ts'), 'utf8')
  const code = transformSync(source, { loader: 'ts', target: 'node18', format: 'cjs' }).code
  const module = { exports: {} }
  new Function('module', 'exports', 'require', code)(module, module.exports, require)
  return module.exports
}

const { htmlToText, countWords, excerptOf, displayTitle, shortTime } = load()

test('块级标签转换行，行内标签不换行', () => {
  assert.equal(htmlToText('<h1>标题</h1><p>前<strong>中</strong>后</p>'), '标题\n前中后')
  assert.equal(htmlToText('<p>一<br>二</p>'), '一\n二')
  assert.equal(htmlToText('<ul><li>甲</li><li>乙</li></ul>'), '甲\n乙')
})

test('先去标签再反转义：字面 script 不被当成结构', () => {
  assert.equal(htmlToText('<p>示例 &lt;script&gt; 保留</p>'), '示例 <script> 保留')
  assert.equal(htmlToText('<p>a &amp; b</p>'), 'a & b')
})

test('空值与纯空白', () => {
  assert.equal(htmlToText(''), '')
  assert.equal(htmlToText('<p>   </p>'), '')
  assert.equal(countWords(''), 0)
  assert.equal(countWords('<p>&nbsp;</p>'), 0)
})

test('字数按非空白字符统计，与后端同口径', () => {
  assert.equal(countWords('<p>abc 中文</p>'), 5)
  assert.equal(countWords('<p>一</p><p>二</p>'), 2)
})

test('摘要压平换行并截断', () => {
  assert.equal(excerptOf('<p>第一行</p><p>第二行</p>'), '第一行 第二行')
  const long = excerptOf(`<p>${'字'.repeat(100)}</p>`, 20)
  assert.equal(long.length, 21)
  assert.ok(long.endsWith('…'))
})

test('标题缺省文案统一', () => {
  assert.equal(displayTitle(''), '无标题笔记')
  assert.equal(displayTitle('   '), '无标题笔记')
  assert.equal(displayTitle(' 复盘 '), '复盘')
})

test('相对时间：今天给时刻，同年给月日，跨年给年月日', () => {
  // 用本地时间构造再转 ISO，避免测试机时区不同导致断言漂移
  const now = new Date(2026, 11, 8, 15, 0, 0)
  const at = (y, m, d, h, min) => new Date(y, m, d, h, min, 0).toISOString()
  assert.equal(shortTime(at(2026, 11, 8, 9, 5), now), '09:05')
  assert.equal(shortTime(at(2026, 2, 2, 9, 5), now), '3月2日')
  assert.equal(shortTime(at(2025, 2, 2, 9, 5), now), '2025/3/2')
  assert.equal(shortTime('不是时间', now), '')
})
