import './skin.css'
import artworkUrl from './artwork.svg?url'
import sidebarArtworkUrl from './sidebar.svg?url'
import type { ThemeManifest } from '../contract'
import { createTokens, type Material } from '../palette'

const material: Material = {
  radius: '12px', body: '"Microsoft YaHei", "PingFang SC", "Trebuchet MS", sans-serif',
  heading: '"Arial Black", "Microsoft YaHei", "PingFang SC", sans-serif', border: 'solid', blur: '0px',
  stroke: '1.8', duration: '220ms', density: '1.05',
  shadow: 'inset 0 0 0 2px #30343b20, 5px 5px 0 #46649e38',
  raised: 'inset 0 0 0 2px #30343b20, 8px 8px 0 #46649e50', control: '3px 3px 0 #30343b70',
  pattern: 'linear-gradient(118deg, #46649e08 0 18%, transparent 18% 78%, #ed704d0a 78%), repeating-linear-gradient(100deg, transparent 0 5px, #80633c08 6px 7px)',
}
const manifest: ThemeManifest = {
  artworkUrl,
  sidebarArtworkUrl,
  id: 'illustration-studio', name: '手绘插画工作室', description: '杂志彩纸拼贴、钴蓝画板、陶红剪纸与粗黑编辑线',
  decoration: { kind: 'editorial-collage', placement: 'corners' },
  decorativeSvg: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 240" fill="none">
    <path d="m37 63 201-33 28 169-200 29Z" fill="#46649e"/>
    <path d="m159 18 166 35-31 160-166-34Z" fill="#ed704d"/>
    <g stroke="#30343b" stroke-width="2" stroke-linejoin="round">
      <path d="m68 44 166 23-20 143-166-23Z" fill="#f5e9ce"/>
      <path d="m80 60 141 20-15 112-141-20Z" stroke="#a5967d"/>
      <path d="m97 122 43-42 58 23-4 65-59 21-49-35Z" fill="#f5d767"/>
      <path d="m89 155 39-40 29 48 32-33 4 41-57 18Z" fill="#56897a"/>
      <circle cx="171" cy="105" r="11" fill="#ed704d"/>
      <path d="m217 123 98-18 17 99-97 19Z" fill="#fff4d9"/>
      <path d="m231 140 67-13m-64 28 58-11m-56 26 67-13m-64 27 47-9" stroke="#46649e"/>
      <path d="m29 30 65 7-5 30-65-7Z" fill="#f5d767"/>
      <path d="m39 43 42 5m-43 6 29 3"/>
      <path d="m273 31 9 2-17 74-9 13-2-16Z" fill="#527bb8"/>
      <path d="m254 104 11 3-9 13Z" fill="#e4c89b"/>
      <path d="m294 40 9 3-21 72-10 12 0-16Z" fill="#ed704d"/>
      <path d="m272 111 10 4-10 12Z" fill="#e4c89b"/>
      <path d="m29 199 36-4m-29 13 40-5m-31 14 26-3" stroke-width="3"/>
      <path d="m282 211 14-9 14 10-2 16-17 3-12-11Z" fill="#f5d767"/>
      <path d="m286 216 7 6 9-12"/>
    </g>
  </svg>`,
  tokens: {
    light: createTokens(['#e9dac2', '#f6f0e3', '#fff9ed', '#faedc9', '#292f38', '#625c4c', '#a39780', '#b63c25', '#96301c', '#f1d85f', '#36558c', '#dce4f2'], false, material, 'radial-gradient(1100px 620px at 88% -8%, #dbe6f5 0%, transparent 62%), radial-gradient(900px 520px at -12% 106%, #f2d8c6 0%, transparent 58%), linear-gradient(120deg, #ecdfc9, #e2cfb2)'),
    dark: createTokens(['#24211f', '#2f2a26', '#3a332d', '#292521', '#f4e9db', '#c0b2a4', '#655448', '#f2a181', '#ffc2a5', '#4b3028', '#a8bfee', '#293b57'], true, material, 'radial-gradient(1100px 620px at 88% -8%, #34415b 0%, transparent 62%), radial-gradient(900px 520px at -12% 106%, #4b322a 0%, transparent 58%), linear-gradient(120deg, #262220, #332a21)'),
  },
}
export default manifest
