import { defineStore } from 'pinia'

export type ThemeMode = 'light' | 'dark' | 'system'

const KEY = 'pim.theme'

/** 读系统偏好。SSR 不存在，但这里只跑在浏览器，直接读 matchMedia。 */
function systemPrefersDark(): boolean {
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false
}

function resolve(mode: ThemeMode): 'light' | 'dark' {
  return mode === 'system' ? (systemPrefersDark() ? 'dark' : 'light') : mode
}

function apply(mode: ThemeMode) {
  const theme = resolve(mode)
  document.documentElement.dataset.theme = theme
  // Element Plus 的暗色变量挂载在 html.dark 上，同步一下，弹窗/消息也跟着换肤
  document.documentElement.classList.toggle('dark', theme === 'dark')
  // 让浏览器原生控件（滚动条、表单）也跟着换肤
  document.documentElement.style.colorScheme = theme
}

export const useThemeStore = defineStore('theme', {
  state: () => ({
    mode: 'system' as ThemeMode,
    /** 实际生效的主题，供界面显示当前状态 */
    resolved: 'light' as 'light' | 'dark',
  }),

  actions: {
    init() {
      const saved = localStorage.getItem(KEY) as ThemeMode | null
      this.mode = saved === 'light' || saved === 'dark' || saved === 'system' ? saved : 'system'
      this.applyMode()

      // 跟随系统时，系统切换要实时生效
      window.matchMedia?.('(prefers-color-scheme: dark)').addEventListener('change', () => {
        if (this.mode === 'system') this.applyMode()
      })
    },

    applyMode() {
      apply(this.mode)
      this.resolved = resolve(this.mode)
    },

    setMode(mode: ThemeMode) {
      this.mode = mode
      localStorage.setItem(KEY, mode)
      this.applyMode()
    },

    /** 在明暗之间切换（system 视为当前生效值取反） */
    toggle() {
      this.setMode(this.resolved === 'dark' ? 'light' : 'dark')
    },
  },
})
