/**
 * 全屏状态（各查看器共用）。
 *
 * 为什么不用 Library 里那个通用阅读遮罩：遮罩会把内容再渲染一份，
 * docx/xlsx 这类需要解析的组件渲染两遍既慢又费内存。这里只切样式，
 * 组件实例始终是同一个，尺寸变化后各自重排即可。
 */
import { onUnmounted, ref, watch } from 'vue'
import { pushBackLayer } from '@/native/back'

export function useFullscreen() {
  const fs = ref(false)

  function setFs(v: boolean): void {
    fs.value = v
  }

  function toggle(): void {
    fs.value = !fs.value
  }

  function onKey(e: KeyboardEvent): void {
    if (e.key !== 'Escape' || !fs.value) return
    e.preventDefault()
    e.stopImmediatePropagation()
    fs.value = false
  }

  // 打开全屏时再入栈，确保返回键先退出全屏，再关闭文件详情。
  const stopBackLayer = watch(fs, (active, _, onCleanup) => {
    if (!active) return
    const dispose = pushBackLayer(() => {
      if (!fs.value) return false
      setFs(false)
      return true
    })
    onCleanup(dispose)
  }, { flush: 'sync' })

  // 全屏时锁住底页滚动，避免滚轮/触摸把资料库一起带着走
  watch(fs, (active) => {
    document.body.style.overflow = active ? 'hidden' : ''
  })

  window.addEventListener('keydown', onKey, true)
  onUnmounted(() => {
    stopBackLayer()
    if (fs.value) document.body.style.overflow = ''
    window.removeEventListener('keydown', onKey, true)
  })

  return { fs, setFs, toggle }
}
