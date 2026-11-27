/**
 * 生成安卓图标与启动图。
 *
 * 为什么不用 @capacitor/assets：它依赖 sharp（要额外下载原生二进制），
 * 而项目里已经有 Playwright 的 Chromium —— 用「渲染 HTML 再截图」能按像素精确出图，
 * 还能直接用系统里的中文字体，不用另找字体文件。
 *
 * 用法：
 *   node scripts/gen-android-assets.mjs
 * 产物直接覆盖 android/app/src/main/res 下的图标与启动图。
 */

import { createRequire } from 'node:module'
import { mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * Playwright 是全局安装的（不在本项目 node_modules 里），ESM 的 import 不认 NODE_PATH，
 * 所以用 createRequire 走 CommonJS 解析，配合运行时设置 NODE_PATH 就能拿到。
 */
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')

const __dirname = dirname(fileURLToPath(import.meta.url))
const RES = join(__dirname, '..', 'android', 'app', 'src', 'main', 'res')

const FOREST_DARK = '#1d3a2c'
const FOREST_LIGHT = '#2f6b4f'
const GOLD_DARK = '#b08145'
const GOLD_LIGHT = '#e2d3ad'
const PAPER = '#f5f2ea'

/** 各密度的边长（mdpi 为基准，按 1.5/2/3/4 倍放大） */
const LAUNCHER = { mdpi: 48, hdpi: 72, xhdpi: 96, xxhdpi: 144, xxxhdpi: 192 }
/** 自适应图标前景画布：108dp */
const FOREGROUND = { mdpi: 108, hdpi: 162, xhdpi: 216, xxhdpi: 324, xxxhdpi: 432 }

const SPLASH_PORT = { mdpi: [320, 480], hdpi: [480, 800], xhdpi: [720, 1280], xxhdpi: [960, 1600], xxxhdpi: [1280, 1920] }

function baseCss(size) {
  const glyph = Math.round(size * 0.34)
  return `
    * { margin: 0; padding: 0; box-sizing: border-box; }
    html, body { width: ${size}px; height: ${size}px; background: transparent; }
    #art {
      width: ${size}px; height: ${size}px;
      display: grid; place-items: center;
      background: linear-gradient(145deg, ${FOREST_LIGHT}, ${FOREST_DARK});
    }
    .mark {
      width: 64%; height: 64%;
      border-radius: 27%;
      display: grid; place-items: center;
      background: linear-gradient(145deg, ${GOLD_LIGHT}, ${GOLD_DARK});
      box-shadow: inset 0 ${Math.max(1, Math.round(size * 0.006))}px 0 rgba(255, 255, 255, 0.55);
      color: ${FOREST_DARK};
      font-family: 'Microsoft YaHei', 'PingFang SC', sans-serif;
      font-weight: 700;
      font-size: ${glyph}px;
      line-height: 1;
      letter-spacing: 0;
    }
  `
}

/** 自适应图标前景：透明画布 + 安全区内（约 62%）的金色印面 */
function foregroundHtml(size) {
  const side = Math.round(size * 0.62)
  const glyph = Math.round(side * 0.5)
  return `<!doctype html><html><head><meta charset="utf-8"><style>
    * { margin: 0; padding: 0; box-sizing: border-box; }
    html, body { width: ${size}px; height: ${size}px; background: transparent; }
    #art { width: ${size}px; height: ${size}px; display: grid; place-items: center; background: transparent; }
    .mark {
      width: ${side}px; height: ${side}px;
      border-radius: ${Math.round(side * 0.27)}px;
      display: grid; place-items: center;
      background: linear-gradient(145deg, ${GOLD_LIGHT}, ${GOLD_DARK});
      color: ${FOREST_DARK};
      font-family: 'Microsoft YaHei', 'PingFang SC', sans-serif;
      font-weight: 700; font-size: ${glyph}px; line-height: 1;
    }
  </style></head><body><div id="art"><div class="mark">拾</div></div></body></html>`
}

function launcherHtml(size, round = false) {
  return `<!doctype html><html><head><meta charset="utf-8"><style>
    ${baseCss(size)}
    ${round ? `#art { border-radius: 50%; }` : `#art { border-radius: ${Math.round(size * 0.22)}px; }`}
  </style></head><body><div id="art"><div class="mark">拾</div></div></body></html>`
}

function splashHtml(w, h) {
  const side = Math.round(Math.min(w, h) * 0.28)
  const glyph = Math.round(side * 0.5)
  const title = Math.round(Math.min(w, h) * 0.062)
  const sub = Math.round(title * 0.5)
  return `<!doctype html><html><head><meta charset="utf-8"><style>
    * { margin: 0; padding: 0; box-sizing: border-box; }
    html, body { width: ${w}px; height: ${h}px; background: ${PAPER}; }
    #art {
      width: ${w}px; height: ${h}px;
      display: flex; flex-direction: column; align-items: center; justify-content: center;
      gap: ${Math.round(side * 0.22)}px;
      background: ${PAPER};
      font-family: 'Microsoft YaHei', 'PingFang SC', sans-serif;
    }
    .mark {
      width: ${side}px; height: ${side}px;
      border-radius: ${Math.round(side * 0.27)}px;
      display: grid; place-items: center;
      background: linear-gradient(145deg, ${GOLD_LIGHT}, ${GOLD_DARK});
      color: ${FOREST_DARK};
      font-weight: 700; font-size: ${glyph}px; line-height: 1;
      box-shadow: 0 ${Math.round(side * 0.03)}px ${Math.round(side * 0.08)}px rgba(29, 58, 44, 0.18);
    }
    .title { font-size: ${title}px; font-weight: 600; color: ${FOREST_DARK}; letter-spacing: ${Math.round(title * 0.06)}px; }
    .sub { font-size: ${sub}px; color: #6b756e; margin-top: ${-Math.round(side * 0.12)}px; }
  </style></head><body>
    <div id="art">
      <div class="mark">拾</div>
      <div class="title">拾穗</div>
      <div class="sub">个人信息管家</div>
    </div>
  </body></html>`
}

async function shot(browser, { html, w, h, out, opaque = true }) {
  const page = await browser.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 1 })
  await page.setContent(html, { waitUntil: 'load' })
  // 中文字体渲染需要一点点时间，等一帧再截
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => r(null))))
  mkdirSync(dirname(out), { recursive: true })
  await page.screenshot({ path: out, omitBackground: !opaque, clip: { x: 0, y: 0, width: w, height: h } })
  await page.close()
}

const browser = await chromium.launch()
let count = 0

// 1) 传统图标（含圆形）—— 桌面 Launcher 在非自适应环境下用这张
for (const [density, size] of Object.entries(LAUNCHER)) {
  const dir = join(RES, `mipmap-${density}`)
  await shot(browser, { html: launcherHtml(size), w: size, h: size, out: join(dir, 'ic_launcher.png') })
  await shot(browser, { html: launcherHtml(size, true), w: size, h: size, out: join(dir, 'ic_launcher_round.png') })
  count += 2
}

// 2) 自适应图标前景（透明底）
for (const [density, size] of Object.entries(FOREGROUND)) {
  await shot(browser, {
    html: foregroundHtml(size),
    w: size,
    h: size,
    out: join(RES, `mipmap-${density}`, 'ic_launcher_foreground.png'),
    opaque: false,
  })
  count += 1
}

// 3) 启动图：竖屏按各密度，横屏交换宽高
for (const [density, [w, h]] of Object.entries(SPLASH_PORT)) {
  await shot(browser, { html: splashHtml(w, h), w, h, out: join(RES, `drawable-port-${density}`, 'splash.png') })
  await shot(browser, { html: splashHtml(h, w), w: h, h: w, out: join(RES, `drawable-land-${density}`, 'splash.png') })
  count += 2
}
// 兜底 drawable/splash.png（部分低密度设备找不到 port/land 时会用）
await shot(browser, { html: splashHtml(480, 320), w: 480, h: 320, out: join(RES, 'drawable', 'splash.png') })
count += 1

await browser.close()
console.log(`generated ${count} assets into ${RES}`)
