/**
 * 软键盘避让。
 *
 * 安卓 WebView 在 `adjustResize` 下会自己缩视口，但有两类情况仍会被键盘盖住：
 * 1) 输入框在页面底部（「问一句」的输入框、待办的新增行），焦点进去后键盘弹出，
 *    输入框停在键盘下面，用户看不到自己打的字；
 * 2) 从页面中部点进一个靠下的输入框，浏览器只把「元素顶部」滚进视口。
 *
 * 这里只做一件事：聚焦后等键盘动画结束，若输入框（连同 44px 余量）不在可视区，
 * 就把它滚到中间。不做全局 resize 监听，避免和编辑器自身的滚动打架。
 */

const KEYBOARD_SETTLE = 320

function visibleBottom(): number {
  const vv = window.visualViewport
  if (!vv) return window.innerHeight
  return vv.offsetTop + vv.height
}

function isEditable(el: Element): el is HTMLElement {
  if (!(el instanceof HTMLElement)) return false
  if (el.isContentEditable) return true
  const tag = el.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT'
}

function reveal(el: HTMLElement): void {
  const rect = el.getBoundingClientRect()
  const bottom = visibleBottom()
  const margin = 56
  const hidden = rect.bottom > bottom - margin || rect.top < 0
  if (!hidden) return
  // block:'center' 让输入框落在键盘上方的中间位置，避免贴边被遮一半。
  el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' })
}

let installed = false

/** 安装一次即可；返回卸载函数。桌面端（无粗指针）不启用。 */
export function installKeyboardReveal(): () => void {
  if (installed) return () => {}
  if (typeof window === 'undefined' || !window.matchMedia?.('(pointer: coarse)').matches) return () => {}
  installed = true

  let timer = 0
  const onFocusIn = (e: FocusEvent) => {
    const target = e.target
    if (!target || !isEditable(target as Element)) return
    const el = target as HTMLElement
    window.clearTimeout(timer)
    timer = window.setTimeout(() => {
      if (document.activeElement === el) reveal(el)
    }, KEYBOARD_SETTLE)
  }

  document.addEventListener('focusin', onFocusIn, true)
  return () => {
    window.clearTimeout(timer)
    document.removeEventListener('focusin', onFocusIn, true)
    installed = false
  }
}
