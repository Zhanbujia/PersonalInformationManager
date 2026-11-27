# 前端技术文档

> 项目：拾穗 · 个人信息管家（Web 端）
> 技术栈：Vue 3 + TypeScript + Vite + Pinia + Element Plus
> 这一篇覆盖前端全部内容：工程配置、路由布局、API 层、状态管理、页面组件、样式主题、常见改动。
>
> 配套文档：[本地启动指南](./guides/01-本地启动指南.md) · [后端技术文档](./backend/README.md)

---

## 一、定位与技术选型

前端是一个**单页应用（SPA）**，职责很清晰：把后端的四个能力（记录、资料库、问答、总结）变成一个能顺手用的界面。

它**不做**这些事：不做数据加工、不算统计、不做检索——全部由后端完成。前端只负责"呈现 + 交互 + 少量本地状态"。

| 选型 | 版本 | 为什么 |
|---|---|---|
| Vue 3 | 3.5 | Composition API + `<script setup>`，模板和逻辑在一个文件里，改一个页面不用跳三处 |
| TypeScript | 5.6 | 后端返回的字段很多（Item 有 20 多个），没有类型提示很容易拼错 |
| Vite | 5.4 | 冷启动 300ms，HMR 毫秒级；配置简单（一个 `vite.config.ts` 20 行） |
| Pinia | 2.2 | 比 Vuex 简洁；`setup store` 和 `option store` 都支持（本项目用 option 风格） |
| Element Plus | 2.8 | 弹窗、消息、抽屉、日期选择这些"轮子"直接用；自带暗色主题 |
| markdown-it | 14 | 渲染摘要和总结正文；`html: false` 天然防 XSS |
| 原生 fetch | —— | **不引入 axios**：SSE 需要 `ReadableStream`，axios 对流式支持要绕一圈 |

**唯一的"重依赖"是 Element Plus**（全量引入约 1 MB）。这是"开发速度优先"的取舍，代价见第十一节。

---

## 二、目录结构

```
frontend/
├── index.html                    # 唯一的 HTML 入口（<div id="app">）
├── vite.config.ts                # 端口 6173 + /api 代理
├── tsconfig.json                 # TS 配置 + @ 别名
├── package.json                  # 脚本：dev / build / typecheck
├── nginx.conf                    # 生产容器用的 nginx 配置
├── dist/                         # 构建产物（git 忽略）
└── src/
    ├── main.ts                   # 应用装配：Pinia、Router、Element Plus、401 处理
    ├── App.vue                   # 全局布局：侧栏 + 顶栏 + 命令面板 + 主题
    ├── styles.css                # 全局样式与 CSS 变量（明暗两套）
    ├── env.d.ts                  # .vue 类型声明 + ImportMetaEnv
    ├── types.ts                  # 全部业务类型（Item / Collection / ChatMessage / Digest…）
    │
    ├── router/index.ts           # 8 个路由 + 登录守卫
    ├── api/
    │   ├── client.ts             # fetch 封装：token、401、错误、上传、下载、blob
    │   └── sse.ts                # SSE 流式读取（fetch + ReadableStream）
    ├── stores/                   # 7 个 Pinia store
    │   ├── auth.ts               #   登录态、token、用户信息
    │   ├── items.ts              #   记录列表、新建、上传、修改、轮询
    │   ├── library.ts            #   分类树、文件列表、整合综述
    │   ├── ask.ts                #   会话、消息、流式回答、附件
    │   ├── todos.ts              #   待办列表与分组
    │   ├── overview.ts           #   首页聚合 + 侧栏徽记
    │   └── theme.ts              #   明暗主题
    ├── views/                    # 8 个页面
    │   ├── Login.vue             #   登录 / 注册
    │   ├── Today.vue             #   今日（概览 + 快捷记录 + 待办）
    │   ├── Capture.vue           #   记一笔（文本 / 文件）
    │   ├── Inbox.vue             #   笔记（便签 / 列表 + 搜索 + 筛选，只显示文字记录）
    │   ├── Library.vue           #   资料库（分类树 + 预览 + 整合）
    │   ├── Ask.vue               #   问一句（流式对话 + 附件 + 知识范围）
    │   ├── Todos.vue             #   待办
    │   └── Digest.vue            #   回顾（阶段总结）
    └── components/               # 5 个复用组件
        ├── AppIcon.vue           #   内联 SVG 图标集
        ├── CitationBadge.vue     #   引用角标
        ├── CommandPalette.vue    #   Ctrl+K 命令面板
        ├── ItemCard.vue          #   记录卡片
        └── MarkdownText.vue      #   Markdown 渲染
```

**分层纪律**：

| 层 | 可以做 | 不要做 |
|---|---|---|
| `views/` | 布局、交互、调用 store | 直接 `fetch`（要走 `api/`）、写复杂业务计算 |
| `stores/` | 一份数据的单一来源、调 API、缓存 | 操作 DOM、跳路由（让 view 做） |
| `api/` | HTTP 细节、错误标准化 | 业务语义（比如"重复了就提示"） |
| `components/` | 纯展示 + 事件抛出 | 直接调 API（除了 `CommandPalette` 只跳路由） |

---

## 三、工程配置

### 3.1 `vite.config.ts`

```ts
export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  server: {
    port: 6173,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
})
```

三个点：

**① 端口 6173**：默认 `5173` 被别的项目占用，所以固定 6173。后端 CORS 同时放行了这两个。

**② `@` 别名**：`import { http } from '@/api/client'`，不用写 `../../`。

**③ 代理目标是 `127.0.0.1` 而不是 `localhost`**：

> Windows 上 `localhost` 可能先解析到 `::1`，而 uvicorn 默认只监听 IPv4 回环，会连不上。

这个细节在文档里出现了三次（后端 CORS、Vite 代理、健康检查），因为它是 Windows 上最常见的"莫名其妙连不上"。

**为什么代理能让 SSE 工作**：Vite 的代理不做响应缓冲，`text/event-stream` 会逐块转发。生产环境的 nginx 需要显式 `proxy_buffering off`（见 `nginx.conf`）。

### 3.2 `package.json` 的三个脚本

```json
{
  "scripts": {
    "dev": "vite",
    "build": "vite build",
    "typecheck": "vue-tsc --noEmit"
  }
}
```

| 命令 | 作用 | 何时用 |
|---|---|---|
| `npm run dev` | 开发服务器（HMR） | 日常开发 |
| `npm run build` | 生产构建到 `dist/` | 部署前 |
| `npm run typecheck` | 类型检查（不产出文件） | 提交前 |

⚠️ `typecheck` 用的是 `vue-tsc` 而不是 `tsc`：**只有它认识 `.vue` 文件里的模板类型**。`tsc` 会把 `.vue` 当未知模块直接跳过（等于没检查）。

### 3.3 环境变量

```ts
const BASE = import.meta.env.VITE_API_BASE ?? '/api'
```

只有这一个前端环境变量：

| 值 | 场景 |
|---|---|
| 不设（默认 `/api`） | 开发（走 Vite 代理）、生产（走 nginx 反代） |
| `http://api.example.com/api` | 前后端不同域（这时后端必须配 CORS） |

⚠️ Vite 只把 `VITE_` 开头的变量注入客户端。所以 `.env` 里可以同时放 `DATABASE_URL`（后端用）和 `VITE_API_BASE`（前端用），互不干扰。

### 3.4 `index.html`

