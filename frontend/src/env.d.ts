/// <reference types="vite/client" />

declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<{}, {}, any>
  export default component
}

interface ImportMetaEnv {
  readonly VITE_API_BASE?: string
  /** 原生壳默认预填的服务器地址；留空则不预置 */
  readonly VITE_DEFAULT_HOST?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

/** turndown-plugin-gfm 没有自带类型，也不在 DefinitelyTyped 里；只用到两个规则函数 */
declare module 'turndown-plugin-gfm' {
  import type TurndownService from 'turndown'
  export const gfm: TurndownService.Plugin
  export const tables: TurndownService.Plugin
  export const strikethrough: TurndownService.Plugin
}
