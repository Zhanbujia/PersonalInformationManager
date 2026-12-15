/**
 * 笔记之间的链接：正文里写 `<a href="/notebooks?note=<uuid>">标题</a>`。
 *
 * 为什么不另存一张「note_links」表：
 * - 正文是唯一真值，删掉链接文字链接就该消失，多一张表就多一份会失真的副本；
 * - 反向链接查询只是 `body_html like '%note=<id>%'`，量级上完全够用。
 *
 * 为什么不存 `#/notebooks?note=` 这类哈希路由：
 * 路由是 history 模式，带 `?note=` 的绝对路径在浏览器里能直接打开、
 * 也能被 Markdown 导出原样带走，比 `#/` 更容易被其他工具识别成站内链接。
 */

/** 站内笔记链接的前缀（导出成 Markdown 后依然可读） */
export const NOTE_LINK_PATH = '/notebooks?note='

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** 生成指向某篇笔记的 href */
export function noteHref(id: string): string {
  return `${NOTE_LINK_PATH}${id}`
}

/**
 * 从 href 里取笔记 id；不是站内笔记链接就返回 null。
 *
 * 点击正文链接时用它判断「该拦截并跳转」还是「交给浏览器正常打开」，
 * 深链（`/notebooks?note=…`）也用同一个解析，两处口径不会分叉。
 */
export function noteIdFromHref(href: string | null | undefined): string | null {
  if (!href) return null
  const m = /[?&]note=([^&#]+)/.exec(href)
  if (!m) return null
  let raw = m[1]
  try {
    raw = decodeURIComponent(raw)
  } catch {
    // 非法百分号编码就按原样比，不要因为一个坏 URL 抛错
  }
  return UUID.test(raw) ? raw.toLowerCase() : null
}
