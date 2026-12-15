<script setup lang="ts">
import { computed, onMounted, onUnmounted, provide, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElDialog } from 'element-plus'
import AppIcon from '@/components/AppIcon.vue'
import CommandPalette from '@/components/CommandPalette.vue'
import ConnectionBanner from '@/components/ConnectionBanner.vue'
import ImportStatus from '@/components/ImportStatus.vue'
import ThemeSwitcher from '@/components/ThemeSwitcher.vue'
import ThemeArtwork from '@/components/ThemeArtwork.vue'
import { getToken } from '@/api/client'
import { isNativeApp, prettyApiBase, serverDisplayName } from '@/api/endpoint'
import { closeRegisteredLayer, installBackHandler } from '@/native/back'
import { installKeyboardReveal } from '@/native/keyboard'
import { syncStatusBar } from '@/native/system'
import { useAuthStore } from '@/stores/auth'
import { useLibraryStore } from '@/stores/library'
import { useOverviewStore } from '@/stores/overview'
import { useThemeStore } from '@/stores/theme'

const auth = useAuthStore()
const overview = useOverviewStore()
const theme = useThemeStore()
const library = useLibraryStore()
const route = useRoute()
const router = useRouter()

const paletteOpen = ref(false)
const appearanceOpen = ref(false)

/** 刷新页面时 token 还在、用户信息未回来：先按"已登录"渲染骨架，避免闪一下登录页。 */
const booting = computed(() => !auth.ready && !!getToken())

/**
 * 外壳（侧栏 + 顶栏）只属于受登录保护的页面。
 *
 * 这里必须同时判断路由是不是公开页，不能只看登录态：
 * 浏览器里残留一个过期 token 时 `booting` 为真、用户信息又还没验完，
 * 只看登录态就会把登录页套进侧栏里；后端连不上时这个状态还会一直挂着，
 * 于是"没登录却看见菜单"。公开页一律独占整屏。
 */
const showShell = computed(() => !route.meta.public && (auth.isLoggedIn || booting.value))

const navGroups = [
  {
    title: '概览',
    items: [{ name: 'today', label: '今日', icon: 'home' }],
  },
  {
    title: '收集',
    items: [
      { name: 'capture', label: '记一笔', icon: 'pen' },
      { name: 'inbox', label: '备忘录', icon: 'inbox', badge: 'records' },
      { name: 'notebooks', label: '笔记', icon: 'book' },
    ],
  },
  {
    title: '知识',
    items: [
      { name: 'library', label: '资料库', icon: 'folder' },
      { name: 'ask', label: '问一句', icon: 'chat' },
    ],
  },
  {
    title: '行动',
    items: [
      { name: 'todos', label: '待办', icon: 'todo', badge: 'todos' },
      { name: 'digest', label: '回顾', icon: 'chart' },
    ],
  },
]

const title = computed(() => (route.meta.title as string) || '拾穗')
const subtitle = computed(() => (route.meta.sub as string) || '')

/**
 * 移动端底部标签栏：今日 / 资料库 / 问一句 / 记一笔 / 笔记。
 *
 * 只放 5 格：第 6 格会把每格压到 65px 以下，拇指点不准。
 * 因此「笔记」替换了「备忘录」——碎片仍能从「记一笔」和抽屉进，长文没有别的入口。
 * 待办、回顾、备忘录这类低频入口留在抽屉里（抽屉是完整导航，功能不会丢）。
 */
const tabItems: { name: string; label: string; icon: string; badge?: string }[] = [
  { name: 'today', label: '今日', icon: 'home' },
  { name: 'library', label: '资料库', icon: 'folder' },
  { name: 'ask', label: '问一句', icon: 'chat' },
  { name: 'capture', label: '记一笔', icon: 'pen' },
  { name: 'notebooks', label: '笔记', icon: 'book' },
]

/** 移动端抽屉：完整导航 + 外观 + 退出 */
const drawerOpen = ref(false)
provide('openNavigation', () => { drawerOpen.value = true })

/**
 * 桌面侧栏折叠：只留图标窄条（76px），给正文腾出位置。
 * 状态存本机，刷新/重开保持；手机上侧栏整块隐藏走抽屉，不受这个值影响。
 */