```html
<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>拾穗 · 个人信息管家</title>
  </head>
  <body>
    <div id="app"></div>
    <script type="module" src="/src/main.ts"></script>
  </body>
</html>
```

只有 12 行。**没有引入任何 CDN、字体、统计脚本**——所有资源都打包进 `dist/`，离线也能用。

---

## 四、入口与全局布局

### 4.1 `main.ts`（30 行）

```ts
const app = createApp(App)
const pinia = createPinia()

app.use(pinia)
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

app.mount('#app')
```

`setUnauthorizedHandler` 是关键：`api/client.ts` 在收到 401 时调它，于是**任何接口返回 401 都会自动清 token 并跳登录**，不需要每个页面写一遍。

注意 `useAuthStore(pinia)` 传了 pinia 实例——因为这里在组件外调用 store，不传会报"no active Pinia"。

### 4.2 `App.vue`：全局布局（859 行，一半是样式）

结构：

```
<div class="shell">
  <aside class="sidebar">          ← 左侧导航
    logo
    navGroups（4 组 8 项）
    user footer（头像 + 主题切换 + 退出）
  </aside>
  <main>
    <header class="topbar">        ← 顶栏：标题 + 副标题 + 搜索/命令入口
    <router-view />                ← 页面内容
  </main>
  <CommandPalette v-model="paletteOpen" />
</div>
```

**导航分四组**（这是信息架构的核心）：

```ts
const navGroups = [
  { title: '概览', items: [{ name: 'today', label: '今日', icon: 'home' }] },
  { title: '收集', items: [
      { name: 'capture', label: '记一笔', icon: 'pen' },
      { name: 'inbox', label: '笔记', icon: 'inbox', badge: 'records' } ] },
  { title: '知识', items: [
      { name: 'library', label: '资料库', icon: 'folder' },
      { name: 'ask', label: '问一句', icon: 'chat' } ] },
  { title: '行动', items: [
      { name: 'todos', label: '待办', icon: 'todo', badge: 'todos' },
      { name: 'digest', label: '回顾', icon: 'chart' } ] },
]
```

四组对应"四个使用场景"：

| 组 | 场景 | 心理模型 |
|---|---|---|
| 概览 | 打开先看今天 | "我现在该关注什么" |
| 收集 | 快速记东西 | "想到什么先丢进来" |
| 知识 | 找东西、问问题 | "我之前记的在哪" |
| 行动 | 待办、回顾 | "接下来做什么" |

**徽记（badge）** 来自 `overviewStore`：

```ts
function badgeCount(kind?: string): number {
  if (!overview.data) return 0
  if (kind === 'todos') return overview.data.todosOpen
  if (kind === 'records') return overview.data.recordsTotal
  return 0
}
```

**`Ctrl/Cmd + K`** 打开命令面板：

```ts
function onKeydown(e: KeyboardEvent) {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    paletteOpen.value = !paletteOpen.value
  }
}
```

**启动时的"骨架"避免闪烁**：

```ts
const booting = computed(() => !auth.ready && !!getToken())
const showShell = computed(() => !route.meta.public && (auth.isLoggedIn || booting.value))
```

刷新页面时：token 在 `localStorage` 里，但 `auth.user` 还没请求回来。如果不处理，会闪一下登录页再跳回来。用 `booting` 让它在"正在恢复"时渲染骨架。

`!route.meta.public` 这一项不能省。外壳（侧栏 + 顶栏）只属于受登录保护的页面：`booting` 是"有 token、但用户信息还没验完"的中间态，浏览器里留着一个**过期 token** 时它同样为真，只看登录态就会把登录页套进侧栏里；后端连不上时这个中间态还会一直挂着，表现为"没登录却看见侧边菜单"。加上公开页判断后，`/login` 永远独占整屏（`Login.vue` 自身是 `min-height: 100vh` 的两栏网格）。

配套还有两条兜底，都在 `App.vue` 与 `Login.vue` 里：

| 场景 | 处理 |
|---|---|
| 会话恢复失败（token 过期或后端不可用）但已经停在 `/today` | `App.vue` 监听 `auth.ready`，未登录且非公开页就 `replace` 到登录页，避免渲染出没有导航也没有登录入口的裸页面 |
| 已登录的人再访问 `/login`（手输地址、旧书签、返回键） | `Login.vue` 监听 `isLoggedIn`，直接送回 `redirect` 或 `/today`；提交中用 `submitting` 标记跳过，避免和 `submit()` 抢跳转 |


### 4.3 标题与副标题来自路由 meta

```ts
const title = computed(() => (route.meta.title as string) || '拾穗')
const subtitle = computed(() => (route.meta.sub as string) || '')
```

所以每个页面的标题在 `router/index.ts` 里定义一次，`App.vue` 统一渲染——不用每个页面自己写 `<h1>`。

### 4.4 移动端布局（≤860px）

桌面是「左侧栏 + 顶栏」，手机上侧栏会被挤成一条横向滚动条（图标一半露在屏幕外），所以窄屏**整块换掉导航形态**，而不是压缩侧栏：

| 区域 | 桌面 | 手机（≤860px） |
|---|---|---|
| 导航 | 左侧 236px 固定侧栏 | 底部 5 项标签栏（今日 / 记一笔 / 资料库 / 问一句 / 待办）+ 顶栏左上角菜单按钮打开抽屉 |
| 完整导航 | 侧栏即完整 | 抽屉里有全部 7 项（含笔记、回顾）+ 深浅色切换 + 退出登录 |
| 顶栏 | 标题 + 副标题 + 搜索框（带文字） | 菜单按钮 + 标题（单行省略）+ 搜索/主题图标；副标题和头像隐藏 |
| 高度 | `height: 100vh` | `height: 100dvh`（跟随地址栏收放），底部标签栏吃 `env(safe-area-inset-bottom)` |

几个关键取舍：

- **底部标签栏只放 5 项**：手机上一行最多这么宽。笔记、回顾属于低频入口，收进抽屉；抽屉是完整导航，功能没有丢，`笔记` 的角标也照常显示。
- **标签栏用 flex 子项而不是 `position: fixed`**：`.app` 是 `100dvh` 的纵向 flex，`viewport` 自己滚动，标签栏固定在底部的同时不会被软键盘顶飞，也不会盖住内容（不需要给页面加额外 padding）。
- **`100dvh` 而不是 `100vh`**：iOS Safari 的 `100vh` 包含被地址栏遮住的那一段，用 vh 会让底栏落在屏幕外。
- **输入框统一 16px**（`styles.css` 的 ≤720px 段）：iOS 上小于 16px 的输入框聚焦会自动放大页面且不缩回。

页面级的手机改造：

| 页面 | 手机上怎么变 |
|---|---|
| `Library.vue` | 分类树收进底部弹出层（`分类` 按钮显示“父 / 子”面包屑，选中即收起）；文件网格 2 列；预览改成整屏浮层；拖拽上传提示隐藏（触屏没有拖拽） |
| `Ask.vue` | 会话列表压成一行横向标签（当前会话才显示改名/删除）；高度按 `100dvh - 顶栏 - 留白 - 底栏` 算，输入区常驻底部 |
| `Today.vue` | 三个统计卡从竖排改成一行三格，首屏能看到更多内容 |
| 其他页面 | 只做密度与触控尺寸收敛，不改结构 |

