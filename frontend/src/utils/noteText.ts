/**
 * 笔记正文的纯函数工具。
 *
 * 刻意与后端 `app/repo/notes.py` 的口径保持一致：块级标签转换行、去标签早于反转义、
 * 字数按「非空白字符」统计。前端用它做**实时**字数与摘要占位，服务端仍是最终真值
 * （保存后以后端返回的 wordCount 覆盖）。
 *
 * 不用 DOMParser：这里没有渲染需求，正则足够，也便于在 node 测试里直接跑。
 */

const BLOCK_BREAK = /<\s*(?:br|\/p|\/div|\/li|\/h[1-6]|\/tr|\/blockquote|\/pre|\/ul|\/ol|\/table)\s*\/?>/gi
const TAG = /<[^>]*>/g
const BLANK_LINES = /\n{3,}/g
const SPACES = /[ \t\u00a0]+/g

const ENTITIES: Record<string, string> = {
  '&nbsp;': ' ',
  '&amp;': '&',
  '&lt;': '<',
  '&gt;': '>',
  '&quot;': '"',
  '&#39;': "'",
  '&apos;': "'",
}

/** HTML → 纯文本。顺序：块级转换行 → 去标签 → 反转义。 */
export function htmlToText(html: string): string {
  if (!html) return ''
  let s = html.replace(BLOCK_BREAK, '\n')
  s = s.replace(TAG, '')
  s = s.replace(/&(nbsp|amp|lt|gt|quot|#39|apos);/g, (m) => ENTITIES[m] ?? m)
  s = s.replace(/\r\n?/g, '\n')
  s = s.replace(SPACES, ' ')
  s = s.split('\n').map((line) => line.trim()).join('\n')
  return s.replace(BLANK_LINES, '\n\n').trim()
}

/** 字数：非空白字符数，和飞书/语雀的「字数」口径接近。 */
export function countWords(html: string): number {
  return htmlToText(html).replace(/\s+/g, '').length
}

/** 列表行的一句话摘要：取纯文本前 N 字，换行压成空格。 */
export function excerptOf(html: string, chars = 80): string {
  const flat = htmlToText(html).replace(/\s+/g, ' ').trim()
  return flat.length > chars ? `${flat.slice(0, chars)}…` : flat
}

/** 标题为空时的展示名：列表和标签页共用，避免各处写死不同文案。 */
export function displayTitle(title: string): string {
  const t = title.trim()
  return t || '无标题笔记'
}

/** 相对时间：今天显示时刻，今年显示月日，更早显示年月日。 */
export function shortTime(iso: string, now = new Date()): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const sameDay =
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate()
  if (sameDay) {
    return d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
  }
  if (d.getFullYear() === now.getFullYear()) {
    return `${d.getMonth() + 1}月${d.getDate()}日`
  }
  return `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()}`
}
