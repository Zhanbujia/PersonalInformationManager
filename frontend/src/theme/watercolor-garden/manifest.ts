import './skin.css'
import artworkUrl from './artwork.svg?url'
import sidebarArtworkUrl from './sidebar.svg?url'
import type { ThemeManifest } from '../contract'
import { createTokens, type Material } from '../palette'

const material: Material = {
  radius: '28px', body: '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif',
  heading: '"Optima", "Microsoft YaHei", "PingFang SC", sans-serif', border: 'solid', blur: '2px',
  stroke: '1.4', duration: '380ms', density: '1.12',
  shadow: '0 6px 28px #456b4920', raised: '0 18px 48px #456b4930', control: '0 2px 10px #456b4918',
  pattern: 'radial-gradient(ellipse at 0% 100%, #93ac7f20, transparent 48%), radial-gradient(ellipse at 100% 0%, #d3a4af18, transparent 42%), repeating-linear-gradient(12deg, transparent 0 3px, #8b967308 4px 5px)',
}
const manifest: ThemeManifest = {
  artworkUrl,
  sidebarArtworkUrl,
  id: 'watercolor-garden', name: '水彩幻想花园', description: '水彩晕染、植物叶脉与有机圆角',
  decoration: { kind: 'watercolor-botanical', placement: 'corners' },
  decorativeSvg: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 240" fill="none">
    <ellipse cx="178" cy="139" rx="132" ry="77" fill="#b9cc9b" opacity="0.25"/>
    <ellipse cx="148" cy="152" rx="115" ry="72" fill="#b9cc9b" opacity="0.16"/>
    <ellipse cx="252" cy="83" rx="57" ry="51" fill="#d3a4af" opacity="0.22"/>
    <ellipse cx="248" cy="88" rx="65" ry="55" fill="#d3a4af" opacity="0.12"/>
    <g fill="#93ac7f" fill-opacity="0.72">
      <path d="M168 192 Q77 182 75 117 Q132 115 168 192 Z"/>
      <path d="M165 163 Q174 82 225 66 Q240 125 165 163 Z"/>
      <path d="M147 127 Q86 121 101 65 Q148 71 147 127 Z"/>
      <path d="M201 196 Q245 121 294 144 Q285 193 201 196 Z"/>
      <path d="M219 165 Q214 103 260 88 Q275 136 219 165 Z"/>
    </g>
    <g stroke="currentColor" stroke-width="1.8" stroke-linecap="round" opacity="0.7">
      <path d="M175 216 Q168 171 149 127 Q132 88 122 58 M169 191 Q121 159 90 132 M164 164 Q198 121 218 79 M196 214 Q225 167 253 108 M208 188 Q253 164 280 155"/>
      <path d="M132 91 L133 109 L118 101 M119 151 L135 154 L130 141 M198 109 L199 126 L211 120 M240 129 L239 145 L251 139"/>
    </g>
    <g fill="#d3a4af" opacity="0.8">
      <ellipse cx="70" cy="75" rx="12" ry="18" transform="rotate(-25 70 75)"/>
      <ellipse cx="85" cy="64" rx="17" ry="11"/>
      <ellipse cx="91" cy="83" rx="12" ry="17" transform="rotate(35 91 83)"/>
      <ellipse cx="73" cy="92" rx="16" ry="10"/>
      <circle cx="79" cy="79" r="7" fill-opacity="0.8"/>
      <circle cx="278" cy="56" r="6"/><circle cx="300" cy="91" r="3"/><circle cx="56" cy="169" r="4"/>
    </g>
  </svg>`,
  tokens: {
    light: createTokens(['#e3e8d7', '#fcfaf1', '#fffdf6', '#edf0df', '#344e3c', '#55694e', '#b8c9aa', '#466b45', '#345334', '#dce7b9', '#865365', '#f0dfe3'], false, material, 'radial-gradient(ellipse at bottom left, #d4e9cf, transparent 60%), linear-gradient(120deg, #f2f6ed, #fff8ec)'),
    dark: createTokens(['#1c2922', '#26352b', '#314336', '#213026', '#e6f2df', '#b3c9ac', '#4c6550', '#a8d497', '#c0e6b1', '#354c31', '#e8bda0', '#48392b'], true, material, 'radial-gradient(ellipse at bottom left, #304c34, transparent 65%), linear-gradient(120deg, #1c2922, #292b20)'),
  },
}
export default manifest