触屏没有 hover，两处依赖悬停出现的操作都改成常显：`Library` 分类行的「⋯」、`Ask` 会话的改名/删除。

`index.html` 的 viewport 带 `viewport-fit=cover`，否则 `env(safe-area-inset-*)` 取到的是 0。

---

## 五、路由

```ts
const routes = [
  { path: '/', redirect: '/today' },
  { path: '/login',   name: 'login',   component: () => import('@/views/Login.vue'),
    meta: { public: true, title: '登录' } },
  { path: '/today',   name: 'today',   component: () => import('@/views/Today.vue'),
    meta: { title: '今日', sub: '今天要推进的事，一眼看清' } },
  { path: '/capture', name: 'capture', component: () => import('@/views/Capture.vue'),
    meta: { title: '记一笔', sub: '想到什么先丢进来，整理是后台的事' } },
  { path: '/inbox',   name: 'inbox',   component: () => import('@/views/Inbox.vue'),
    meta: { title: '笔记', sub: '记下的想法、片段与待办 · 文件在资料库' } },
  { path: '/library', name: 'library', component: () => import('@/views/Library.vue'),
    meta: { title: '资料库', sub: '文件归档、预览与检索' } },
  { path: '/ask',     name: 'ask',     component: () => import('@/views/Ask.vue'),
    meta: { title: '问一句', sub: '基于你自己的记录回答，支持文档与图片' } },
  { path: '/todos',   name: 'todos',   component: () => import('@/views/Todos.vue'),
    meta: { title: '待办', sub: '整理出来要做的事' } },
  { path: '/digest',  name: 'digest',  component: () => import('@/views/Digest.vue'),
    meta: { title: '回顾', sub: '阶段总结与可核对的行动建议' } },
]
```

### 5.1 三个设计点

**① 全部懒加载**（`() => import(...)`）：首屏只加载 Today 页，其他页面用到才下载。

**② `meta.title` / `meta.sub`**：给 `App.vue` 的顶栏用。

**③ `meta.public`**：只有登录页是公开的。

### 5.2 登录守卫

```ts
router.beforeEach((to) => {
  if (to.meta.public) return true
  if (!getToken()) return { name: 'login', query: { redirect: to.fullPath } }
  return true
})
```

**只判断"有没有 token"，不判断"token 是否有效"**。为什么：

- 判断有效性要发请求（`/auth/me`），每个路由跳转都发一次太浪费；
- token 无效时接口会返回 401，`setUnauthorizedHandler` 会统一处理。

`redirect` 参数让用户登录后回到原来的页面：

```ts
// Login.vue 登录成功后
const redirect = (route.query.redirect as string) || '/today'
router.push(redirect)
```

### 5.3 滚动行为

```ts
scrollBehavior: () => ({ top: 0 })
```

每次切页面滚到顶部。如果没有它，从长列表底部切到别的页面，会停在中间位置。

---

## 六、API 层

### 6.1 `api/client.ts`（136 行）

三条规则（文件头注释）：

> 1. 只用原生 fetch。axios 对流式响应的支持要绕一圈，这个项目有 SSE，不引入它。
> 2. token 只从 localStorage 读一处，避免多个地方各存一份导致不一致。
> 3. 401 统一处理：清 token 并跳登录，不让每个页面各写一遍。

#### token 管理

```ts
const TOKEN_KEY = 'pim.token'

export function getToken(): string | null { return localStorage.getItem(TOKEN_KEY) }
export function setToken(token: string | null): void {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}
export function authHeaders(): Record<string, string> {
  const t = getToken()
  return t ? { Authorization: `Bearer ${t}` } : {}
}
```

**key 叫 `pim.token`**（带前缀）：同一个域名下可能有别的项目也存 `token`，加前缀避免冲突。

#### 统一请求

```ts
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      ...(init.body ? { 'Content-Type': 'application/json' } : {}),
      ...authHeaders(),
      ...(init.headers ?? {}),
    },
  })
  return handleResponse<T>(res)
}
```

`init.body` 存在时才加 `Content-Type: application/json`——因为**上传用的是 FormData，不能手设 Content-Type**（浏览器要自己带 `boundary`，手设会导致后端解析失败）。

#### 错误标准化

```ts
export class ApiError extends Error {
  status: number
  code: string
  detail?: unknown
}

async function handleResponse<T>(res: Response): Promise<T> {
  if (res.status === 401) {
    setToken(null)
    onUnauthorized?.()
    throw new ApiError(401, 'unauthenticated', '登录已过期，请重新登录')
  }
  if (res.status === 204) return undefined as T

  const text = await res.text()
  const body = text ? safeJson(text) : null

  if (!res.ok) {
    const code = body?.code ?? body?.detail?.code ?? 'request_failed'
    const message = body?.message ?? body?.detail?.message ?? `请求失败（${res.status}）`
    throw new ApiError(res.status, code, message, body?.detail ?? body)
  }
  return body as T
}
```

三个细节：

| 细节 | 为什么 |
|---|---|
| 先读 `res.text()` 再 parse | `res.json()` 遇到空 body 会抛异常，`text()` 不会 |
| `204` 直接返回 `undefined` | DELETE 接口没有 body |
| `code` 有两套兜底 | 后端的 `AppError` 是 `{code, message}`，FastAPI 校验错误是 `{detail: {...}}` |

业务代码里靠 `code` 判断，不靠 message：

```ts
// stores/items.ts
try {
  const created = await http.post<{ id: string }>('/items', { rawInput, kind, sourceChannel: 'web' })
  await this.fetch(true)
  return created
} catch (err) {
  if (err instanceof ApiError && err.code === 'duplicate_content') {
    const detail = err.detail as { duplicateOf?: string } | undefined
    this.lastDuplicate = detail?.duplicateOf ?? null
    return null        // ← 重复不是"错误"，是"已存在"，返回 null 让页面处理
  }
  throw err
}
```

#### 上传

```ts
export async function apiUpload<T>(path: string, form: FormData): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: 'POST',
    body: form,
    headers: { ...authHeaders() },      // ← 不设 Content-Type
  })
  return handleResponse<T>(res)
}
```

#### 带鉴权的二进制

```ts
export async function fetchBlobUrl(path: string): Promise<string> {
  const res = await fetch(`${BASE}${path}`, { headers: { ...authHeaders() } })
  ...
  return URL.createObjectURL(await res.blob())
}

export async function downloadFile(path: string, filename: string): Promise<void> {
  const res = await fetch(`${BASE}${path}`, { headers: { ...authHeaders() } })
  ...
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename || 'download'
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}
```

**为什么不能直接 `window.open('/api/items/xxx/file')`**：`window.open` 带不上 `Authorization` 头，会返回 401。所以必须 fetch 成 blob 再触发下载。

**`URL.revokeObjectURL` 必须调**：否则 blob 会一直占内存，反复预览大文件会导致页面越来越卡。

#### 快捷方法

```ts
export const http = {
  get:   <T>(path: string) => api<T>(path),
  post:  <T>(path: string, body?: unknown) => api<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) }),
  patch: <T>(path: string, body?: unknown) => api<T>(path, { method: 'PATCH', body: JSON.stringify(body) }),
  del:   <T>(path: string) => api<T>(path, { method: 'DELETE' }),
  upload: <T>(path: string, form: FormData) => apiUpload<T>(path, form),
}
```

### 6.2 `api/sse.ts`（89 行）

这是前端技术含量最高的一段。

