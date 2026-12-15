import './skin.css'
import type { ThemeManifest } from '../contract'
import { createTokens, type Material } from '../palette'

const material: Material = {
  radius: '12px', body: '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif',
  heading: '"Trebuchet MS", "Microsoft YaHei", "PingFang SC", sans-serif',
  border: 'solid', blur: '0px', stroke: '1.7', duration: '180ms', density: '1.05',
  shadow: 'inset 0 0 0 3px #8da39118, inset 0 0 0 4px #8da39150, 3px 4px 0 #40534418',
  raised: 'inset 0 0 0 3px #8da39118, inset 0 0 0 4px #8da39150, 0 14px 36px #263e3226',
  control: 'inset 0 0 0 1px #40534430, 2px 2px 0 #40534435',
  pattern: 'repeating-linear-gradient(0deg, transparent 0 23px, #718d7910 23px 24px), repeating-linear-gradient(90deg, transparent 0 23px, #718d7910 23px 24px)',
}
const manifest: ThemeManifest = {
  id: 'looseleaf', name: 'Looseleaf 活页纸', description: '薄荷桌面、暖白活页、铅笔双线与荧光黄标记，橘红行动贴纸',
  decoration: { kind: 'mint-looseleaf', placement: 'corners' },
  decorativeSvg: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 240" fill="none">
    <path d="M40 171Q18 69 111 43T315 97Q350 184 258 211T40 171Z" fill="#afd3bf" opacity="0.65"/>
    <g stroke="#496552" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
      <path d="m70 51 174 8-5 154-175-8Z" fill="#e9d8a9"/>
      <path d="m74 43 174 9-3 152-177-7Z" fill="#fffbee"/>
      <path d="m80 49 162 8-3 141-165-7Z" opacity="0.45"/>
      <path d="m99 60-3 121" stroke="#d99e8c"/>
      <path d="m108 78 119 5m-120 18 119 5m-120 18 119 5m-120 18 119 5m-120 18 119 5" stroke="#a9c3b0"/>
      <path d="m121 111 84 4" stroke="#edda57" stroke-width="14"/>
      <path d="m118 108 62 3m-63 22 85 4m-85 20 57 2"/>
      <path d="m64 69 20 1m-21 34 20 1m-21 34 20 1m-21 34 20 1" stroke-width="3"/>
      <path d="m272 73 12 4-36 113-13 14 0-19Z" fill="#d75e3a"/>
      <path d="m235 185 13 5-13 14Z" fill="#f1d8a2"/>
      <path d="m277 84-30 96m-10 19-2 5"/>
      <path d="m272 73 4-11q6-8 12 2l-4 13" fill="#e8b190"/>
      <path d="m269 24 13 8 15-1 1 15 9 12-12 9-6 14-13-7-15 1-1-15-9-12 12-10Z" fill="#f5e47d"/>
      <path d="m268 52 9 9 15-17"/>
      <path d="m131 36 57-4 2 18-57 5Z" fill="#d8bb7c" opacity="0.7" stroke="none"/>
      <path d="M201 40q-5-23-15-13-3 3 0 12l9 28q6 10 12 0l-8-26q-4-8-7-1l6 18"/>
      <path d="m37 212 39 0m-28-10v20m228-19 9-8m-5 19 13-2"/>
    </g>
  </svg>`,
  tokens: {
    light: { ...createTokens(['#cce4d7', '#fffcf3', '#fffef8', '#e2eddf', '#293e32', '#536752', '#9cab92', '#b44228', '#96331d', '#f5e47d', '#816025', '#f7edbc'], false, material, 'radial-gradient(circle at 2px 2px, #537a5b12 0.7px, transparent 0.9px) 0 0 / 6px 6px, linear-gradient(120deg, #cce4d7, #dfecdb)'), 'sidebar-selected': '#f5e47d' },
    dark: { ...createTokens(['#1b2c25', '#28382d', '#334536', '#223127', '#f5f1df', '#c4cfb9', '#6b8069', '#ffb193', '#ffc8ae', '#51482b', '#edda79', '#494527'], true, material, 'radial-gradient(circle at 2px 2px, #b3d4bd12 0.7px, transparent 0.9px) 0 0 / 6px 6px, linear-gradient(120deg, #1b2c25, #24372b)'), 'sidebar-selected': '#51482b' },
  },
}
export default manifest