const SIDEBAR_KEY = 'pim.sidebar.collapsed'
const sidebarCollapsed = ref(readSidebarCollapsed())

function readSidebarCollapsed(): boolean {
  try {
    return localStorage.getItem(SIDEBAR_KEY) === '1'
  } catch {
    return false
  }
}

function toggleSidebar() {
  sidebarCollapsed.value = !sidebarCollapsed.value
  try {
    localStorage.setItem(SIDEBAR_KEY, sidebarCollapsed.value ? '1' : '0')
  } catch {
    /* 存储不可用就只保留当前会话状态 */
  }
}

// 换页就收起抽屉，避免遮罩留在新页面上
watch(
  () => route.fullPath,
  () => {
    drawerOpen.value = false
  },
)

const initials = computed(() => {
  const name = auth.user?.displayName || auth.user?.email || '?'
  return name.slice(0, 1).toUpperCase()
})

function badgeCount(kind?: string): number {
  if (!overview.data) return 0
  if (kind === 'todos') return overview.data.todosOpen
  if (kind === 'records') return overview.data.notesTotal
  return 0
}

function onKeydown(e: KeyboardEvent) {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    paletteOpen.value = !paletteOpen.value
  }
}

/** 原生壳里才需要展示/切换服务器 */
const native = isNativeApp()
const serverLabel = serverDisplayName()
const serverHost = prettyApiBase()

onMounted(() => {
  theme.init()
  auth.bootstrap()
  window.addEventListener('keydown', onKeydown)
  void syncStatusBar(theme.resolved === 'dark')

  // 返回键分层：先关浮层（抽屉 / 命令面板 / 导入状态 / 页面自注册的详情层），
  // 再回上一页，最后退到后台
  disposeBack = installBackHandler({
    closeTopLayer: () => {
      if (drawerOpen.value) return (drawerOpen.value = false), true
      if (paletteOpen.value) return (paletteOpen.value = false), true
      if (library.importPanelOpen) return (library.importPanelOpen = false), true
      return closeRegisteredLayer()
    },
    canGoBack: () => !!window.history.state?.back,
  })

  disposeKeyboard = installKeyboardReveal()
  document.addEventListener('visibilitychange', onVisibilityChange)
})

let disposeBack: (() => void) | undefined
let disposeKeyboard: (() => void) | undefined
onUnmounted(() => {
  window.removeEventListener('keydown', onKeydown)
  disposeBack?.()
  disposeKeyboard?.()
  document.removeEventListener('visibilitychange', onVisibilityChange)
})

/**
 * 回到前台时轻量刷新。
 *
 * APP 被切到后台可能几小时，回来还是旧数字会让人以为没同步。
 * 但每次切回都请求又太吵，所以只处理"离开超过 90 秒"的情况，且只刷概览徽记；
 * 页面自己的数据由各页面决定（「问一句」与「回顾」已有各自的恢复逻辑）。
 */
const STALE_MS = 90_000
let hiddenAt = 0

function onVisibilityChange() {
  if (document.visibilityState === 'hidden') {
    hiddenAt = Date.now()
    return
  }
  if (!hiddenAt) return
  const away = Date.now() - hiddenAt
  hiddenAt = 0
  if (away < STALE_MS || !auth.isLoggedIn) return
  void overview.fetch()
}

// 主题变化时同步状态栏文字明暗（原生壳）
watch(
  () => theme.resolved,
  (v) => void syncStatusBar(v === 'dark'),
)

/** 切服务器：清掉登录态回登录页，那里能改地址（已登录时登录页会把人弹回来） */
function switchServer() {
  auth.logout()
  drawerOpen.value = false
  router.push({ name: 'login' })
}

// 登录后拉一次概览给侧栏徽记；后续切页只在不影响体验时静默刷新
watch(
  () => auth.isLoggedIn,
  (yes) => {
    if (yes) overview.fetch()
  },
  { immediate: true },
)

watch(
  () => route.name,
  () => {
    if (auth.isLoggedIn && (route.name === 'inbox' || route.name === 'todos')) overview.fetch()
  },
)