#### 为什么不能用 EventSource

文件头注释：

> ⚠️ 这里最容易踩的坑：**不能用 EventSource**。
> EventSource 有三个硬限制：只能 GET、不能带自定义 header、不能带请求体。
> 而问答接口需要 POST（带 query）+ Authorization（带 JWT），三条全中。
>
> 所有"用 EventSource 做 AI 流式输出"的教程在这个场景都会失败，
> 而且失败方式很迷惑：要么 405，要么一直 pending。

#### 正确做法

```ts
export async function* streamAsk(payload: AskPayload, signal: AbortSignal): AsyncGenerator<SseEvent> {
  const res = await fetch(`${BASE}/ask`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(payload),
    signal,
  })

  if (!res.ok || !res.body) {
    const text = await res.text().catch(() => '')
    throw new Error(`问答请求失败：${res.status} ${text.slice(0, 200)}`)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })

      // SSE 用空行分隔事件；一次 read 可能拿到半个事件，所以要留残余
      let idx: number
      while ((idx = buffer.indexOf('\n\n')) >= 0) {
        const raw = buffer.slice(0, idx)
        buffer = buffer.slice(idx + 2)
        const parsed = parseFrame(raw)
        if (parsed) yield parsed
      }
    }
  } finally {
    reader.releaseLock()
  }
}
```

四个关键点：

| 点 | 说明 |
|---|---|
| `decoder.decode(value, { stream: true })` | 多字节字符（中文）可能被切成两半，`stream: true` 让它保留未完成的部分 |
| `buffer` 累积 + 按 `\n\n` 切 | 一次 `read()` 可能拿到半个事件，也可能拿到三个半事件 |
| `buffer.slice(idx + 2)` | 保留残余，等下次 read 拼上 |
| `finally { reader.releaseLock() }` | 中断（abort）时也要释放锁，否则流会泄漏 |

#### 帧解析

```ts
function parseFrame(raw: string): SseEvent | null {
  let event = 'message'
  const dataLines: string[] = []

  for (const line of raw.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
    // 忽略注释行（以 : 开头）和 id/retry
  }
  if (dataLines.length === 0) return null

  const data = dataLines.join('\n')
  try {
    return { event, data: JSON.parse(data) }
  } catch {
    return { event, data }        // 不是 JSON 就原样返回
  }
}
```

按 SSE 规范：`data:` 可以出现多次，要拼起来（用 `\n`）。服务端现在每帧只发一行 data，但按规范实现更稳。

#### 类型

```ts
export interface AskPayload {
  query: string
  sessionId?: string | null
  clientTurnId: string
  attachmentIds?: string[]
  /** 限定检索的知识分类 id（含子孙，由后端展开）；不传为全库检索 */
  collectionIds?: string[]
}
```

---

## 七、状态管理（7 个 store）

全部用 Pinia 的 **option 风格**（`state` / `getters` / `actions`），好处是结构统一、好找。

### 7.1 `auth`：登录态

```ts
state: () => ({ user: null, loading: false, ready: false })

actions: {
  async login(email, password)           // POST /auth/login → setToken + 存 user
  async register(email, password, name)  // POST /auth/register
  async bootstrap()                      // 有 token 就用 /auth/me 换回 user
  logout()                               // 清 token + user
}
```

`bootstrap()` 是"刷新页面不丢登录态"的关键：

```ts
async bootstrap() {
  if (this.ready) return
  if (!getToken()) { this.ready = true; return }
  try {
    this.user = await http.get<User>('/auth/me')
  } catch {
    setToken(null)
    this.user = null
  } finally {
    this.ready = true
  }
}
```

`ready` 标记防止重复请求（`App.vue` 的 `onMounted` 只调一次，但严格模式下可能调两次）。

### 7.2 `items`：记录

```ts
state: () => ({
  list: Item[], total: number, loading: boolean,
  filters: { kind?, tag?, q? },
  lastDuplicate: string | null,
})
```

| action | 说明 |
|---|---|
| `fetch(reset)` | 列表；`reset=false` 时按 `offset=当前长度` 追加（加载更多） |
| `create(rawInput, kind)` | 新建；重复时把已有 id 放 `lastDuplicate` 并返回 `null` |
| `upload(file)` | 上传文件；同上处理重复 |
| `get(id)` | 详情（带 analysis 和 links） |
| `patch(id, patch)` | 修改；成功后更新列表里那一条 |
| `remove(id)` | 软删除；从列表移除 |
| `reanalyze(id)` | 重新分析；本地先把状态改成 pending |
| `pollPending()` | **只轮询"还在分析中"的那几条** |

`pollPending()` 是性能优化：

```ts
async pollPending() {
  const pending = this.list.filter(i => i.analysisStatus === 'pending' || i.analysisStatus === 'running')
  if (pending.length === 0) return
  await Promise.all(pending.map(async (i) => {
    try {
      const s = await http.get<{ analysisStatus: Item['analysisStatus'] }>(`/items/${i.id}/status`)
      if (s.analysisStatus !== i.analysisStatus) {
        const full = await this.get(i.id)
        const idx = this.list.findIndex(x => x.id === i.id)
        if (idx >= 0) this.list[idx] = full
      }
    } catch { /* 单条失败不影响其它条 */ }
  }))
}
```

**只在状态真的变了才拉详情**（多一次请求换取列表不整体刷新），避免页面闪烁。

`lastDuplicate` 的用途：`Capture.vue` 据此跳转到 `inbox?focus=已有id`，让用户看到"你之前记过了，就是这条"。

### 7.3 `library`：资料库

```ts
state: () => ({
  collections: Collection[], uncategorized: number, total: number,
  files: LibraryFile[], fileTotal: number,
  loading: boolean, uploading: boolean,
  collectionFilter: string | null,   // null=全部 / 'uncategorized' / 分类 id
  q: string, ext: string,
  view: 'grid' | 'list',
})
```

| action | 说明 |
|---|---|
| `fetchCollections()` / `fetchFiles(reset)` | 分类树 / 文件列表 |
| `refresh()` | 两者并行刷新 |
| `createCollection(name, parentId)` | 新建分类 |
| `renameCollection` / `deleteCollection` | 改名 / 删除 |
| `moveFile(id, collectionId)` | 移动文件（`null` = 未分类） |
| `renameFile(id, title)` | 改标题（走 `PATCH /items/{id}`） |
| `updateParsedText(id, bodyMd)` | **改解析正文**（会触发重新分析） |
| `reanalyze(id)` | 重新分析 |
| `uploadFiles(files, collectionId)` | 顺序上传多个，返回 `{ok, dup}` |
| `removeFile(id)` / `download(id, name)` | 删除 / 下载 |
| `fetchSummary(id)` / `consolidate(id)` | 读整合综述 / 生成整合综述 |

`uploadFiles` **顺序上传**（不是 `Promise.all`）：并发上传会让后端同时解析多个文件、同时调模型，容易触发限流。顺序上传慢一点，但稳。

### 7.4 `ask`：问答（最复杂的一个）

```ts
state: () => ({
  sessions: ChatSession[], messages: ChatMessage[],
  sessionId: string | null, streaming: boolean, error: string | null,
  controller: AbortController | null,
  pending: ChatAttachment[], uploading: boolean,
})
```

