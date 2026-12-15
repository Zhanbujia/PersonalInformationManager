import './skin.css'
import artworkUrl from './artwork.svg?url'
import sidebarArtworkUrl from './sidebar.svg?url'
import type { ThemeManifest } from '../contract'
import { createTokens, type Material } from '../palette'

const material: Material = {
  radius: '20px', body: '"Bahnschrift", "Microsoft YaHei", sans-serif',
  heading: '"Century Gothic", "Microsoft YaHei", sans-serif', border: 'solid', blur: '18px',
  stroke: '1.25', duration: '300ms', density: '1',
  shadow: 'inset 0 1px 0 #ffffff90, inset 0 0 0 1px #b8c1eb60, 0 8px 32px #526b9824', raised: 'inset 0 1px 0 #ffffff90, inset 0 0 0 1px #b8c1eb60, 0 22px 64px #526b9838',
  control: 'inset 0 1px 0 #ffffff60, 0 2px 8px #526b9818',
  pattern: 'linear-gradient(128deg, #b9e5ed18 0 24%, transparent 24% 70%, #d3b8ed18 70%), conic-gradient(from 130deg at 70% 30%, #e4d7f20c, #b9e5ed14, #ead4a314, #e8d9ed10, #e4d7f20c)',
}
const manifest: ThemeManifest = {
  artworkUrl,
  sidebarArtworkUrl,
  id: 'holographic-prism', name: '全息棱镜空间', description: '虹彩折射、磨砂玻璃与几何切面',
  decoration: { kind: 'prismatic', placement: 'background' },
  decorativeSvg: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 240" fill="none">
    <g stroke="currentColor" stroke-width="1.4" stroke-linejoin="round">
      <path d="M180 30 L276 178 L84 178 Z" fill="#b8c1eb" fill-opacity="0.65"/>
      <path d="M180 30 L181 141 L146 88 Z" fill="#eafdf1" fill-opacity="0.85"/>
      <path d="M180 30 L213 87 L181 141 Z" fill="#edbfcf" fill-opacity="0.8"/>
      <path d="M180 30 L181 141 L84 178 M181 141 L276 178 M180 30 L213 87 L181 141 L146 88 Z"/>
      <path d="M146 88 L84 178 L181 141 Z" fill="#a4d6e5" fill-opacity="0.65"/>
      <path d="M213 87 L276 178 L181 141 Z" fill="#edbfcf" fill-opacity="0.65"/>
      <path d="M84 178 L181 207 L276 178 M181 141 L181 207" opacity="0.5"/>
      <path d="M22 107 L141 107 M31 115 L137 115 M231 109 L335 72 M236 120 L344 103 M242 133 L340 139 M249 146 L328 171" opacity="0.55"/>
      <path d="M55 48 L62 62 L55 76 L48 62 Z M296 37 L300 47 L310 51 L300 55 L296 65 L292 55 L282 51 L292 47 Z"/>
      <circle cx="53" cy="184" r="9"/><circle cx="308" cy="202" r="4"/>
      <ellipse cx="181" cy="218" rx="93" ry="7" opacity="0.3"/>
    </g>
  </svg>`,
  tokens: {
    light: createTokens(['#f0f4fc', '#fafcff', '#ffffff', '#e6edf8', '#28364e', '#576682', '#bdcce3', '#475cab', '#34478c', '#e4e9fc', '#337a80', '#def3f0'], false, material, 'conic-gradient(from 40deg at 80% 20%, #e1f7f4, #efe3f6, #f9efd9, #e1f7f4)'),
    dark: createTokens(['#1b2234', '#262f46', '#323d56', '#20283c', '#eaf0ff', '#b6c4e2', '#4d5e80', '#bac8ff', '#d6dfff', '#354368', '#91dcd5', '#244a4b'], true, material, 'conic-gradient(from 40deg at 80% 20%, #203d43, #392b48, #393323, #203d43)'),
  },
}
export default manifest