/**
 * 会话恢复走完却没拿到用户：立刻回登录页。
 *
 * 路由守卫只在"进入某个页面"时跑一次，刷新页面时它已经放行过了。
 * 如果 token 过期（401 会由统一处理器跳登录）或后端不可用（只是请求失败），
 * 用户会停在一个受保护路由上：外壳隐藏，正文却照常渲染成一个残缺页面。
 * 这里补上"恢复失败"这条路径。
 */
watch(
  () => auth.ready,
  (ready) => {
    if (!ready || auth.isLoggedIn || route.meta.public) return
    router.replace({ name: 'login', query: { redirect: route.fullPath } })
  },
)

function logout() {
  auth.logout()
  router.push({ name: 'login' })
}
</script>

<template>
  <!-- 离线/恢复提示：固定定位，不参与布局 -->
  <ConnectionBanner />

  <!-- 登录页不套外壳 -->
  <RouterView v-if="!showShell" />

  <div v-else class="app" :class="{ 'sidebar-mini': sidebarCollapsed }">
    <aside id="app-sidebar" class="sidebar">
      <div class="brand">
        <div class="brand-mark">拾</div>
        <div class="brand-text">
          <div class="brand-name">拾穗</div>
          <div class="brand-sub">个人信息管家</div>
        </div>
        <button
          class="sidebar-toggle"
          type="button"
          :aria-expanded="!sidebarCollapsed"
          aria-controls="app-sidebar"
          :title="sidebarCollapsed ? '展开侧栏' : '收起侧栏'"
          :aria-label="sidebarCollapsed ? '展开侧栏' : '收起侧栏'"
          @click="toggleSidebar"
        >
          <AppIcon :name="sidebarCollapsed ? 'right' : 'left'" :size="15" />
        </button>
      </div>

      <nav class="nav" aria-label="主导航">
        <div v-for="group in navGroups" :key="group.title" class="nav-group">
          <div class="nav-title">{{ group.title }}</div>
          <RouterLink
            v-for="item in group.items"
            :key="item.name"
            :to="{ name: item.name }"
            class="nav-item"
            :class="{ active: route.name === item.name }"
            :aria-current="route.name === item.name ? 'page' : undefined"
            :aria-label="item.label"
            :title="sidebarCollapsed ? item.label : undefined"
          >
            <AppIcon :name="item.icon" :size="18" />
            <span class="nav-label">{{ item.label }}</span>
            <span
              v-if="item.badge && badgeCount(item.badge) > 0"
              class="nav-badge"
              :class="{ warn: item.badge === 'todos' }"
            >
              {{ badgeCount(item.badge) }}
            </span>
          </RouterLink>
        </div>
      </nav>

      <div class="sidebar-art" aria-hidden="true"><ThemeArtwork v-if="!sidebarCollapsed" variant="sidebar" /></div>
      <div class="nav-foot">
        <button class="appearance-entry" :title="sidebarCollapsed ? '外观设置' : undefined" aria-label="外观设置" @click="appearanceOpen = true">
          <AppIcon name="sun" :size="18" /><span v-if="!sidebarCollapsed">外观与主题</span>
        </button>
        <div class="user-card">
          <div class="avatar">{{ initials }}</div>
          <div class="user-text">
            <div class="user-name">{{ auth.user?.displayName || auth.user?.email || '…' }}</div>
            <div class="user-role">本地账号</div>
          </div>
          <button class="logout" title="退出登录" aria-label="退出登录" @click="logout">
            <AppIcon name="logout" :size="16" />
          </button>
        </div>
      </div>
    </aside>

    <main
      class="main workspace-paper"
      :class="{ 'main-chat': route.path === '/ask', 'main-fill': route.name === 'notebooks' }"
    >
      <span class="paper-binding" aria-hidden="true"></span>
      <span class="paper-edge" aria-hidden="true"></span>
      <header class="topbar workspace-topbar">
        <button
          class="m-menu"
          aria-label="打开菜单"
          :aria-expanded="drawerOpen"
          @click="drawerOpen = true"
        >
          <AppIcon name="menu" :size="18" />
        </button>
        <div class="crumb">
          <h1>{{ title }}</h1>
          <p v-if="subtitle">{{ subtitle }}</p>
        </div>

        <div class="top-actions">
          <!-- 导入状态固定放在搜索框左侧；用 path 判断，避免路由 name 异常时入口消失。 -->
          <ImportStatus v-if="route.path === '/library'" />
          <button class="searchbtn" aria-label="搜索或跳转" @click="paletteOpen = true">
            <AppIcon name="search" :size="16" />
            <span>搜索或跳转</span>
            <span class="kbd">⌘K</span>
          </button>
          <div class="avatar top-avatar" :title="auth.user?.email">{{ initials }}</div>
        </div>
      </header>

      <div class="viewport">
        <div v-if="booting" class="booting">
          <div class="skeleton" style="width: 180px" />
          <div class="skeleton" style="width: 320px" />
          <div class="skeleton" style="width: 260px" />
        </div>
        <RouterView v-else />
      </div>

      <!-- 移动端底部标签栏：桌面隐藏 -->
      <nav class="tabbar" aria-label="主导航">
        <RouterLink
          v-for="t in tabItems"
          :key="t.name"
          :to="{ name: t.name }"
          class="tab"
          :class="{ active: route.name === t.name }"
          :aria-current="route.name === t.name ? 'page' : undefined"
        >
          <span class="tab-ico">
            <AppIcon :name="t.icon" :size="21" />
            <span v-if="t.badge && badgeCount(t.badge) > 0" class="tab-badge">
              {{ badgeCount(t.badge) }}
            </span>
          </span>
          <span class="tab-label">{{ t.label }}</span>
        </RouterLink>
      </nav>
    </main>

    <CommandPalette v-model="paletteOpen" />
    <ElDialog v-model="appearanceOpen" title="外观与主题" width="min(720px, calc(100vw - 24px))" top="5vh" append-to-body class="appearance-dialog">
      <p class="appearance-intro">选择属于你的工作空间。切换立即生效，不会离开当前页面。</p>
      <ThemeSwitcher />
      <template #footer><button class="btn primary" @click="appearanceOpen = false">完成</button></template>
    </ElDialog>

    <!-- 移动端抽屉：侧栏收起后的完整导航 -->
    <Teleport to="body">
      <transition name="drawer">
        <div v-if="drawerOpen" class="drawer-mask" @click.self="drawerOpen = false">
          <aside class="drawer" role="dialog" aria-modal="true" aria-label="导航菜单">
            <div class="drawer-head">
              <div class="brand-mark">拾</div>
              <div class="drawer-brand">
                <div class="brand-name">拾穗</div>
                <div class="brand-sub">个人信息管家</div>
              </div>
              <button class="drawer-close" aria-label="关闭菜单" @click="drawerOpen = false">
                <AppIcon name="x" :size="16" />
              </button>
            </div>

            <nav class="drawer-nav">
              <div v-for="group in navGroups" :key="group.title" class="drawer-group">
                <div class="drawer-title">{{ group.title }}</div>
                <RouterLink
                  v-for="item in group.items"
                  :key="item.name"
                  :to="{ name: item.name }"
                  class="drawer-item"
                  :class="{ active: route.name === item.name }"
                  @click="drawerOpen = false"
                >
                  <AppIcon :name="item.icon" :size="18" />
                  <span>{{ item.label }}</span>
                  <span v-if="item.badge && badgeCount(item.badge) > 0" class="drawer-badge">
                    {{ badgeCount(item.badge) }}
                  </span>
                </RouterLink>
              </div>
            </nav>

            <div class="drawer-foot">
              <button class="drawer-row" @click="drawerOpen = false; appearanceOpen = true"><AppIcon name="sun" :size="18" /><span>外观与主题</span></button>
              <button v-if="native" class="drawer-row" :title="serverHost" @click="switchServer">
                <AppIcon name="link" :size="18" />
                <span class="drawer-server">{{ serverLabel }}</span>
                <span class="drawer-switch">切换</span>
              </button>
              <div class="drawer-user">
                <div class="avatar">{{ initials }}</div>
                <div class="user-text">
                  <div class="user-name">{{ auth.user?.displayName || auth.user?.email || '…' }}</div>
                  <div class="user-role">本地账号</div>
                </div>
                <button class="logout" title="退出登录" aria-label="退出登录" @click="logout">
                  <AppIcon name="logout" :size="16" />
                </button>
              </div>
            </div>
          </aside>
        </div>
      </transition>
    </Teleport>
  </div>
