import './skin.css'
import artworkUrl from './artwork.svg?url'
import sidebarArtworkUrl from './sidebar.svg?url'
import type { ThemeManifest } from '../contract'
import { createTokens, type Material } from '../palette'

const material: Material = {
  radius: '4px', body: '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif',
  heading: '"Bahnschrift", "Microsoft YaHei", sans-serif', border: 'solid', blur: '0px',
  stroke: '1.3', duration: '120ms', density: '1.05',
  shadow: 'inset 0 0 0 4px #13243a18, inset 0 0 0 5px #6b8bab45, 0 8px 24px #050c1626', raised: 'inset 0 0 0 5px #6b8bab45, 0 16px 40px #050c1640', control: 'inset 0 0 0 1px #6b8bab55',
  pattern: 'radial-gradient(circle at 12% 24%, #9fbad54a 0 0.7px, transparent 1.2px) 0 0 / 151px 143px, radial-gradient(circle at 72% 63%, #9fbad538 0 0.7px, transparent 1px) 0 0 / 193px 181px',
}
const manifest: ThemeManifest = {
  artworkUrl,
  sidebarArtworkUrl,
  id: 'space-terminal', name: '太空探索终端', description: '轨道星图、精密刻度与紧凑控制台',
  decoration: { kind: 'orbital', placement: 'background' },
  decorativeSvg: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 240" fill="none">
    <g stroke="currentColor" stroke-width="1.3">
      <circle cx="188" cy="116" r="55" fill="#be8b64"/>
      <path d="M153 76Q232 91 222 143T168 163Q211 158 210 119T153 76Z" fill="#ead0a8" opacity="0.32" stroke="none"/>
      <path d="m269 48 21 5-5 22-21-5Z" fill="#c9d5df"/>
      <path d="m239 39 23 5-5 24-23-5Zm54 12 24 5-5 24-24-5Z" fill="#355a7c"/>
      <path d="m247 41-5 24m59-12-5 24m-61-26 23 5m33 7 23 5"/>
      <ellipse cx="188" cy="116" rx="125" ry="28" transform="rotate(-23 188 116)"/>
      <ellipse cx="188" cy="116" rx="88" ry="79" transform="rotate(-23 188 116)" opacity="0.25"/>
      <path d="M149 79 Q176 89 180 106 Q199 102 214 119 L206 140 L180 151 L164 135 L145 130 M197 63 L199 82 L216 94 L236 95" opacity="0.6"/>
      <path d="M29 55 L29 31 L63 31 M297 31 L331 31 L331 55 M29 185 L29 209 L63 209 M297 209 L331 209 L331 185"/>
      <path d="M45 99 L45 137 M40 109 L50 109 M40 127 L50 127 M270 188 L307 188 M280 183 L280 193 M298 183 L298 193"/>
      <circle cx="296" cy="70" r="9" fill="currentColor" fill-opacity="0.2"/>
      <circle cx="90" cy="159" r="5" fill="currentColor"/>
      <path d="M87 61 L95 61 M91 57 L91 65 M267 152 L275 152 M271 148 L271 156 M126 199 L132 199 M129 196 L129 202"/>
    </g>
    <g fill="currentColor"><circle cx="67" cy="87" r="1.5"/><circle cx="245" cy="46" r="2"/><circle cx="310" cy="139" r="1.5"/><circle cx="229" cy="194" r="2"/></g>
  </svg>`,
  tokens: {
    light: createTokens(['#edf3f7', '#f9fdff', '#ffffff', '#e0eaf0', '#203448', '#506779', '#adc4d2', '#86531d', '#684014', '#f4ead6', '#275e83', '#d7edf2'], false, material, 'radial-gradient(ellipse at top right, #d4e8f1, #edf3f7 65%)'),
    dark: createTokens(['#0b1729', '#111f34', '#162942', '#1c314c', '#dbe7f6', '#a4b8cf', '#496480', '#e9ac5b', '#f1bc7e', '#3a3540', '#a6c9e8', '#243f5b'], true, material, 'radial-gradient(ellipse at top right, #203d54, #101d2b 65%)'),
  },
}
export default manifest
