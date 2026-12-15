/**
 * 笔记导出：HTML → Markdown。
 *
 * 为什么要单独一层：正文真值是 HTML，但**导出必须给人能带走的纯文本格式**。
 * 直接用 `htmlToText` 会丢标题层级、列表、代码块——导出的东西就没法再编辑了。
 * 所以这里用 turndown + gfm（表格、删除线）做一次真正的结构转换。
 *
 * 边界：只做「富文本 → Markdown」单向前进。不要反向解析 Markdown 回 HTML，
 * 那条路在有损边缘（嵌套列表、混合行内样式）永远对不齐，正文真值仍然是 `body_html`。
 */

import TurndownService from 'turndown'
import { gfm } from 'turndown-plugin-gfm'
import { displayTitle } from './noteText'

/** 规则表构造成本不低，导出又是低频操作，做一次单例即可 */
const turndown = new TurndownService({
  headingStyle: 'atx',
  hr: '---',
  bulletListMarker: '-',
  codeBlockStyle: 'fenced',
  emDelimiter: '*',
  strongDelimiter: '**',
  linkStyle: 'inlined',
})
turndown.use(gfm)

// turndown-plugin-gfm 的删除线输出单波浪线 `~x~`，Obsidian / GitHub 都只认 `~~x~~`。
// 这条规则必须放在 use(gfm) 之后，否则会被插件里的同名规则覆盖回去。
turndown.addRule('strikethrough', {
  // 用断言函数而不是标签名数组：'strike' 不在 HTMLElementTagNameMap 里，TS 会拒绝
  filter: (node) => ['DEL', 'S', 'STRIKE'].includes(node.nodeName),
  replacement: (content) => (content.trim() ? `~~${content}~~` : ''),
})

// 空段落（编辑器里连按回车留下的 <p></p>）会转成一串空行，压成单个空行。
// 但「只有一张图」的段落 textContent 也是空的，不排掉就会把插图整段吞掉——
// 这个 bug 是导出绝对路径的测试抓出来的，别再退回去。
turndown.addRule('blankParagraph', {
  filter: (node) =>
    node.nodeName === 'P' &&
    !(node.textContent ?? '').trim() &&
    !(node as HTMLElement).querySelector?.('img'),
  replacement: () => '\n',
})

export interface ExportMeta {
  title: string
  notebook?: string | null
  tags?: string[]
  createdAt?: string
  updatedAt?: string
  /**
   * API 基址（如 `https://host/api`）。给了就把正文里的 `/notes/images/…`
   * 补成绝对地址——导出的 Markdown 通常会被别的工具（Obsidian、静态站点）
   * 在别的目录里打开，相对路径一律找不到图片。
   */
  baseUrl?: string
}

/** YAML 双引号字符串：反斜杠与引号都要转义，否则标题里的 `"` 会让 frontmatter 失效 */
function yamlString(value: string): string {
  return `"${value.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`
}

/**
 * 把 `<img src="/…">` 补成绝对地址。
 *
 * 只动以 `/` 开头的 src：已经是 `http(s)://` 或 `data:` 的原样保留，
 * 否则会把外链图片也拼成 `https://host/api/https://…` 这种废地址。
 *
 * Web 版的 `getApiBase()` 就是 `/api`（同源相对），单靠它拼出来的仍是相对路径，
 * 导出的文件换到 Obsidian 里照样裂图——所以相对基址要用 `location.origin` 补全。
 */
export function absolutizeImages(html: string, baseUrl?: string): string {
  const base = absoluteBase(baseUrl)
  if (!base) return html
  return html.replace(
    /(<img\b[^>]*?\bsrc=")(\/[^"]*)(")/gi,
    (_m, head: string, src: string, tail: string) => `${head}${base}${src}${tail}`,
  )
}

function absoluteBase(baseUrl?: string): string {
  const raw = (baseUrl || '').replace(/\/+$/, '')
  if (!raw) return ''
  if (/^https?:\/\//i.test(raw)) return raw
  // 相对基址（Web 版 `/api`）：没有 origin 可用时（node 测试）只能保持相对
  if (typeof location !== 'undefined' && location.origin) return `${location.origin}${raw}`
  return ''
}

/** 正文转 Markdown（不含 frontmatter），也用于「复制 Markdown」 */
export function htmlToMarkdown(html: string, opts: { baseUrl?: string } = {}): string {
  const md = turndown.turndown(absolutizeImages(html || '', opts.baseUrl))
  return md.replace(/\n{3,}/g, '\n\n').trim()
}

/**
 * 生成带 frontmatter 的完整 Markdown 文件内容。
 *
 * frontmatter 不是装饰：Obsidian / Logseq / 静态站点都按它读标题与标签，
 * 导出后能直接被这些工具接管，笔记才算真的「能带走」。
 */
export function noteToMarkdown(html: string, meta: ExportMeta): string {
  const body = htmlToMarkdown(html, { baseUrl: meta.baseUrl })
  const head = ['---', `title: ${yamlString(displayTitle(meta.title))}`]
  if (meta.notebook) head.push(`notebook: ${yamlString(meta.notebook)}`)
  if (meta.tags && meta.tags.length) {
    head.push(`tags: [${meta.tags.map(yamlString).join(', ')}]`)
  }
  if (meta.createdAt) head.push(`created: ${meta.createdAt}`)
  if (meta.updatedAt) head.push(`updated: ${meta.updatedAt}`)
  head.push('---')
  return `${head.join('\n')}\n\n${body}\n`
}

/** 文件名：去掉各系统都不接受的字符，别让一次导出在 Windows 上直接失败 */
export function markdownFilename(title: string): string {
  const base = displayTitle(title)
    .replace(/[\\/:*?"<>|\r\n\t]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  return `${base.slice(0, 80) || '笔记'}.md`
}

/** 触发浏览器下载；返回是否成功发起（WebView 里可能被拦，由调用方兜底） */
export function downloadText(filename: string, content: string): boolean {
  try {
    const blob = new Blob([content], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.rel = 'noopener'
    document.body.appendChild(a)
    a.click()
    a.remove()
    // 立刻 revoke 会让某些浏览器取消下载，挪到之后
    window.setTimeout(() => URL.revokeObjectURL(url), 10_000)
    return true
  } catch {
    return false
  }
}