</template>

<style scoped>
.app {
  /* 侧栏宽度走变量：折叠只改这一个值，正文栅格自动让位 */
  --sidebar-w: 236px;
  display: grid;
  grid-template-columns: var(--sidebar-w) minmax(0, 1fr);
  /* 锁死 grid 行高：否则内容（如问一句的历史列表）会把行撑高，
     导致 .viewport 超出视口、输入框被挤到屏幕外 */
  grid-template-rows: 100%;
  height: 100vh;
  transition: grid-template-columns 0.22s cubic-bezier(0.22, 0.61, 0.36, 1);
}
.app.sidebar-mini {
  --sidebar-w: 76px;
}

/* ---------------- 侧栏 ---------------- */
.sidebar {
  position: relative;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 20px 14px 14px;
  background: var(--forest);
  color: var(--forest-ink);
}
.sidebar::after {
  content: '';
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: radial-gradient(520px 280px at -10% 0%, var(--theme-sidebar-hover), transparent 62%);
}

.brand {
  position: relative;
  z-index: 1;
  display: flex;
  gap: 10px;
  align-items: center;
  padding: 2px 8px;
}
.brand-text {
  min-width: 0;
}

/* 折叠开关：跟品牌同一行，贴最右；折叠后换到品牌下方居中（见 .sidebar-mini） */
.sidebar-toggle {
  margin-left: auto;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border: 1px solid var(--theme-sidebar-hover);
  border-radius: 8px;
  background: var(--theme-sidebar-hover);
  color: var(--theme-sidebar-muted);
  transition: color 0.12s, background 0.12s, border-color 0.12s;
}
.sidebar-toggle:hover {
  color: var(--theme-sidebar-text);
  background: var(--theme-sidebar-hover);
  border-color: var(--line);
}
.sidebar-toggle:focus-visible {
  outline: 2px solid var(--gold);
  outline-offset: 2px;
}
.brand-mark {
  width: 36px;
  height: 36px;
  border-radius: 11px;
  background: var(--gold-soft);
  color: var(--gold-ink);
  display: grid;
  place-items: center;
  font-weight: 700;
  font-size: 17px;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.55);
}
.brand-name {
  font-weight: 600;
  font-size: 15px;
  letter-spacing: 0.5px;
}
.brand-sub {
  font-size: 10.5px;
  color: var(--theme-sidebar-muted);
  margin-top: 1px;
}

