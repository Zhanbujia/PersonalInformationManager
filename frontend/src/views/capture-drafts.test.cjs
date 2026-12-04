const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const { transformSync } = require('esbuild')
function setup(storage = {}) {
  const data = new Map(Object.entries(storage))
  const localStorage = { getItem: k => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), removeItem: k => data.delete(k) }
  const ref = value => ({ value })
  const computed = fn => ({ get value() { return fn() } })
  const source = fs.readFileSync(path.join(__dirname, 'Capture.vue'), 'utf8').split('<script setup lang="ts">')[1].split('</script>')[0].replace(/^import .*$/gm, '')
  const code = transformSync(source + '\nglobalThis.draftTest = { title, text, kind, ownerId, ownerServer, draftKey, saveDraft, restoreDraft, conflictDraft, resolveDraftConflict, clearDraft };', { loader: 'ts', target: 'es2022' }).code
  const noop = () => {}
  const context = { ref, computed, watch: noop, onMounted: noop, onBeforeUnmount: noop, onBeforeRouteLeave: noop, nextTick: async () => {}, useRouter: () => ({}), useAuthStore: () => ({}), useItemsStore: () => ({ list: [] }), getApiBase: () => '/api', crypto: require('node:crypto').webcrypto, localStorage, ElMessage: { error: noop, success: noop }, window: {}, Date, Map, console }
  vm.runInNewContext(code, context)
  const draft = context.draftTest
  draft.ownerId.value = 'account'; draft.ownerServer.value = '/api'; draft.restoreDraft()
  return { draft, data, localStorage }
}
test('服务器与账号均进入草稿key，旧key不会自动套用', () => {
  const { draft } = setup({ 'pim.capture.draft:account': JSON.stringify({ title: '旧', text: '旧稿', kind: 'note', savedAt: 1 }) })
  const first = draft.draftKey()
  assert.equal(draft.text.value, '')
  draft.ownerServer.value = 'other'
  assert.notEqual(draft.draftKey(), first)
  draft.ownerId.value = 'other-account'
  assert.notEqual(draft.draftKey(), first)
})
test('跨tab更新不覆盖任一份，明确选择另一版本仍留本地副本', () => {
  const { draft, data, localStorage } = setup()
  draft.text.value = '本页稿'; assert.equal(draft.saveDraft(), true)
  const key = draft.draftKey()
  const other = JSON.stringify({ title: '', text: '另一页稿', kind: 'note', savedAt: 2, revision: 'other:1' })
  localStorage.setItem(key, other)
  assert.equal(draft.saveDraft(), false)
  assert.equal(localStorage.getItem(key), other)
  assert.equal(draft.text.value, '本页稿')
  assert.equal(draft.clearDraft(false), false)
  draft.resolveDraftConflict(false)
  assert.equal(draft.text.value, '另一页稿')
  assert.ok([...data.entries()].some(([k, v]) => k.includes(':conflict:') && JSON.parse(v).text === '本页稿'))
})
