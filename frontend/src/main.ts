import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import zhCn from 'element-plus/es/locale/lang/zh-cn'

import App from './App.vue'
import router from './router'
import { onSessionReset, setUnauthorizedHandler } from './api/client'
import { useAuthStore } from './stores/auth'
import { useAskStore } from './stores/ask'
import { useItemsStore } from './stores/items'
import { useLibraryStore } from './stores/library'
import { useOverviewStore } from './stores/overview'
import { useTodosStore } from './stores/todos'
import './styles.css'
import './theme/bridge.css'
import { useThemeStore } from './stores/theme'

const app = createApp(App)
const pinia = createPinia()

app.use(pinia)
useThemeStore(pinia).init()
app.use(router)
app.use(ElementPlus, { locale: zhCn })

// 401 统一跳登录：不在每个页面各写一遍
setUnauthorizedHandler(() => {
  const auth = useAuthStore(pinia)
  auth.logout()
  if (router.currentRoute.value.name !== 'login') {
    router.push({ name: 'login', query: { redirect: router.currentRoute.value.fullPath } })
  }
})

/**
 * 会话切换（退出 / 换账号 / 切服务器 / 401）时清空业务状态。
 *
 * 只在页面里判断账号不够：全局单例 store 会带着上一个账号的列表与对话，
 * 旧请求也可能在新账号登录后回写。代次校验负责拦旧响应，这里负责清残留。
 */
onSessionReset(() => {
  useAskStore(pinia).reset()
  useItemsStore(pinia).$reset()
  useLibraryStore(pinia).$reset()
  useTodosStore(pinia).$reset()
  useOverviewStore(pinia).$reset()
})

app.mount('#app')