.nav {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  gap: 12px;
  overflow-y: auto;
  scrollbar-width: thin;
  padding: 2px 2px 8px 0;
}
.nav-group {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.nav-title {
  font-size: 12px;
  letter-spacing: 1.2px;
  color: var(--theme-sidebar-muted);
  padding: 0 10px;
  margin-bottom: 4px;
}
.nav-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: 9px;
  color: var(--theme-sidebar-text);
  font-size: 14px;
  min-height: 40px;
  transition: background 0.12s, color 0.12s;
}
.nav-item:hover {
  background: var(--theme-sidebar-hover);
  color: var(--theme-sidebar-text);
}
.nav-item.active {
  background: var(--theme-sidebar-selected);
  color: var(--theme-sidebar-text);
  box-shadow: inset 3px 0 0 var(--gold);
}
.nav-badge {
  margin-left: auto;
  font-size: 10.5px;
  padding: 1px 6px;
  border-radius: 20px;
  background: var(--theme-sidebar-selected);
  color: var(--theme-sidebar-text);
  font-variant-numeric: tabular-nums;
}
.nav-badge.warn {
  background: var(--warn-soft);
  color: var(--warn);
}

/* ------- 折叠态：只留 18px 图标，标签/分组名收起，徽记变成小圆点 ------- */
.sidebar-mini .sidebar {
  gap: 12px;
  padding: 20px 10px 14px;
}
/* 76px 宽放不下「图标 + 开关」并排，让开关换到品牌标记下面居中 */
.sidebar-mini .brand {
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  padding: 2px 0;
}
.sidebar-mini .sidebar-toggle {
  margin-left: 0;
}
.sidebar-mini .brand-text {
  display: none;
}
.sidebar-mini .nav {
  gap: 10px;
  padding-right: 0;
}
.sidebar-mini .nav-title {
  display: none;
}
.sidebar-mini .nav-group {
  gap: 4px;
}
.sidebar-mini .nav-item {
  justify-content: center;
  gap: 0;
  padding: 10px 0;
}
.sidebar-mini .nav-label {
  display: none;
}
.sidebar-mini .nav-badge {
  position: absolute;
  top: 5px;
  right: 7px;
  width: 6px;
  height: 6px;
  padding: 0;
  border-radius: 50%;
  font-size: 0;
  line-height: 0;
  overflow: hidden;
}
.sidebar-mini .nav-item.active {
  box-shadow: inset 0 0 0 1px var(--theme-sidebar-hover);
}
.sidebar-mini .user-card {
  flex-direction: column;
  gap: 8px;
  padding: 10px 0;
}
.sidebar-mini .user-text {
  display: none;
}
.sidebar-mini .logout {
  margin-left: 0;
}

