/**
 * 导出格式测试。
 *
 * 这里断言的是「导出的 Markdown 结构」而不是像素：标题必须变成 `#`，
 * 列表必须有前缀，frontmatter 里的引号必须转义——否则导进 Obsidian 会解析失败。
 */
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { transformSync } = require('esbuild')

/**
 * 极简 TS 加载器：esbuild 转成 CJS 后手动喂 require。
 * 同目录的相对导入（'./noteText'）要自己解析成 .ts，node 不认识。
 */
function compile(file) {
  const source = fs.readFileSync(file, 'utf8')
  const code = transformSync(source, { loader: 'ts', target: 'node18', format: 'cjs' }).code
  const module = { exports: {} }
  const dir = path.dirname(file)
  const localRequire = (id) => {
    const scoped = id.startsWith('./') || id.startsWith('../')
    if (!scoped) return require(id)
    let target = path.resolve(dir, id)
    if (!target.endsWith('.ts')) target += '.ts'
    return compile(target)
  }
  new Function('module', 'exports', 'require', code)(module, module.exports, localRequire)
  return module.exports
}

const { htmlToMarkdown, noteToMarkdown, markdownFilename, downloadText } = compile(
  path.join(__dirname, 'noteExport.ts'),
)

test('标题与段落转成 ATX 标题', () => {
  const md = htmlToMarkdown('<h1>第一章</h1><p>正文一段。</p><h2>小节</h2>')
  assert.equal(md, '# 第一章\n\n正文一段。\n\n## 小节')
})

test('有序/无序列表带前缀', () => {
  const md = htmlToMarkdown('<ul><li>甲</li><li>乙</li></ul><ol><li>一</li><li>二</li></ol>')
  // 前缀后的空格数由 turndown 决定（可能是 3 个），只要列表标记正确即可
  assert.match(md, /^-\s+甲$/m)
  assert.match(md, /^-\s+乙$/m)
  assert.match(md, /^1\.\s+一$/m)
  assert.match(md, /^2\.\s+二$/m)
})

test('嵌套列表保持缩进层级', () => {
  const md = htmlToMarkdown('<ul><li>父<ul><li>子</li></ul></li></ul>')
  const lines = md.split('\n')
  const parent = lines.findIndex((l) => /^-\s+父$/.test(l))
  assert.ok(parent >= 0, `父项缺失：${md}`)
  assert.match(lines[parent + 1] ?? '', /^\s+-\s+子$/, `子项应缩进：${md}`)
})

test('行内样式与代码块', () => {
  const md = htmlToMarkdown('<p><strong>粗</strong> <em>斜</em> <s>删</s></p><pre><code>a &lt; b</code></pre>')
  assert.match(md, /\*\*粗\*\*/)
  assert.match(md, /\*斜\*/)
  assert.match(md, /~~删~~/)
  assert.match(md, /```/)
  assert.match(md, /a < b/)
})

test('引用与空段落不产生连续空行', () => {
  const md = htmlToMarkdown('<blockquote><p>引用</p></blockquote><p></p><p></p><p>后文</p>')
  assert.match(md, /^> 引用$/m)
  assert.ok(!/\n{3,}/.test(md), '不应出现 3 个以上连续换行')
})

test('frontmatter 带标题、笔记本、标签与时间', () => {
  const md = noteToMarkdown('<p>正文</p>', {
    title: '读书笔记',
    notebook: '学习',
    tags: ['读书', '方法论'],
    createdAt: '2026-12-01T10:00:00+08:00',
    updatedAt: '2026-12-08T09:00:00+08:00',
  })
  assert.ok(md.startsWith('---\ntitle: "读书笔记"\n'))
  assert.match(md, /notebook: "学习"/)
  assert.match(md, /tags: \["读书", "方法论"\]/)
  assert.match(md, /created: 2026-12-01T10:00:00\+08:00/)
  assert.match(md, /\n---\n\n正文\n$/)
})

test('标题里的引号与反斜杠被转义', () => {
  const md = noteToMarkdown('', { title: '他说"你好"\\再见' })
  assert.match(md, /title: "他说\\"你好\\"\\\\再见"/)
})

test('空标题用「无标题笔记」，文件名去掉非法字符', () => {
  assert.match(noteToMarkdown('', { title: '   ' }), /title: "无标题笔记"/)
  assert.equal(markdownFilename('a/b:c*d?e"f<g>h|i'), 'a b c d e f g h i.md')
  assert.equal(markdownFilename(''), '无标题笔记.md')
})

test('超长标题截断到 80 字以内（含后缀）', () => {
  const name = markdownFilename('长'.repeat(200))
  assert.equal(name.length, 80 + 3)
})

test('没有 DOM 时下载返回 false 而不是抛错', () => {
  // node 环境没有 document，调用方据此走剪贴板兜底
  assert.equal(downloadText('a.md', '# a'), false)
})

test('导出时把正文里的插图补成绝对地址', () => {
  const html = '<p><img src="/notes/images/abc?u=1&k=sig" alt="图"></p>'
  const md = htmlToMarkdown(html, { baseUrl: 'https://host/api' })
  assert.ok(md.includes('![图](https://host/api/notes/images/abc?u=1&k=sig)'), md)
})

test('绝对地址与外链图片不被二次拼接', () => {
  const html =
    '<p><img src="https://cdn.example.com/a.png" alt="外链"></p>' +
    '<p><img src="/notes/images/b" alt="本地"></p>'
  const md = htmlToMarkdown(html, { baseUrl: 'https://host/api/' })
  assert.ok(md.includes('(https://cdn.example.com/a.png)'), md)
  // baseUrl 结尾的斜杠不能变成双斜杠
  assert.ok(md.includes('(https://host/api/notes/images/b)'), md)
})

test('不给 baseUrl 时保持相对路径（同源预览仍可用）', () => {
  const md = htmlToMarkdown('<p><img src="/notes/images/c" alt="图"></p>')
  assert.ok(md.includes('(/notes/images/c)'), md)
})

test('相对基址（Web 版 /api）在浏览器里补成完整地址', () => {
  // node 里没有 location，先造一个：这正是 Web 版的实际形态
  globalThis.location = { origin: 'https://shisui.example' }
  try {
    const md = htmlToMarkdown('<p><img src="/notes/images/d" alt="图"></p>', { baseUrl: '/api' })
    assert.ok(md.includes('(https://shisui.example/api/notes/images/d)'), md)
  } finally {
    delete globalThis.location
  }
})
