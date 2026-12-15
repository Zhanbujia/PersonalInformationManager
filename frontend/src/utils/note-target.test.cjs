const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { transformSync } = require('esbuild')

/** 把 TS 源文件即时编译成 CJS，和 note-text / note-export 的测试用同一套办法 */
function compile(file) {
  const source = fs.readFileSync(file, 'utf8')
  const code = transformSync(source, { loader: 'ts', target: 'node18', format: 'cjs' }).code
  const module = { exports: {} }
  new Function('module', 'exports', 'require', code)(module, exports, require)
  return module.exports
}

const { pickNotebookForNewNote } = compile(path.resolve(__dirname, 'noteTarget.ts'))

const A = { id: 'a' }
const B = { id: 'b' }

test('显式指定优先（行上的 ＋ 永远建到那一本）', () => {
  assert.equal(
    pickNotebookForNewNote({ explicit: 'b', activeId: 'a', notebooks: [A, B] }),
    'b',
  )
})

test('没指定时落到当前选中的笔记本', () => {
  assert.equal(pickNotebookForNewNote({ activeId: 'b', notebooks: [A, B] }), 'b')
})

test('没选中时落到当前打开笔记所在的笔记本', () => {
  assert.equal(pickNotebookForNewNote({ openNoteNotebookId: 'b', notebooks: [A, B] }), 'b')
})

test('都没有时落到树里第一本', () => {
  assert.equal(pickNotebookForNewNote({ notebooks: [A, B] }), 'a')
})

test('一本都没有时返回 null，由界面引导先建笔记本', () => {
  assert.equal(pickNotebookForNewNote({ notebooks: [] }), null)
})

test('不把空串当成合法 id（表单清空后不能建出无归属笔记）', () => {
  assert.equal(pickNotebookForNewNote({ explicit: '', activeId: '', notebooks: [A] }), 'a')
})