.sidebar-art { position: absolute; bottom: 126px; right: 4px; width: 138px; opacity: .82; pointer-events: none; }
.appearance-entry { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 42px; padding: 8px 10px; margin-bottom: 8px; border: 1px solid var(--line); border-radius: var(--r-sm); background: var(--forest); color: var(--forest-ink); font: inherit; font-size: 14px; text-align: left; }
.appearance-entry:hover { background: var(--theme-sidebar-hover); }
.sidebar-mini .appearance-entry { justify-content: center; padding-inline: 0; }
.appearance-intro { margin: 0 0 24px; color: var(--muted); font-size: 14px; line-height: 1.7; }
@media (max-height: 740px) { .sidebar-art { display: none; } }
.nav-foot {
  flex-shrink: 0;
  position: relative;
  z-index: 1;
  margin-top: auto;
}
.user-card {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 10px;
  border-radius: 11px;
  background: var(--theme-sidebar-hover);
}
.user-text {
  min-width: 0;
}
.user-name {
  font-size: 12.5px;
  color: var(--theme-sidebar-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 118px;
}
.user-role {
  font-size: 10.5px;
  color: var(--theme-sidebar-muted);
}
.avatar {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  flex-shrink: 0;
  background: var(--green);
  color: var(--on-primary);
  display: grid;
  place-items: center;
  font-size: 12px;
  font-weight: 600;
}
.logout {
  margin-left: auto;
  border: none;
  background: none;
  color: var(--theme-sidebar-muted);
  padding: 4px;
  border-radius: 6px;
  display: grid;
  place-items: center;
}
.logout:hover {
  color: var(--theme-sidebar-text);
  background: var(--theme-sidebar-hover);
}

/* ---------------- 主区 ---------------- */
.main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}
.topbar {
  position: sticky;
  top: 0;
  z-index: 20;
  height: 64px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 0 28px;
  background: var(--bg);
  border-bottom: 1px solid var(--line);
}
.crumb h1 {
  font-size: 16px;
  letter-spacing: 0.2px;
}
.crumb p {
  margin: 0;
  font-size: 11.5px;
  color: var(--muted);
}
.top-actions {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 8px;
}
.searchbtn {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 220px;
  padding: 7px 11px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--muted);
  font-size: 12.5px;
}
.searchbtn:hover {
  border-color: var(--green);
  color: var(--green);
}
.kbd {
  margin-left: auto;
  font-size: 10.5px;
  border: 1px solid var(--line);
  border-radius: 5px;
  padding: 1px 5px;
  color: var(--muted);
  background: var(--surface-2);
}
.top-avatar {
  width: 34px;
  height: 34px;
  font-size: 12px;
}

