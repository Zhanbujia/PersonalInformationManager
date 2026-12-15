import type { ThemeManifest } from './contract'
import { createThemeRegistry } from './registry'

// 新主题目录仅需提供 default 导出的 manifest.ts，无需修改业务或注册入口。
const modules = import.meta.glob<{ default: ThemeManifest | readonly ThemeManifest[] }>(
  './*/manifest.ts', { eager: true },
)
export const themeRegistry = createThemeRegistry(Object.values(modules).flatMap(module =>
  Array.isArray(module.default) ? module.default : [module.default as ThemeManifest],
))
export * from './contract'
export { createThemeRegistry } from './registry'
