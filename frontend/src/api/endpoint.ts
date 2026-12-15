/**
 * API 基址（运行时可配）。
 *
 * 为什么不能只靠构建期变量：Web 版的前端和 API 同域，`/api` 相对路径就够；
 * 但装进安卓壳之后页面来自 `https://localhost`，`/api` 会打到手机本机，必然失败。
 * 所以原生包里基址必须是「用户填的服务器地址」，存在本地、随时可切。
 *
 * 三条规则：
 * 1. Web 版行为不变：没有存过地址时，仍然返回 `VITE_API_BASE` 或 `/api`。
 * 2. 地址只在 localStorage 存一份，避免多处副本不一致。
 * 3. 用户输入的地址要归一化（补协议、补 /api、去尾斜杠），否则拼出来是 `https://hostapi`。
 */

const KEY = 'pim.apiBase'

/**
 * 默认服务器地址：构建时用 VITE_DEFAULT_HOST 注入（如 your-domain.com）。
 *
 * 留空表示不预置任何地址 —— 原生壳首次打开会直接展开输入框，让使用者填自己的服务器。
 * 不要把某个人的生产域名写死进仓库：项目被 fork / 做成模板后，所有构建都会指向那一台机器。
 */
export const DEFAULT_REMOTE_HOST = (import.meta.env.VITE_DEFAULT_HOST ?? '').trim()
const ENV_BASE = (import.meta.env.VITE_API_BASE ?? '/api').replace(/\/$/, '')

/** 当前生效的 API 基址（每次请求都读，切服务器后无需刷新页面） */
export function getApiBase(): string {
  return (localStorage.getItem(KEY) || ENV_BASE).replace(/\/$/, '')
}

export function setApiBase(value: string | null): void {
  if (value) localStorage.setItem(KEY, value.replace(/\/$/, ''))
  else localStorage.removeItem(KEY)
}

/** 有没有被用户显式配置过（登录页据此判断要不要强制先填） */
export function hasCustomApiBase(): boolean {
  return !!localStorage.getItem(KEY)
}

/**
 * 归一化用户输入：
 * - `pim.example.com` → `https://pim.example.com/api`
 * - `http://192.168.1.9:8000` → `http://192.168.1.9:8000/api`
 * - `https://pim.example.com/api/` → 去掉尾斜杠
 */
export function normalizeApiBase(input: string): string {
  let s = input.trim().replace(/\/+$/, '')
  if (!s) return ''
  if (!/^https?:\/\//i.test(s)) {
    // 内网 IP / localhost 用 http，公网域名一律 https
    const isLocal = /^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/i.test(s)
    s = `${isLocal ? 'http' : 'https'}://${s}`
  }
  if (!/\/api$/i.test(s)) s = `${s}/api`
  return s
}

/**
 * 是否跑在 Capacitor 原生壳里。
 * 不直接 import @capacitor/core：Web 版没必要为一个布尔值背上这个依赖，
 * 而且构建时 tree-shaking 也未必能摇掉它。
 */
export function isNativeApp(): boolean {
  const cap = (window as unknown as { Capacitor?: { isNativePlatform?: () => boolean } }).Capacitor
  return !!cap?.isNativePlatform?.()
}

/** 给用户看的短地址（去掉协议和 /api），用于抽屉里显示 */
export function prettyApiBase(): string {
  return getApiBase()
    .replace(/^https?:\/\//i, '')
    .replace(/\/api$/i, '')
}

/**
 * 过渡期默认域名（sslip.io / nip.io）只是把 IP 换个写法，
 * 又长又难认，不适合当产品门面。界面上统一显示「拾穗云端」，
 * 真实地址只放在 title / 详情里，方便排查时看。
 */
export function isManagedHost(): boolean {
  const host = prettyApiBase().split('/')[0].toLowerCase()
  return /(^|\.)sslip\.io$/.test(host) || /(^|\.)nip\.io$/.test(host)
}

/** 界面上展示的服务器名称：托管默认域名给友好名，自建域名原样显示 */
export function serverDisplayName(): string {
  const host = prettyApiBase()
  // 原生壳还没落库默认地址时 getApiBase() 是 /api，别让抽屉里出现空白
  if (!host) return isNativeApp() ? '拾穗云端' : '同源服务'
  return isManagedHost() ? '拾穗云端' : host
}