.viewport {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 26px 28px 64px;
}
.main-chat .viewport {
  padding: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
/* 笔记页：自己管滚动（左列表 + 右正文各滚各的），外壳不能再给 padding 和滚动 */
.main-fill .viewport {
  padding: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.main-fill .viewport > :deep(*) {
  flex: 1;
  min-height: 0;
}
.main-chat .viewport > :deep(.ask) {
  flex: 1;
  min-height: 0;
}
.booting {
  display: flex;
  flex-direction: column;
  gap: 14px;
  max-width: 720px;
}

/* ---------------- 响应式 ---------------- */

/* 中等屏：顶栏搜索收成图标，别和标题抢空间 */
@media (max-width: 1020px) {
  .searchbtn {
    min-width: 0;
  }
  .searchbtn span,
  .kbd {
    display: none;
  }
}

/* 移动端才出现的两块导航：顶部菜单按钮 + 底部标签栏 */
.m-menu {
  display: none;
}
.tabbar {
  display: none;
}

@media (max-width: 860px) {
  /*
   * 侧栏在手机上会挤成一条横向滚动条（图标一半露在外面），所以整块隐掉，
   * 换成「底部 5 个常用入口 + 抽屉里放完整导航」。
   * 高度用 dvh 跟随浏览器地址栏收放；不支持 dvh 的老浏览器退回 vh。
   */
  .app {
    display: flex;
    flex-direction: column;
    height: 100vh;
    height: 100dvh;
  }
  .sidebar {
    display: none;
  }
  .main {
    flex: 1;
    min-height: 0;
  }

  .topbar {
    height: auto;
    min-height: 54px;
    padding: max(6px, env(safe-area-inset-top, 0px)) 12px 6px;
    gap: 8px;
  }
  .m-menu {
    display: grid;
    place-items: center;
    width: 44px;
    height: 44px;
    flex-shrink: 0;
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--ink-2);
  }
  .m-menu:active {
    background: var(--surface-2);
  }
  .crumb {
    flex: 1;
    min-width: 0;
  }
  .crumb h1 {
    font-size: 15.5px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  /* 手机上标题一行就够，副标题会把顶栏撑高 */
  .crumb p {
    display: none;
  }
  .top-actions {
    gap: 6px;
    flex-shrink: 0;
  }
  .searchbtn {
    width: 44px;
    height: 44px;
    padding: 0;
    justify-content: center;
  }
  .top-avatar {
    display: none;
  }
  .viewport {
    padding: 14px 14px 24px;
  }

  /* 底部标签栏：作为 flex 子项常驻，比 fixed 更不容易被软键盘顶飞 */
  .tabbar {
    display: flex;
    flex-shrink: 0;
    align-items: stretch;
    gap: 2px;
    padding: 4px 4px calc(4px + env(safe-area-inset-bottom, 0px));
    background: var(--surface);
    border-top: 1px solid var(--line);
    box-shadow: 0 -4px 16px rgba(30, 42, 36, 0.06);
  }
  .tab {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 1px;
    padding: 5px 2px 3px;
    border-radius: 10px;
    color: var(--muted);
    font-size: 10.5px;
    line-height: 1.25;
    transition: color 0.12s;
  }
  .tab:active {
    background: var(--surface-2);
  }
  .tab-ico {
    position: relative;
    display: grid;
    place-items: center;
    width: 36px;
    height: 26px;
    border-radius: 9px;
  }
  .tab.active {
    color: var(--green);
    font-weight: 600;
  }
  .tab.active .tab-ico {
    background: var(--green-soft);
  }
  .tab-label {
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tab-badge {
    position: absolute;
    top: -2px;
    right: 2px;
    min-width: 15px;
    height: 15px;
    padding: 0 4px;
    border-radius: 20px;
    background: var(--gold);
    color: var(--theme-sidebar-text);
    font-size: 9.5px;
    font-weight: 600;
    line-height: 15px;
    text-align: center;
  }
}

/*
 * 横屏手机（高度 < 480）纵向空间本来就少，底部标签栏会吃掉 58px，
 * 这时把标签栏收掉，导航统一走左上角抽屉，页面多出近一成可视高度。
 */
@media (max-width: 860px) and (max-height: 480px) and (orientation: landscape) {
  .app {
    --tabbar-h: 0px;
  }
  .tabbar {
    display: none;
  }
}

@media (max-width: 860px) {
  .main-chat .topbar { display: none; }
  .main-chat .viewport { padding: 0; overflow: hidden; }
  .tab-label { font-size: 12px; font-weight: 500; }
  .tab { min-height: 56px; justify-content: center; gap: 4px; }
  .tab-ico { width: 48px; height: 28px; }
  .top-actions > .icon-btn { display: none; }
  .m-menu { border-color: transparent; background: transparent; }
  .crumb h1 { font-size: 19px; font-weight: 650; }
  .viewport { overscroll-behavior-y: contain; scroll-padding-block: 16px; }
  .tabbar { padding-inline: max(6px, env(safe-area-inset-left, 0px)) max(6px, env(safe-area-inset-right, 0px)); box-shadow: none; }
  .tab.active .tab-ico {
    background: var(--accent-soft);
    border-radius: 12px;
    box-shadow: 0 0 0 5px var(--accent-soft);
  }
  .topbar { padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px)); }
}

/* ---------------- 移动端抽屉（完整导航） ---------------- */.drawer-mask {
  position: fixed;
  inset: 0;
  z-index: 1100;
  background: var(--overlay);
}
.drawer {
  position: absolute;
  top: 0;
  left: 0;
  bottom: 0;
  width: min(300px, 84vw);
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: calc(16px + env(safe-area-inset-top, 0px)) 12px
    calc(14px + env(safe-area-inset-bottom, 0px));
  background: var(--forest);
  color: var(--forest-ink);
  box-shadow: var(--shadow-lg);
  overflow-y: auto;
}
.drawer-head {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 6px 6px;
}
.drawer-brand {
  min-width: 0;
}
.drawer-close {
  margin-left: auto;
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border: none;
  border-radius: 9px;
  background: var(--theme-sidebar-hover);
  color: inherit;
}
.drawer-nav {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.drawer-group {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.drawer-title {
  font-size: 10px;
  letter-spacing: 1.2px;
  color: var(--theme-sidebar-muted);
  padding: 0 10px 4px;
}
.drawer-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 10px;
  border-radius: 9px;
  color: var(--theme-sidebar-text);
  font-size: 14px;
}
.drawer-item:active {
  background: var(--theme-sidebar-hover);
}
.drawer-item.active {
  background: var(--theme-sidebar-selected);
  color: var(--theme-sidebar-text);
  box-shadow: inset 3px 0 0 var(--gold);
}
.drawer-badge {
  margin-left: auto;
  font-size: 10.5px;
  padding: 1px 6px;
  border-radius: 20px;
  background: var(--theme-sidebar-hover);
  color: var(--theme-sidebar-text);
}
.drawer-foot {
  margin-top: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-top: 12px;
}
.drawer-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 10px;
  border: none;
  border-radius: 9px;
  background: var(--theme-sidebar-hover);
  color: inherit;
  font-size: 13.5px;
}
.drawer-user {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 10px;
  border-radius: 11px;
  background: var(--theme-sidebar-hover);
}
/* 原生壳：抽屉里显示当前服务器，点一下回登录页换地址 */
.drawer-row .drawer-server {
  flex: 1;
  min-width: 0;
  text-align: left;
  font-size: 12.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--theme-sidebar-muted);
}
.drawer-row .drawer-switch {
  flex-shrink: 0;
  font-size: 11.5px;
  padding: 1px 8px;
  border-radius: 20px;
  background: var(--theme-sidebar-selected);
}

.drawer-enter-active,
.drawer-leave-active {
  transition: opacity 0.18s ease;
}
.drawer-enter-active .drawer,
.drawer-leave-active .drawer {
  transition: transform 0.22s cubic-bezier(0.22, 0.61, 0.36, 1);
}
.drawer-enter-from,
.drawer-leave-to {
  opacity: 0;
}
.drawer-enter-from .drawer,
.drawer-leave-to .drawer {
  transform: translateX(-100%);
}

/* 系统要求减少动效时不做宽度动画，直接切换 */
@media (prefers-reduced-motion: reduce) {
  .app,
  .sidebar-toggle {
    transition: none;
  }
}
</style>
