/**
 * 文件保存与「用其他应用打开」。
 *
 * 为什么要单独一层：Android WebView **不支持** `blob:` + `<a download>` 的下载方式
 * （桌面浏览器那套 `document.createElement('a').click()` 在 WebView 里点了没反应，也不报错）。
 * 原生壳里必须走 Filesystem 写盘 + Share 唤起系统「打开方式」，
 * 这样 PDF / Word 才能交给系统里的 WPS、Office、PDF 阅读器打开。
 *
 * Web 版行为完全不变：仍然用 blob + a.click()。
 */

import { Capacitor } from '@capacitor/core'
import { Directory, Filesystem } from '@capacitor/filesystem'
import { Share } from '@capacitor/share'

/** 写进 Downloads 下的子目录，用户在「文件」App 里能直接找到 */
const SUB_DIR = '拾穗'

export function isNative(): boolean {
  return Capacitor.isNativePlatform()
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const s = String(reader.result || '')
      // FileReader 产出形如 data:...;base64,XXXX，Filesystem 只要逗号后面那段
      resolve(s.slice(s.indexOf(',') + 1))
    }
    reader.onerror = () => reject(reader.error ?? new Error('读取文件失败'))
    reader.readAsDataURL(blob)
  })
}

/** 文件名里不能有路径分隔符与非法字符，否则写盘会失败 */
function safeName(name: string, fallback = 'download'): string {
  const cleaned = (name || fallback).replace(/[\\/:*?"<>|]/g, '_').trim()
  return cleaned || fallback
}

/**
 * 把已经在内存里的 Blob 存到手机并弹出「打开方式」。
 * 返回保存后的路径（供 UI 提示），失败抛错由调用方处理。
 */
export async function saveBlobToDevice(
  blob: Blob,
  filename: string,
  opts: { share?: boolean } = {},
): Promise<string> {
  const name = safeName(filename)
  const data = await blobToBase64(blob)

  const written = await Filesystem.writeFile({
    path: `${SUB_DIR}/${name}`,
    data,
    directory: Directory.Documents,
    recursive: true,
  })

  if (opts.share !== false) {
    await Share.share({
      title: name,
      url: written.uri,
      dialogTitle: '打开方式',
    }).catch(() => {
      // 用户取消分享不算失败：文件已经存下来了
    })
  }
  return written.uri
}

/**
 * 原生壳里的下载入口：先把带鉴权的响应读成 Blob，再交给上面的保存逻辑。
 * 这里刻意复用 `fetch` 而不是 CapacitorHttp —— 后者会把请求交给原生层，
 * 拿不到 blob 流，也没有必要为了下载额外开一条通道。
 */
export async function saveUrlContent(
  url: string,
  headers: Record<string, string>,
  filename: string,
  opts: { share?: boolean } = {},
): Promise<string> {
  const res = await fetch(url, { headers })
  if (!res.ok) throw new Error(`下载失败（${res.status}）`)
  return saveBlobToDevice(await res.blob(), filename, opts)
}
