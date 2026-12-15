/**
 * 安卓返回键。
 *
 * 默认行为是「按一下直接退出 APP」，在多层页面里体验很差。
 * 正确的层级是：先关掉当前打开的面板/抽屉/预览 → 再回上一页 → 最后退到后台。
 */

import { App } from '@capacitor/app'
import { Capacitor } from '@capacitor/core'

interface BackOptions {
  /**
   * 关掉最上层的浮层；返回 true 表示"这一层已经处理掉了"。
   * 由调用方决定哪些算浮层（抽屉、导入状态面板、文件预览…）。
   */
  closeTopLayer: () => boolean
  /** 还能不能在应用内回退（vue-router 的 history.state.back 有值就说明有上一页） */
  canGoBack: () => boolean
}

/**
 * 页面自己注册的返回层级。
 *
 * 为什么需要：文件详情这类浮层是**组件内部状态**，不是路由，App.vue 看不见它。
 * 结果就是按返回时浮层没关、直接把路由退到上一个标签页，用户会觉得"点了返回却跳走了"。
 * 所以由页面把自己那层注册进来，返回键按后进先出的顺序逐个问。
 */
const layers: Array<() => boolean> = []

/** 注册一层可关闭的浮层，返回注销函数（组件卸载时务必调用）。 */
export function pushBackLayer(close: () => boolean): () => void {
  layers.push(close)
  return () => {
    const i = layers.lastIndexOf(close)
    if (i >= 0) layers.splice(i, 1)
  }
}

/** 依次尝试关闭已注册的浮层，任意一层处理掉就返回 true。 */
export function closeRegisteredLayer(): boolean {
  for (let i = layers.length - 1; i >= 0; i -= 1) {
    if (layers[i]()) return true
  }
  return false
}

/** 注册返回键处理，返回注销函数。Web 版什么都不做。 */
export function installBackHandler(opts: BackOptions): () => void {
  if (!Capacitor.isNativePlatform()) return () => {}

  let remove: (() => void) | undefined
  void App.addListener('backButton', () => {
    if (opts.closeTopLayer()) return
    if (opts.canGoBack()) window.history.back()
    // 根页面直接 exitApp 会让人以为「按错了就被杀掉」，还打断正在写的草稿。
    // 安卓惯例是退到后台，用户从最近任务里真正划掉才结束进程。
    else void App.minimizeApp()
  }).then((handle) => {
    remove = () => void handle.remove()
  })

  return () => remove?.()
}
