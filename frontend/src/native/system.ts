/**
 * 状态栏跟随**系统**深浅色，而不是应用内的主题开关。
 *
 * 为什么：Android 15 起强制 edge-to-edge，Capacitor 的 `setBackgroundColor`
 * 和 `setOverlaysWebView` 都变成空操作，状态栏那条横条由系统按系统主题绘制，
 * 应用改不了它的底色。能改的只有图标颜色。
 *
 * 所以图标必须跟「横条是谁画的」对齐——即系统主题：
 * - 系统浅色 → 横条浅色 → 图标要深（Capacitor 里叫 Style.Light）
 * - 系统深色 → 横条深色 → 图标要浅（Style.Dark）
 *
 * 按应用主题去设就会错位：应用切深色但系统是浅色时，浅色图标压在浅色横条上，
 * 时间和电量基本看不见。
 */

import { Capacitor } from '@capacitor/core'
import { StatusBar, Style } from '@capacitor/status-bar'

const DARK_QUERY = '(prefers-color-scheme: dark)'

function systemPrefersDark(): boolean {
  return typeof window !== 'undefined' && !!window.matchMedia?.(DARK_QUERY).matches
}

async function applyIcons(): Promise<void> {
  try {
    await StatusBar.setStyle({ style: systemPrefersDark() ? Style.Dark : Style.Light })
  } catch {
    /* 老设备/无状态栏环境忽略 */
  }
}

let watching = false

/** 应用启动时调用一次；`dark` 参数仅为兼容既有调用点，图标以系统主题为准。 */
export async function syncStatusBar(_dark?: boolean): Promise<void> {
  if (!Capacitor.isNativePlatform()) return
  await applyIcons()
  if (watching || !window.matchMedia) return
  watching = true
  // 系统切换深浅色时，横条底色会变，图标要跟着变
  window.matchMedia(DARK_QUERY).addEventListener('change', () => void applyIcons())
}
