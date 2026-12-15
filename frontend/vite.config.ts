import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

/**
 * 开发代理目标默认是本机 uvicorn；`PIM_API_TARGET` 可以指到线上，
 * 方便「不起后端也要在真实数据上量界面」（只在 dev server 生效，不影响构建产物）。
 */
const apiTarget = process.env.PIM_API_TARGET || 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  server: {
    port: 6173,
    proxy: {
      // 开发时把 /api 转到 FastAPI。
      // SSE 的流式响应在这里能正常工作，因为 Vite 不缓冲代理响应。
      // 用 127.0.0.1 而不是 localhost：Windows 上 localhost 可能先解析到 ::1，
      // 而 uvicorn 默认只监听 IPv4 回环，会连不上。
      '/api': {
        target: apiTarget,
        changeOrigin: true,
        secure: false,
      },
    },
  },
})
