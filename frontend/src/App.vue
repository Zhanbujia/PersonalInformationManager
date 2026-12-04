<script setup lang="ts">
import { computed, onMounted, onUnmounted, provide, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import CommandPalette from '@/components/CommandPalette.vue'
import ImportStatus from '@/components/ImportStatus.vue'
import { getToken } from '@/api/client'
import { isNativeApp, prettyApiBase, serverDisplayName } from '@/api/endpoint'
import { closeRegisteredLayer, installBackHandler } from '@/native/back'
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
 * 移动端底部标签栏：今日 / 资料库 / 问一句 / 记一笔 / 备忘录。
 * 待办、回顾这类低频入口留在抽屉里（抽屉是完整导航，功能不会丢）。
 */
const tabItems: { name: string; label: string; icon: string; badge?: string }[] = [
  { name: 'today', label: '今日', icon: 'home' },
  { name: 'library', label: '资料库', icon: 'folder' },
  { name: 'ask', label: '问一句', icon: 'chat' },
  { name: 'capture', label: '记一笔', icon: 'pen' },
  { name: 'inbox', label: '备忘录', icon: 'inbox' },
]

/** 移动端抽屉：完整导航 + 外观 + 退出 */
const drawerOpen = ref(false)
provide('openNavigation', () => { drawerOpen.value = true })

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
  // 再回上一页，最后退出
  disposeBack = installBackHandler({
    closeTopLayer: () => {
      if (drawerOpen.value) return (drawerOpen.value = false), true
      if (paletteOpen.value) return (paletteOpen.value = false), true
      if (library.importPanelOpen) return (library.importPanelOpen = false), true
      return closeRegisteredLayer()
    },
    canGoBack: () => !!window.history.state?.back,
  })
})

let disposeBack: (() => void) | undefined
onUnmounted(() => {
  window.removeEventListener('keydown', onKeydown)
  disposeBack?.()
})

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
  <!-- 登录页不套外壳 -->
  <RouterView v-if="!showShell" />

  <div v-else class="app">
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-mark">拾</div>
        <div class="brand-text">
          <div class="brand-name">拾穗</div>
          <div class="brand-sub">个人信息管家</div>
        </div>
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
          >
            <AppIcon :name="item.icon" :size="18" />
            <span>{{ item.label }}</span>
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

      <div class="nav-foot">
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

    <main class="main" :class="{ 'main-chat': route.path === '/ask' }">
      <header class="topbar">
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
          <button
            class="icon-btn"
            :title="theme.resolved === 'dark' ? '切换到浅色' : '切换到深色'"
            :aria-label="theme.resolved === 'dark' ? '切换到浅色' : '切换到深色'"
            @click="theme.toggle()"
          >
            <AppIcon :name="theme.resolved === 'dark' ? 'sun' : 'moon'" :size="17" />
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
              <button v-if="native" class="drawer-row" :title="serverHost" @click="switchServer">
                <AppIcon name="link" :size="18" />
                <span class="drawer-server">{{ serverLabel }}</span>
                <span class="drawer-switch">切换</span>
              </button>
              <button class="drawer-row" @click="theme.toggle()">
                <AppIcon :name="theme.resolved === 'dark' ? 'sun' : 'moon'" :size="18" />
                <span>{{ theme.resolved === 'dark' ? '切换到浅色' : '切换到深色' }}</span>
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
  display: grid;
  grid-template-columns: 236px minmax(0, 1fr);
  /* 锁死 grid 行高：否则内容（如问一句的历史列表）会把行撑高，
     导致 .viewport 超出视口、输入框被挤到屏幕外 */
  grid-template-rows: 100%;
  height: 100vh;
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
  background: radial-gradient(520px 280px at -10% 0%, rgba(255, 255, 255, 0.08), transparent 62%);
}

.brand {
  position: relative;
  z-index: 1;
  display: flex;
  gap: 10px;
  align-items: center;
  padding: 2px 8px;
}
.brand-mark {
  width: 36px;
  height: 36px;
  border-radius: 11px;
  background: linear-gradient(145deg, #e2d3ad, #b08145);
  color: #1d3a2c;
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
  color: rgba(243, 239, 228, 0.55);
  margin-top: 1px;
}

.nav {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  gap: 15px;
  overflow-y: auto;
  padding-right: 2px;
}
.nav-group {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.nav-title {
  font-size: 10px;
  letter-spacing: 1.2px;
  color: rgba(243, 239, 228, 0.42);
  padding: 0 10px;
  margin-bottom: 4px;
}
.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: 9px;
  color: rgba(243, 239, 228, 0.76);
  font-size: 13px;
  transition: background 0.12s, color 0.12s;
}
.nav-item:hover {
  background: rgba(255, 255, 255, 0.07);
  color: #fff;
}
.nav-item.active {
  background: rgba(255, 255, 255, 0.11);
  color: #fff;
  box-shadow: inset 3px 0 0 var(--gold);
}
.nav-badge {
  margin-left: auto;
  font-size: 10.5px;
  padding: 1px 6px;
  border-radius: 20px;
  background: rgba(255, 255, 255, 0.13);
  color: rgba(255, 255, 255, 0.85);
  font-variant-numeric: tabular-nums;
}
.nav-badge.warn {
  background: rgba(210, 163, 106, 0.22);
  color: #e8cfa6;
}

.nav-foot {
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
  background: rgba(255, 255, 255, 0.06);
}
.user-text {
  min-width: 0;
}
.user-name {
  font-size: 12.5px;
  color: rgba(243, 239, 228, 0.9);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 118px;
}
.user-role {
  font-size: 10.5px;
  color: rgba(243, 239, 228, 0.45);
}
.avatar {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  flex-shrink: 0;
  background: linear-gradient(135deg, #2f6b4f, #b08145);
  color: #fff;
  display: grid;
  place-items: center;
  font-size: 12px;
  font-weight: 600;
}
.logout {
  margin-left: auto;
  border: none;
  background: none;
  color: rgba(243, 239, 228, 0.55);
  padding: 4px;
  border-radius: 6px;
  display: grid;
  place-items: center;
}
.logout:hover {
  color: #fff;
  background: rgba(255, 255, 255, 0.1);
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
    color: #fff;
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
  background: rgba(20, 30, 24, 0.42);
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
  background: rgba(255, 255, 255, 0.08);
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
  color: rgba(243, 239, 228, 0.45);
  padding: 0 10px 4px;
}
.drawer-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 10px;
  border-radius: 9px;
  color: rgba(243, 239, 228, 0.82);
  font-size: 14px;
}
.drawer-item:active {
  background: rgba(255, 255, 255, 0.07);
}
.drawer-item.active {
  background: rgba(255, 255, 255, 0.12);
  color: #fff;
  box-shadow: inset 3px 0 0 var(--gold);
}
.drawer-badge {
  margin-left: auto;
  font-size: 10.5px;
  padding: 1px 6px;
  border-radius: 20px;
  background: rgba(255, 255, 255, 0.14);
  color: #fff;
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
  background: rgba(255, 255, 255, 0.06);
  color: inherit;
  font-size: 13.5px;
}
.drawer-user {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 10px;
  border-radius: 11px;
  background: rgba(255, 255, 255, 0.06);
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
  color: rgba(243, 239, 228, 0.72);
}
.drawer-row .drawer-switch {
  flex-shrink: 0;
  font-size: 11.5px;
  padding: 1px 8px;
  border-radius: 20px;
  background: rgba(255, 255, 255, 0.12);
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
</style>