| action | 说明 |
|---|---|
| `loadSessions()` | 会话列表 |
| `newSession()` / `openSession(id)` | 新会话 / 打开历史会话 |
| `deleteSession(id)` / `renameSession(id, title)` | 删除 / 改名 |
| `uploadAttachment(file)` | 上传附件（放进 `pending`，下一条消息带出） |
| `removePending(id)` | 移除待发送附件 |
| `send(query, collectionIds)` | **核心：SSE 流式对话** |
| `stop()` | 中断（`controller.abort()`） |

#### `send()` 里那个必须理解的坑

```ts
const answer: ChatMessage = {
  id: uid(), role: 'assistant', content: '', citations: [],
  streaming: true, stage: 'retrieving',
  scope: collectionIds.length ? collectionIds : null,
}
this.messages.push(answer)
// 关键：push 进 reactive 数组后，必须改用数组里的「代理对象」继续赋值。
// 直接改局部原始对象 answer 不经过 Vue 的 proxy，**不会触发任何视图更新**，
// 表现就是：token 一直在悄悄累加，直到结束时 streaming 翻转才一次性显示。
const live = this.messages[this.messages.length - 1]
```

这是前端最难查的一个 bug，值得展开：

**Vue 3 的响应式原理**：`this.messages` 是 reactive 数组。`push(answer)` 时，Vue 会**把数组内容包装成 Proxy**，但**局部变量 `answer` 仍然指向原始对象**。

于是：

```ts
live.content += ev.data.t    // ✅ 改的是 Proxy target，触发视图更新
answer.content += ev.data.t  // ❌ 改的是原始对象，Proxy 不知道，视图不变
```

当时的表现是：答案"不是流式"，而是"卡住几秒然后整段出现"。因为 `content` 一直在累加，但视图没更新；直到 `finally` 里 `live.streaming = false`（改的是 Proxy），才一次性把内容渲染出来。

**通用规律**：在 Pinia action 里对 `push` 进 state 的对象做后续修改，必须从数组回取。这条经验值得记住。

#### 事件处理

```ts
for await (const ev of streamAsk({...}, this.controller.signal)) {
  if (ev.event === 'meta') {
    const sid = ev.data.sessionId as string | undefined
    if (sid && sid !== this.sessionId) {
      this.sessionId = sid
      this.loadSessions().catch(() => void 0)   // 新会话出现了，刷新列表
    }
    if (atts.length) this.pending = []          // 服务端已受理，清空待发送
  } else if (ev.event === 'status') {
    live.stage = ev.data.stage
  } else if (ev.event === 'token') {
    live.stage = 'answering'
    live.content += ev.data.t ?? ''
  } else if (ev.event === 'citation') {
    live.citations.push(ev.data as Citation)
  } else if (ev.event === 'done') {
    if (Array.isArray(ev.data.citations)) {
      // done 里是权威名单，覆盖中间累积的（防止重复）
      live.citations = ev.data.citations as Citation[]
    }
    live.tokens = ev.data.tokens
  } else if (ev.event === 'error') {
    this.error = ev.data.message ?? '回答失败，请重试'
  }
}
```

**`done` 覆盖 `citations` 而不是追加**：中间可能收到重复的 `citation` 事件（后端逐条推送 + `done` 里再带全量），以后者为准。

#### 中断

```ts
stop() {
  this.controller?.abort()
}
```

`abort()` 会让 `fetch` 抛 `AbortError`，`send()` 里捕获后不当成错误：

```ts
} catch (err) {
  if ((err as Error).name !== 'AbortError') {
    this.error = (err as Error).message
  }
} finally {
  live.streaming = false
  live.stage = undefined
  this.streaming = false
  this.controller = null
}
```

### 7.5 `todos`：待办

```ts
state: () => ({ open: Todo[], groups: TodoGroup[], loading: boolean })

function clientId(): string {
  return `web-${crypto.randomUUID?.() ?? Date.now()}`
}
```

`clientId` 是幂等键，**由前端生成**：

> 幂等键由前端生成：连点两次只会建出一条待办。约束在数据库层，不靠前端防抖。

`fetch()` 并行请求两个接口（`/todos?status=open` 和 `/todos/grouped`），一次拿到"平铺列表"和"分组"。

### 7.6 `overview`：首页聚合

```ts
state: () => ({ data: null as Overview | null, loading: false, error: '' })

actions: { async fetch() { this.data = await http.get<Overview>('/overview') } }
```

> 纯读接口，不触发模型，所以可以在导航时放心刷新。

侧栏徽记和 Today 页共用这一份数据。

### 7.7 `theme`：明暗主题

```ts
type ThemeMode = 'light' | 'dark' | 'system'
const KEY = 'pim.theme'

function apply(mode: ThemeMode) {
  const theme = resolve(mode)
  document.documentElement.dataset.theme = theme                          // ① 自己的 CSS 变量
  document.documentElement.classList.toggle('dark', theme === 'dark')     // ② Element Plus 暗色
  document.documentElement.style.colorScheme = theme                      // ③ 原生控件
}

actions: {
  init()          // 读 localStorage，跟随系统变化
  applyMode()
  setMode(mode)
  toggle()
}
```

三处同步的原因：

| 目标 | 机制 |
|---|---|
| 本项目 CSS 变量 | `html[data-theme="dark"] { ... }` |
| Element Plus 组件 | 它用 `html.dark` 类名 |
| 浏览器原生控件（滚动条、输入框） | `color-scheme` |

`system` 模式会监听系统切换：

```ts
window.matchMedia?.('(prefers-color-scheme: dark)').addEventListener('change', () => {
  if (this.mode === 'system') this.applyMode()
})
```

---

## 八、八个页面

### 8.1 `Login.vue`（306 行）

登录 / 注册二合一。表单校验（邮箱格式、密码 ≥ 8 位）、错误提示、登录后跳 `redirect`。

视觉上是全屏卡片，不套 `App.vue` 的侧栏——判断依据是**当前路由是不是公开页**（`route.meta.public`），不是"登录态不存在"。已登录的人误入 `/login` 时，页面会自己把人送回 `redirect` 或 `/today`。

### 8.2 `Today.vue`（463 行）

首页"一屏看清今天"。

| 区块 | 数据来源 |
|---|---|
| 问候语 + 统计数字 | `overview.data`（记录总数、本周新增、待办、到期） |
| 快捷记录框 | 直接调 `items.create()` |
| 最近记录 | `overview.data.recent` |
| 今日待办（前 5 条） | `todos.open.slice(0, 5)` |
| 最新总结摘要 | `overview.data.latestDigest` |

问候语按时间变（早上/下午/晚上），`greeting` computed 用 `new Date().getHours()`。

### 8.3 `Capture.vue`（300 行）

"记一笔"，最小输入路径。

- 大文本域，`Ctrl/Cmd + Enter` 提交；
- 类型选择（note / idea / link / todo）；
- 文件上传入口（点按钮或拖拽）；
- 提交后如果是重复内容，跳 `inbox?focus=<已有id>`；
- 下方显示"最近 5 条"，给"刚记的东西"即时反馈。

### 8.4 `Inbox.vue`（149 行）

记录列表 + 搜索 + 筛选。

```ts
const q = ref((route.query.q as string) || '')
const kind = ref('')
const focus = ref<string | null>(null)

// 每 3 秒轮询一次"还在分析中"的记录
timer = window.setInterval(() => store.pollPending(), 3000)
```

