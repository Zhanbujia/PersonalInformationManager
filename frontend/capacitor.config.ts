import type { CapacitorConfig } from '@capacitor/cli'

/**
 * 安卓壳配置。
 *
 * 关键取舍：
 * - **不写 server 段**：Capacitor 8 默认 `androidScheme` 就是 `https`，
 *   APP 内部 origin 是 `https://localhost`（属安全上下文，剪贴板/加密 API 可用）。
 *   后端也走 Cloudflare Tunnel 的 HTTPS 域名，因此没有混合内容问题，release 包不需要明文放行。
 * - **不要开 CapacitorHttp**：它会把 fetch 劫持成原生请求，SSE 拿不到增量，
 *   「问一句」会变成「卡住然后一次性蹦出答案」。
 * - webDir 指向 vite 默认产物目录，`npm run build` 之后 `cap sync` 会把 dist 拷进壳。
 */
const config: CapacitorConfig = {
  appId: 'com.shisui.app',
  appName: '拾穗',
  webDir: 'dist',
  android: {
    backgroundColor: '#f5f2ea',
  },
  plugins: {
    StatusBar: {
      style: 'DARK',
      backgroundColor: '#f5f2ea',
    },
  },
}

export default config
