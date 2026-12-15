import './skin.css'
import artworkUrl from './artwork.svg?url'
import sidebarArtworkUrl from './sidebar.svg?url'
import type { ThemeManifest } from '../contract'
import { createTokens, type Material } from '../palette'

const material: Material = {
  radius: '9px', body: '"Segoe UI", "Microsoft YaHei", "PingFang SC", sans-serif',
  heading: '"Bahnschrift", "Microsoft YaHei", "PingFang SC", sans-serif', border: 'dashed', blur: '0px',
  stroke: '1.7', duration: '180ms', density: '1.05',
  shadow: 'inset 0 0 0 4px #507c8b12, inset 0 0 0 5px #507c8b30, 4px 4px 0 #507c8b35',
  raised: 'inset 0 0 0 5px #507c8b30, 7px 7px 0 #507c8b40', control: '2px 2px 0 #507c8b45',
  pattern: 'repeating-linear-gradient(0deg, transparent 0 17px, #63899412 17px 18px), repeating-linear-gradient(90deg, transparent 0 17px, #63899412 17px 18px)',
}
const manifest: ThemeManifest = {
  artworkUrl,
  sidebarArtworkUrl,
  id: 'explorer-notebook', name: '手绘×科幻探索笔记', description: '蓝图方格、测量刻度、红褐档案章与奶油记录签',
  decoration: { kind: 'blueprint-archive', placement: 'corners' },
  decorativeSvg: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 240" fill="none">
    <g stroke="#507c8b" stroke-width="1.5" stroke-linejoin="round">
      <path d="m43 40 208 8-4 159-207-7Z" fill="#cfdfdc"/>
      <path d="m54 51 186 7-4 137-186-6Z"/>
      <path d="m75 54-4 136m29-135-4 136m29-135-4 136m29-135-4 136m29-135-4 136m29-135-4 136M53 78l185 6M52 103l185 6M51 128l185 6M50 153l185 6" opacity="0.28"/>
      <path d="m64 187 165-87-3 90Z" fill="#e8eddd"/>
      <path d="m102 177 110-57-1 59Z"/>
      <path d="m84 176 5 8m15-18 5 8m15-19 5 9m15-19 5 8m15-18 5 8m15-19 5 9m15-19 5 8"/>
      <circle cx="275" cy="81" r="40" fill="#eef0da"/>
      <circle cx="275" cy="81" r="32"/>
      <path d="M275 35v15m0 62v15m-46-46h15m62 0h15m-46-30 8 30-8 30-8-30Z"/>
      <path d="m275 51 8 30-8 30Z" fill="#b45e43"/>
      <path d="m275 51-8 30 8 30Z" fill="#e7d6a1"/>
      <path d="m211 152 120-6 4 65-120 6Z" fill="#f1edd7"/>
      <path d="m225 170 53-3m-52 17 80-4m-79 17 57-3"/>
      <path d="m280 157 38-2 1 20-38 2Z" stroke="#a5462f" stroke-width="2"/>
      <path d="m288 165 22-1" stroke="#a5462f"/>
      <path d="m31 216 132 0m-132-5v10m22-10v6m22-6v10m22-10v6m22-6v10m22-10v6m22-6v10"/>
      <path d="m58 31 57 2-1 19-57-2Z" fill="#d6b878" opacity="0.8" stroke="none"/>
    </g>
  </svg>`,
  tokens: {
    light: createTokens(['#b9cdcc', '#e3ece9', '#f1f4eb', '#d2e1df', '#284f5c', '#46616a', '#8caab0', '#a5462f', '#843521', '#e5c97d', '#315e70', '#cddfe3'], false, material, 'repeating-linear-gradient(0deg, transparent 0 39px, #456f7a20 39px 40px), repeating-linear-gradient(90deg, transparent 0 39px, #456f7a20 39px 40px), linear-gradient(120deg, #b9cdcc, #adc4c6)'),
    dark: createTokens(['#1d2d33', '#283c42', '#30494e', '#22343a', '#eef0da', '#bed0cd', '#5b7c84', '#f0b299', '#ffd0b8', '#50452f', '#e5cf88', '#41462d'], true, material, 'repeating-linear-gradient(0deg, transparent 0 39px, #94b9bf12 39px 40px), repeating-linear-gradient(90deg, transparent 0 39px, #94b9bf12 39px 40px), linear-gradient(120deg, #1d2d33, #23393f)'),
  },
}
export default manifest