- 搜索框（`q`）→ `store.filters.q` → 请求 `/items?q=`；
- 类型筛选（`kind`）；
- 卡片可展开看摘要、要点、关联（`ItemCard.vue`）；
- 支持删除、重新分析；
- `?focus=<id>` 会高亮并滚动到某条（从 Capture 的重复提示跳过来）。

**轮询在 `onUnmounted` 里清掉**，否则切页面后还在跑，越积越多。

### 8.5 `Library.vue`（1750 行，最大的页面）

资料库：分类树 + 文件网格/列表 + 预览 + 整合综述。

#### 布局

```
┌──────────────┬─────────────────────────────────┐
│ 分类树        │ 工具条（搜索/类型/视图切换/上传）  │
│ （可折叠）    ├─────────────────────────────────┤
│ · 全部文件    │ 文件网格 or 列表                 │
│ · 未分类      │                                 │
│ · Agent ▸    │                                 │
│   · 概念与全景 │                                 │
│   · 工程实践   │                                 │
└──────────────┴─────────────────────────────────┘
                 ↓ 点文件
      右侧滑出预览面板（可全屏）
```

#### 分类树的组装

后端返回的是**扁平列表**（带 `parentId` / `depth` / `path`），前端自己组装成树：

```ts
const tree = computed<TreeNode[]>(() => { ... })          // 嵌套结构
const renderList = computed<{node, depth}[]>(() => { ... })  // 展平 + 只含展开的
const collapsed = ref<Set<string>>(new Set())

function isCollapsed(id: string) { return collapsed.value.has(id) }
function toggleExpand(id: string) { /* 增删 collapsed */ }
```

用 `renderList`（展平 + 缩进）而不是递归组件：Vue 里递归组件要处理 key 和事件冒泡，展平成数组后用 `v-for` + `margin-left` 更简单。

#### 分类操作收进「⋯」菜单（防误触）

每个分类行悬停时只在右侧露出一个 `⋯`，点开才是菜单（`el-dropdown`，`trigger="click"`）：
整合本分类 / 新建子分类 / 重命名 / 删除分类。之前是悬停即弹出四个并排小按钮（整合、＋子、改名、删），
鼠标扫过列表很容易误触「改名 / 删除」；改成单个触发器 + 点击展开后，悬停不再触发任何动作，
删除还要再过一层菜单和二次确认。`openMenuId` 记录当前展开项，保证鼠标移开时触发器不消失。

#### 预览：原文 / 解析 双模式

```ts
const previewMode = ref<'original' | 'parsed'>('original')   // ← 默认原文

const originalKind = computed<'iframe' | 'text' | 'office' | 'none'>(() => {
  // pdf / html → iframe
  // 纯文本类 → <pre>
  // office 文件 → 提示下载
})
```

| 文件类型 | 原文模式 | 解析模式 |
|---|---|---|
| `.pdf` | iframe 内嵌浏览器 PDF 阅读器 | 抽取出的文本 |
| `.html/.htm` | iframe 渲染 | 去标签后的文本 |
| `.txt/.md/.csv/.json/.log/.yaml` | `<pre>` 显示原始字节 | Markdown 或纯文本 |
| `.docx/.xlsx/.pptx` | 提示"请下载后查看" | 抽取出的文本 |

**默认显示原文**（用户明确要求过）："我传进来什么样，就先给我看什么样"。要看解析结果点"解析"。

原文的加载：

```ts
async function loadOriginal(f: LibraryFile) {
  revokeOriginal()                                  // 先释放上一个 blob
  originalLoading.value = true
  if (originalKind.value === 'text') {
    const res = await fetch(`/api/items/${f.id}/file`, { headers: authHeaders() })
    originalText.value = await res.text()            // 原始字节解码
  } else {
    originalUrl.value = await fetchBlobUrl(`/api/items/${f.id}/file`)
  }
}
```

`revokeOriginal()` 必须调（`URL.revokeObjectURL`），否则每预览一个文件就漏一个 blob。

#### 全屏预览

```ts
const fullscreen = ref(false)
```

全屏时面板用 `100vw × 100vh` 铺满视口（不是"大一点的弹窗"——用户明确要求"占满屏幕"）。

按 `Esc` 退出：

```ts
function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape' && fullscreen.value) fullscreen.value = false
}
```

#### 编辑解析正文

```ts
function startEditParsed() { editText.value = previewText.value; editingParsed.value = true }
async function saveParsed() {
  await library.updateParsedText(selected.value.id, editText.value)
  // 保存后后端会投递重新分析任务
}
```

界面上文案是"**保存并重新分析**"，因为改正文的副作用很大：重建摘要、切片、关联。用户必须在点之前知道。

#### 整合综述

```ts
async function openConsolidate(c: Collection) {
  summaryData.value = await library.fetchSummary(c.id)   // 读缓存
  summaryOpen.value = true
}
async function runConsolidate() {
  summaryLoading.value = true
  summaryData.value = await library.consolidate(summaryId.value)   // 同步生成（10~40 秒）
  summaryLoading.value = false
}
```

读缓存和生成分两个动作：

- 打开抽屉先读（快，秒开）；
- 看到 `stale: true`（"内容已变动"）才提示用户点"重新整合"。

#### 上传（点击 + 拖拽）

```ts
function onDrop(e: DragEvent) {
  dragOver.value = false
  const files = Array.from(e.dataTransfer?.files ?? [])
  void doUpload(files)
}
```

拖拽时会显示一个覆盖层（`dragOver` 控制），给"松手就上传"的反馈。

### 8.6 `Ask.vue`（851 行，第二大的页面）

问答界面。

#### 布局

```
┌──────────┬───────────────────────────┐
│ 会话列表  │ 消息区（滚动）              │
│ + 新对话  │  · 用户消息                 │
│          │  · 助手消息（流式 + 角标）    │
│          ├───────────────────────────┤
│          │ 附件区（待发送）             │
│          │ 输入框 + 知识范围 + 发送      │
└──────────┴───────────────────────────┘
```

#### 知识范围选择器

```ts
const scopeId = ref<string | null>(null)
const scopeOptions = computed(() => { /* 把 libraryStore.collections 转成选项 */ })
```

选中某个分类后，`send()` 会带上 `collectionIds: [id]`，后端展开子孙并在该范围内检索。

**这是"知识混杂"问题的解法**：用户可以在"Agent 资料"里问 Agent 的问题，不会被别的内容干扰。

#### 消息渲染

```vue
<div v-for="m in store.messages" :key="m.id">
  <div v-if="m.role === 'user'">{{ m.content }}</div>
  <template v-else>
    <MarkdownText :source="m.content" />
    <CitationBadge :citations="m.citations" @open="active = $event" />
    <span v-if="m.streaming" class="cursor" />
  </template>
</div>
```

- 助手消息用 `MarkdownText` 渲染（总结、列表、代码块）；
- `CitationBadge` 显示角标，点击 `@open` 弹出原文片段；
- `m.streaming` 时显示光标动画。

#### 自动滚动

```ts
watch(() => store.messages.length, () => scrollDown())
watch(() => store.messages.map(m => m.content.length).join(','), () => scrollDown())
```

两个 watch：

- 消息数量变化（新消息）→ 滚到底；
- **内容长度变化（流式 token）→ 滚到底**。

第二个的 key 用"所有内容长度的拼接"而不是"内容本身"，避免每次 token 都比较整个字符串（虽然差别不大，但这是个好习惯）。

#### 附件与图片预览

```ts
async function ensureImageUrls() {
  const all = [...store.pending, ...store.messages.flatMap(m => m.attachments ?? [])]
  for (const a of all) {
    if (a.kind !== 'image' || imageUrls.value[a.id]) continue
    imageUrls.value[a.id] = await fetchBlobUrl(`/ask/attachments/${a.id}`)
  }
}
```

图片也是走"带鉴权的 blob URL"（同下载逻辑），因为 `<img src>` 同样带不上 Authorization 头。

#### 快捷示例

```ts
function askExample(ex: string) {
  if (store.streaming) return
  input.value = ex
}
```

给新用户几个可点的示例问题，降低"不知道问什么"的门槛。

### 8.7 `Todos.vue`（194 行）

待办列表，按"今天 / 本周 / 以后 / 没有期限"分组。

```ts
onMounted(() => store.fetch())
async function add() { await store.create(t, due.value || null) }
async function toggle(id) { ... await store.toggle(found) }
function overdue(d?: string | null) { /* 判断是否逾期 */ }
```

逾期项用红色标记（`overdue` 判断）。

### 8.8 `Digest.vue`（416 行）

阶段总结页。

```ts
const kind = ref<'weekly' | 'monthly'>('weekly')
const range = ref<{ periodStart: string; periodEnd: string } | null>(null)
const list = ref<Digest[]>([])
const current = ref<Digest | null>(null)
const jobId = ref<number | null>(null)

async function loadRange() {
  range.value = await http.get(`/digests/range/preview?kind=${kind.value}`)  // 默认周期由后端算
}
async function generate() {
  const res = await http.post<{ jobId: number }>('/digests', { kind: kind.value, ...range.value })
  jobId.value = res.jobId
  poll(res.jobId)                                                           // 轮询
}
async function poll(id: number) {
  // GET /digests/jobs/{id}，status === 'done' 后拉 /digests/{digestId}
}
```

**默认时间范围由后端算**（`/digests/range/preview`）：避免前后端各写一套日期逻辑，出现"周一是这周还是上周"的分歧。

---

## 九、五个组件

### 9.1 `AppIcon.vue`（85 行）

内联 SVG 图标集，不用图标库。

```ts
const ICONS: Record<string, string> = {
  home: '<path d="..."/>',
  pen: '...',
  inbox: '...',
  folder: '...',
  chat: '...',
  todo: '...',
  chart: '...',
  dot: '...',      // 兜底
}
const inner = computed(() => ICONS[props.name] ?? ICONS.dot)
```

**为什么不用图标库**：图标库（如 `@element-plus/icons-vue`）会打包几百个图标，实际只用 10 个。内联 SVG 只要 3 KB。

### 9.2 `CitationBadge.vue`（48 行）

```ts
defineProps<{ citations: Citation[] }>()
const emit = defineEmits<{ (e: 'open', c: Citation): void }>()
```

渲染成一行可点的 `[1] [2] [3]`，点击抛 `open` 事件让父组件弹原文。

`verified: false` 的引用应该显示成"（来源未核实）"且不可点——后端已经把它降级了，前端只需尊重这个标记。

### 9.3 `CommandPalette.vue`（221 行）

`Ctrl/Cmd + K` 呼出的命令面板。

```ts
const open = defineModel<boolean>({ default: false })
const query = ref('')
const active = ref(0)
const commands = computed<Cmd[]>(() => { /* 过滤后的命令列表 */ })
```

- 上下键选择、回车执行、Esc 关闭；
- 命令主要是"跳转到某页"（可带 query，如"搜索"跳 `inbox?q=`）；
- `defineModel` 是 Vue 3.4+ 的语法，双向绑定 `open`。

### 9.4 `ItemCard.vue`（194 行）

记录卡片。

```ts
const props = defineProps<{ item: Item; expanded?: boolean }>()
const emit = defineEmits<{ (e: 'delete', id: string): void; (e: 'reanalyze', id: string): void }>()

const open = ref(props.expanded ?? false)
const statusText = computed(...)       // pending → "待分析"，failed → "分析失败"
const bodySegments = computed(...)     // 高亮 key_points 对应的片段
const capturedAt = computed(...)       // 相对时间（3 分钟前 / 昨天）
```

`bodySegments` 值得一看：它把正文按 `keyPoints` 的 `start`/`end` 切成若干段，命中的段加高亮 class。

**这正是"偏移量由程序算"的收益**：如果让模型给偏移，切分就会错位。

### 9.5 `MarkdownText.vue`（13 行）

```ts
const props = defineProps<{ source: string }>()
const md = new MarkdownIt({ html: false, linkify: true, breaks: true })
const rendered = computed(() => md.render(props.source || ''))
```

**`html: false` 是安全设置**：Markdown 里的原始 HTML 会被转义而不是渲染。否则用户记录里写一段 `<script>` 就能在别人的页面上执行（虽然当前是单用户视角，但资料库预览同源，风险真实存在）。

`breaks: true`：单个换行也当换行（更符合中文写作习惯）。

---

## 十、样式与主题

### 10.1 三层样式体系

| 层 | 位置 | 内容 |
|---|---|---|
| CSS 变量 | `styles.css` 的 `:root` / `[data-theme="dark"]` | 颜色、间距、圆角、阴影 |
| 全局基础样式 | `styles.css` 的 `body`/按钮/reset | 字体、滚动条、选中色 |
| 组件内样式 | 各 `.vue` 的 `<style scoped>` | 布局、组件特有样式 |

### 10.2 主题切换

```css
:root {
  --bg: #f7f7f5;
  --surface: #ffffff;
  --text: #1a1a1a;
  --muted: #6b6b6b;
  --border: #e5e5e2;
  --accent: #2f6f4e;
  ...
}

[data-theme='dark'] {
  --bg: #141414;
  --surface: #1c1c1c;
  --text: #ededed;
  --muted: #9a9a9a;
  --border: #2a2a2a;
  ...
}
```

所有组件只用变量，不写死颜色。这样切主题只需改 `html[data-theme]`。

### 10.3 视觉语言

从代码里能看出几个一致的约定：

| 特征 | 做法 |
|---|---|
| 圆角 | 卡片 12~16px，按钮 8~10px |
| 阴影 | 极轻（`0 1px 2px rgba(0,0,0,.04)`），靠边框区分层次 |
| 字号 | 正文 14px，小字 12px，标题 18~22px |
| 留白 | 卡片内距 16~20px，区块间距 20~24px |
| 强调色 | 墨绿 `${accent}`（和"拾穗"的调性一致） |
| 动效 | 150~200ms，只做透明度/位移，不做花哨效果 |

`.tiny` / `.small` / `.muted` / `.tabular` 这类工具类在多个组件里复用（`styles.css` 里定义）。

`tabular` 是 `font-variant-numeric: tabular-nums`——数字等宽，让"3 条"和"12 条"对齐。

---

## 十一、已知问题与改进方向

### 11.1 包体积（最重要）

当前构建产物：

```
dist/assets/index-xxxx.js   1,080 kB │ gzip: 340 kB     ← 超过 Vite 500 kB 警告线
dist/assets/index-xxxx.css    320 kB
```

原因：

| 依赖 | 体积 | 是否必要 |
|---|---|---|
| Element Plus（全量） | ~700 KB | 只用了弹窗、消息、抽屉、日期选择、下拉 |
| markdown-it | ~100 KB | 必要 |
| Vue + Router + Pinia | ~150 KB | 必要 |

**改进方向**（按性价比排序）：

1. **Element Plus 按需引入**（`unplugin-vue-components` + `unplugin-auto-import`），预计减到 200 KB 左右；
2. **路由级分包**（`build.rollupOptions.output.manualChunks`），把 Element Plus 拆成独立 chunk（首屏不加载）；
3. **`markdown-it` 换成更小的实现**（如 `marked` + 按需插件），减 40 KB。

当前没做，因为"能跑、功能完整"优先级更高。慢网环境下首屏多等 1~2 秒。

### 11.2 HTML 预览的 XSS 风险

`Library.vue` 对 `.html` 文件用 `<iframe :src="originalUrl">` 渲染。iframe 是同源的，所以用户上传的恶意 HTML 能读到 `localStorage` 里的 token。

**三种修法**（详见 [后端 · 安全与多租户](./backend/12-安全与多租户.md) 6.1）：

1. HTML 预览只显示"解析后文本"，原文件只提供下载；
2. iframe 加 `sandbox`（不带 `allow-same-origin`）；
3. 服务端强制 `Content-Disposition: attachment`。

### 11.3 其他

| 项 | 现状 | 影响 |
|---|---|---|
| 无骨架屏（部分页面） | `Library`/`Ask` 有 loading 文案，没有骨架 | 首屏感知稍慢 |
| 无虚拟滚动 | 列表一次性渲染 60 条 | 记录上千条时会卡 |
| 无国际化 | 中文硬编码 | 只面向中文用户 |
| 轮询而非推送 | Inbox 3 秒轮询、Digest 轮询 | 服务端压力小，但状态更新有延迟 |
| 无离线能力 | 无 Service Worker | 断网就不可用 |
| 移动端只做响应式 | ≤860px 换导航形态（底部标签栏 + 抽屉），未做 PWA/手势 | 可用，但没有安装到桌面、离线缓存 |

---

## 十二、常见改动指引

### 12.1 加一个页面

```ts
// 1) router/index.ts 加路由
{ path: '/settings', name: 'settings', component: () => import('@/views/Settings.vue'),
  meta: { title: '设置', sub: '偏好与账号' } }

// 2) App.vue 的 navGroups 里加一项
{ name: 'settings', label: '设置', icon: 'dot' }

// 3) 新建 views/Settings.vue
<script setup lang="ts">
const auth = useAuthStore()
</script>
<template>
  <div class="page">...</div>
</template>
```

标题和副标题在 `meta` 里，不用在页面里写。

### 12.2 加一个 store action

```ts
// stores/items.ts
async archive(id: string) {
  await http.post(`/items/${id}/archive`)
  this.list = this.list.filter(i => i.id !== id)
  this.total = Math.max(0, this.total - 1)
}
```

三个约定：调 `http`（不直接 fetch）、更新本地状态（避免重新拉整个列表）、不跳路由（让 view 决定）。

### 12.3 加一个字段

需要改两处：

1. `types.ts` 的接口定义；
2. 页面上渲染它。

后端已经返回了（`_to_item_out` 里加了映射），前端只需接收。

### 12.4 调主题颜色

只改 `styles.css` 的变量：

```css
:root {
  --accent: #2f6f4e;         /* 主色 */
  --accent-soft: #eaf2ee;    /* 主色浅底 */
}
[data-theme='dark'] {
  --accent: #7fb79a;
  --accent-soft: #1f2a25;
}
```

不要在组件里写死颜色——否则暗色模式会出问题。

### 12.5 加一个 SSE 事件类型

1. 后端在 `api/ask.py` 里 `yield sse("新事件", {...})`；
2. 前端 `stores/ask.ts` 的 `send()` 里加一个 `else if (ev.event === '新事件')` 分支；
3. 如果是新状态，`types.ts` 的 `ChatMessage` 加字段。

**不需要改 `sse.ts`**——它是通用解析器，事件类型由业务层处理。

---

## 十三、调试技巧

### 13.1 看请求

浏览器 DevTools → Network：

| 想看什么 | 怎么找 |
|---|---|
| 普通接口 | 过滤 `/api/`，看 Request Headers 里的 `Authorization` |
| SSE 流 | 过滤 `/ask`，点开 → EventStream 标签页能看到逐帧数据 |
| 上传 | 过滤 `upload`，看 FormData |

**SSE 的调试技巧**：Chrome DevTools 的 "EventStream" 标签会把每帧按 `event:` 类型分组显示，比看原始文本清楚。

### 13.2 看 Pinia 状态

装 Vue Devtools 扩展 → Pinia 标签页，能看到每个 store 的 state，还能手动改值测试。

### 13.3 常见问题对照

| 现象 | 原因 | 处置 |
|---|---|---|
| 页面空白，控制台 401 | token 过期 | 重新登录；检查 `localStorage['pim.token']` |
| 接口 404 | 后端没起 / 代理目标错 | 看 `vite.config.ts` 的 proxy，确认后端在 8000 |
| 接口 CORS | 前端端口不在后端放行列表 | 后端 `CORS_ORIGINS` 加一条 |
| 问答"卡一下全出来" | Vue proxy 坑（见 7.4） | 确认代码里用的是 `live` 而不是局部 `answer` |
| 中文乱码 | 响应头 charset 不对 | 一般不会；检查 `Content-Type` |
| 图片/文件 401 | 用了 `<img src>` / `window.open` | 改用 `fetchBlobUrl` |
| 主题切换后弹窗还是亮的 | Element Plus 需要 `html.dark` | 检查 `apply()` 里的 `classList.toggle('dark', ...)` |
| 上传大文件失败 | 超过 `MAX_UPLOAD_MB` | 调后端配置；生产还要看 nginx `client_max_body_size` |

### 13.4 类型检查报错怎么看

```bash
npm run typecheck
```

`vue-tsc` 的错误会带文件路径和行号。常见错误：

| 错误 | 原因 |
|---|---|
| `Property 'xxx' does not exist on type 'Item'` | `types.ts` 里缺字段，或后端没返回 |
| `Type 'string \| null' is not assignable to 'string'` | 没处理 null（后端很多字段可空） |
| `Cannot find module '@/xxx'` | 路径错，或 `tsconfig` 的 paths 没配 |

---

## 十四、一页速查

```
# 开发
npm run dev                # 6173，代理 /api → 127.0.0.1:8000

# 检查与构建
npm run typecheck          # vue-tsc --noEmit
npm run build              # 产出 dist/

# 关键文件
src/main.ts                应用装配（Pinia / Router / Element Plus / 401）
src/App.vue                布局 + 导航 + 主题 + 命令面板
src/api/client.ts          fetch 封装（token / 401 / 错误 / 上传 / 下载）
src/api/sse.ts             SSE 流式解析（不能用 EventSource）
src/stores/ask.ts          流式对话的核心（注意 Vue proxy 坑）
src/views/Library.vue      最大的页面（分类树 / 预览 / 整合）
src/styles.css             主题变量（改颜色只改这里）

# 三个必须记住的坑
1. SSE 必须用 fetch + ReadableStream，不能用 EventSource
2. Pinia 里改 push 进 state 的对象，必须从数组回取代理
3. 带鉴权的图片/文件必须 fetch 成 blob，不能直接用 URL
```

---

返回：[后端技术文档](./backend/README.md) · [本地启动指南](./guides/01-本地启动指南.md)
