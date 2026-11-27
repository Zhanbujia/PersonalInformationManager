# 拾穗 · Android APP 实施方案 v2

> 目标：把「拾穗 · 个人信息管家」Web 应用，做成**可安装的安卓 APP**；服务器通过 **Cloudflare Tunnel** 暴露成 HTTPS 域名；**本期不提交审核，但所有产物与材料按上架标准准备**。
> v2 相对 v1 的变化：隧道方案落定（Cloudflare Tunnel）、技术底线抬到上架级（Capacitor 8 + JDK 21 + targetSdk 36 + AAB）、包名去掉公司名、去掉明文 HTTP 相关配置。
> 状态：**待实施**（P0–P6 实施，P5.5 备料，P7 可选）。

---

## 0. 一页结论

| 项 | 结论 |
|---|---|
| 壳方案 | **Capacitor 8.5.3**（系统 WebView + 原生插件），前端零重写 |
| 服务器入口 | **Cloudflare Tunnel**：`https://pim.<你的域名>` → 本机 `api:8000`，自动 HTTPS、不开公网端口、免备案 |
| 上架 | 本期 **只备料、不提交**；产物同时出 **APK** 与 **AAB** |
| 技术底线 | **targetSdk 36 / compileSdk 36**、JDK **21**、AGP/Gradle 用 Capacitor 8 模板自带版本 |
| App 内协议 | `androidScheme: https`（APP 自身是 `https://localhost`），API 也是 HTTPS → **无混合内容、无需明文放行** |
| 包名 | 默认 **`com.shisui.app`**（签名前可改，见 §14） |
| 必须提前解决的 4 件事 | ① API 地址不能是相对 `/api`；② CORS 要放行 `https://localhost`；③ WebView 下载/PDF 会失效；④ Cloudflare 免费版**请求体上限 100MB**，上传上限要降到 90MB |
| 本机构建可行性 | ✅ JDK 21 从清华镜像取；SDK 从 dl.google.com 取；Gradle 走腾讯镜像；⚠️ **github.com 命令行不可达 → cloudflared 需你手动下载** |
| 工作量 | 约 6 人日（含备料） |

---

## 1. 目标与验收标准

### 1.1 功能目标（与 Web 版等价）

| 模块 | 手机上必须可用 |
|---|---|
| 登录 / 注册 | 首次填「服务器地址」（`https://pim.xxx.com`）→ 测试连接 → 登录；重启免登录 |
| 今日 / 记一笔 / 收件箱 / 待办 / 回顾 | 完整可用 |
| 资料库 | 分类层、网格、上传（≤90MB）、**下载到手机**、文本/Markdown 预览、PDF 交给系统打开 |
| 问一句 | **SSE 流式**逐字输出、引用角标、附件、历史会话，经 Cloudflare 不掉线 |
| 通用 | 返回键层级、深色模式、刘海屏安全区、横竖屏 |

### 1.2 安装与运行验收

1. `adb install app-release.apk` 或手机点开 APK 安装成功，图标名「拾穗」。
2. 冷启动到「今日」≤ 3 秒（4G / Wi-Fi）。
3. 断网或域名不通时：中文提示「连不上服务器」，不白屏不闪退。
4. 连续 10 分钟使用无闪退；后台切回不重新登录。
5. APK ≤ 15MB；AAB ≤ 12MB。

### 1.3 上架准备验收（不提交）

`bundleRelease` 产出 `.aab`、`apksigner verify` 通过、图标/截图/描述/隐私政策 URL/数据安全表单要点/权限清单全部就位（清单见 §10）。

### 1.4 非目标

本期**不提交**任何商店审核；不做纯离线、推送、桌面小组件（§13.4）。

---

## 2. 现状盘点

### 2.1 前端事实（决定改造点）

| 事实 | 位置 | 影响 |
|---|---|---|
| Vue 3.5 + Vite 5 + Element Plus + Pinia | `frontend/` | WebView 可运行 |
| `createWebHistory`（非 hash） | `src/router/index.ts` | WebView 刷新需验证 SPA 回退 |
| `BASE = VITE_API_BASE ?? '/api'` | `src/api/client.ts`、`src/api/sse.ts` | **相对路径在 APP 里必失效** |
| SSE 用 `fetch + getReader` | `src/api/sse.ts` | WebView 支持；**禁止启用 CapacitorHttp** |
| 下载 = `blob + a.click()` | `client.ts:100` | **WebView 静默失败** |
| PDF 预览 = `<iframe src=blob:>` | `Library.vue` | **WebView 不渲染 PDF** |
| 剪贴板 `navigator.clipboard` | `Ask.vue` | `https://localhost` 是安全上下文，可用 |
| 上传上限 100MB | 后端 `MAX_UPLOAD_MB` | **Cloudflare 免费版限 100MB → 改 90MB** |
| 移动端适配已完成 | 上一版 | APP 内直接是手机布局 |

### 2.2 后端事实

- FastAPI + PostgreSQL 16 + pgvector，40 接口，前缀 `/api`；JWT Bearer，无 Cookie（对 APP 友好）。
- CORS 默认只放行 `localhost:5173/6173`，需加 `https://localhost`。
- SSE `/api/ask/stream`；nginx 已配 `proxy_buffering off`。
- 上传上限 100MB、文本抽取上限 20 万字符；Worker 独立进程。

### 2.3 部署事实

`docker-compose.yml`：`db` / `migrate` / `api:8000` / `worker` / `web:8080`。APP 只需要 **api** 可达（前端资源打包进 APK）。

### 2.4 本机构建环境实测（2026-10-27，v2 更新）

| 依赖 | 状态 | 落地方式 |
|---|---|---|
| Node | ✅ 22.22.2 | Capacitor 8 要求 Node ≥ 22 ✓ |
| JDK 17 | ✅ 已有 | **不够用**（Cap 8 要 21） |
| **JDK 21** | ❌ 未装 | 清华镜像 `OpenJDK21U-jdk_x64_windows_hotspot_21.0.12.1_1.zip`（实测 200） |
| Android SDK | ❌ 未装 | cmdline-tools 从 `dl.google.com` 取（实测 200） |
| Gradle | ❌ 未装 | wrapper，发行包走腾讯镜像（8.14.3 实测 200） |
| SDK 平台 36 / 35 | ✅ 仓库里有 | `platform-36*`、`build-tools_r35*` 均在索引中 |
| `maven.google.com` | ❌ 不通 | 改用 `https://dl.google.com/dl/android/maven2` |
| `services.gradle.org` | ❌ 不通 | 腾讯/阿里云镜像 |
| `api.adoptium.net` | ❌ 不通 | 用清华镜像 |
| **`github.com`** | ❌ 不通 | **cloudflared 无法命令行下载 → 需你手动装（§9.1）** |
| npm / `repo1.maven.org` / `dl.google.com` | ✅ | 正常 |
| 磁盘 | 240GB 可用 | 够（SDK ≈3GB，Gradle 缓存 ≈1GB） |

---

## 3. 方案选型与版本策略

### 3.1 壳方案对比（结论：Capacitor）

| 方案 | 结论 | 理由 |
|---|---|---|
| **Capacitor 8 包壳** | ✅ | 复用 100% 前端；出真 APK/AAB；插件补下载/分享/返回键；上架材料齐全 |
| TWA | ❌ | 需 HTTPS + Digital Asset Links + 依赖 Chrome，离线白屏 |
| RN / Flutter 重写 | ❌ | 6743 行前端重做，工作量 3–5 倍，双份 UI 长期不同步 |
| 纯 PWA | ❌ | 不是 APK，你要的是能安装的应用 |

### 3.2 为什么从 Capacitor 6 改成 8

v1 锁 Cap 6 是为了迁就现有 JDK 17。但你说「要做好上架准备」，而上架（以及 2026 年商店的硬性要求）意味着 **targetSdk ≥ 35**，Cap 6 的模板只到 34：

| 项 | Cap 6（v1） | Cap 8（v2，采用） |
|---|---|---|
| JDK | 17 | **21**（另装，不动系统默认） |
| AGP / Gradle | 8.2.1 | 以模板为准（约 8.13 / 8.14.3） |
| compileSdk / targetSdk | 34 / 34 | **36 / 36** |
| 上架可行性 | 需再升级返工 | 一步到位 |

代价：多装一个 JDK 21（约 190MB），构建时显式指定 `JAVA_HOME`。

### 3.3 包名

默认 **`com.shisui.app`**。不绑公司名（工作区目录名不是你的域名）。签名上架前可改，候选见 §14。

---

## 4. 目标架构

```
┌────────────────────── Android 手机 ──────────────────────┐
│ 拾穗 APK / AAB                                            │
│  ┌─────────────────────────────────────────────────────┐ │
│  │ MainActivity + Capacitor Bridge                      │ │
│  │  └─ WebView  https://localhost  ← APK 内 dist/        │ │
│  │      ├─ Vue SPA（8 页面 / 7 store）                   │ │
│  │      └─ 原生桥：Filesystem / Share / App / StatusBar  │ │
│  └─────────────────────────────────────────────────────┘ │
└──────────────────────────┬───────────────────────────────┘
                           │ HTTPS（Cloudflare 边缘证书）
                           │ Authorization: Bearer <JWT>
┌──────────────────────────▼───────────────────────────────┐
│ Cloudflare（DNS + 边缘 TLS + Tunnel）                     │
│   pim.example.com ──┐                                     │
└─────────────────────┼─────────────────────────────────────┘
                      │ cloudflared（出站长连接，无需公网 IP）
┌─────────────────────▼─────────────────────────────────────┐
│ 本机 / NAS（docker compose）                               │
│   api:8000 ── PostgreSQL16 + pgvector ── worker            │
└───────────────────────────────────────────────────────────┘
```

要点：
- 家里**不需要公网 IP、不用在路由器开端口**，cloudflared 主动外连。
- 手机只认 HTTPS 域名，**明文 HTTP 相关配置全部不需要**。
- 前端资源在 APK 内，断网也能打开骨架（数据要靠服务器）。

---

## 5. 关键技术问题与对策（13 条）

### 5.1 API 地址必须运行时可配

- **问题**：`BASE = '/api'` 在 APP 里指向 `https://localhost/api` → 全挂。
- **对策**：新增 `src/api/endpoint.ts`：
  ```ts
  const KEY = 'pim.apiBase'
  const fromEnv = (import.meta.env.VITE_API_BASE ?? '/api').replace(/\/$/, '')

  export function getApiBase() {
    return (localStorage.getItem(KEY) || fromEnv).replace(/\/$/, '')
  }
  export function setApiBase(v: string | null) {
    v ? localStorage.setItem(KEY, v.replace(/\/$/, '')) : localStorage.removeItem(KEY)
  }
  /** 用户可能只填 pim.example.com，补全成 https://pim.example.com/api */
  export function normalizeApiBase(input: string): string {
    let s = input.trim().replace(/\/$/, '')
    if (!/^https?:\/\//i.test(s)) s = `https://${s}`
    if (!/\/api$/.test(s)) s = `${s}/api`
    return s
  }
  export const isNative = () => !!(window as any).Capacitor?.isNativePlatform?.()
  ```
- `client.ts` / `sse.ts` 的 `BASE` 改为调用 `getApiBase()`（两处）。
- 登录页在原生环境多一个「服务器地址」输入框 + 「测试连接」（打 `/health`）。

### 5.2 CORS 白名单

- **问题**：APP Origin 是 `https://localhost`（Capacitor 8 默认 `https` scheme），不在后端白名单 → 全被拦。
- **对策**：`config.py` 默认值加 `https://localhost`、`capacitor://localhost`；生产在 `.env` 的 `CORS_ORIGINS` 显式声明。

### 5.3 走 HTTPS 后的简化

- 因为 API 就是 HTTPS 域名，**不需要** `usesCleartextTraffic`、不需要 `network_security_config`、不会触发混合内容。
- 唯一例外：局域网调试直连 `http://192.168.x.x:8000` 时，用 **debug 专用 manifest overlay**（`app/src/debug/AndroidManifest.xml`）单独开明文，release 包保持干净——上架审核最忌讳多余权限/明文。

### 5.4 SSE 经 Cloudflare 的两个坑

| 坑 | 现象 | 对策 |
|---|---|---|
| 边缘缓冲 | 答案攒着不吐、最后一次性出现 | 后端 SSE 响应加 `Cache-Control: no-cache, no-transform`、`X-Accel-Buffering: no`；nginx 已 `proxy_buffering off` |
| 100 秒无数据超时（524） | 长思考时连接被断 | 后端每 15 秒发 `: ping` 注释行心跳；前端按 `data:` 前缀解析，注释行天然被忽略，不用改 |

**验收**：连续问 3 个问题都能逐字输出；一个 >120 秒的长回答不出现 524。

### 5.5 上传上限要降到 90MB

- **问题**：**Cloudflare 免费版单次请求体上限 100MB**，项目现在正好 100MB，稍大就卡边界，会在边缘被拒（413，前端只看到网络错误）。
- **对策**：`MAX_UPLOAD_MB=90`，前端提示同步；错误信息写明「单文件最大 90MB」。更大需求走分片或升级套餐（P7）。

### 5.6 文件下载（WebView 不支持 blob 下载）

`src/native/download.ts`：原生环境用 Filesystem 写 `Documents/拾穗/` 再 `Share` 唤起「用其他应用打开」；Web 版保留 `a.click()`。不需要存储权限（Android 10+ 走 MediaStore）。

### 5.7 PDF / HTML / Office 预览

- PDF：WebView 无插件 → **降级卡片**「不支持应用内预览 → 下载 / 用其他应用打开」；内置 pdf.js 列为 P7。
- HTML：iframe 可渲染，保留。
- Office：原本就「下载查看」，文案改成「下载后用 WPS / Office 打开」。

### 5.8 文件选择与图片

`<input type=file>` 由 `onShowFileChooser` 接管，默认可用系统选择器，**无需存储权限**；`accept="image/*"` 会带相册/相机入口；直调相机留 P7。

### 5.9 登录态与服务器地址

token 与地址都存 `localStorage`；抽屉底部加「服务器：pim.xxx.com」+「切换服务器」；登出只清 token，保留地址。

### 5.10 返回键

```ts
App.addListener('backButton', ({ canGoBack }) => {
  if (canGoBack) history.back()
  else App.exitApp()
})
```
弹层/抽屉/预览打开时优先关闭（与现有 `Escape` 逻辑共用状态）。

### 5.11 路由刷新与深链

冷启动固定 `/` → `/today`。风险：WebView 内刷新 `/library` 需回退 `index.html`，**P2 必须实测**；不回退则改 `createWebHashHistory`（Web 版同步）。

### 5.12 状态栏 / 安全区 / 主题

`@capacitor/status-bar` 跟随 `data-theme`；底部标签栏已用 `env(safe-area-inset-bottom)`。验收：刘海屏不遮挡、深色下图标变色。

### 5.13 版本与升级

`versionName=0.2.0`、`versionCode` 手动递增；侧载升级需签名一致；自动更新检查留 P7。

---

## 6. 目录结构与改动清单

```
personal-memory/
├── frontend/
│   ├── capacitor.config.ts              # 新增
│   ├── android/                         # 新增（cap add 生成）
│   │   ├── app/src/main/AndroidManifest.xml
│   │   ├── app/src/debug/AndroidManifest.xml        # 新增：仅 debug 允许明文
│   │   ├── app/src/main/res/{mipmap-*,drawable,values}/
│   │   ├── build.gradle / variables.gradle
│   │   ├── gradle/wrapper/gradle-wrapper.properties  # 指向腾讯镜像
│   │   └── keystore/                    # 不入库
│   ├── src/api/endpoint.ts              # 新增
│   ├── src/native/download.ts           # 新增
│   ├── src/native/back.ts               # 新增
│   ├── src/api/client.ts                # 改（BASE / 下载分流）
│   ├── src/api/sse.ts                   # 改（BASE）
│   ├── src/views/Login.vue              # 改（服务器地址 + 测试连接）
│   ├── src/views/Library.vue            # 改（PDF 降级卡）
│   ├── src/App.vue                      # 改（抽屉加服务器/版本）
│   └── package.json                     # 改（依赖 + 脚本）
├── backend/
│   ├── app/config.py                    # 改（CORS + MAX_UPLOAD_MB=90）
│   └── app/api/ask.py                   # 改（SSE 心跳 + no-transform 头）
├── deploy/cloudflare/                   # 新增（cloudflared config.yml 模板 + 说明）
├── docs/android/
│   ├── 01-安卓APP实施方案.md             # 本文件
│   ├── 02-Cloudflare隧道配置.md          # 新增（P2 产出）
│   ├── 03-安装与升级说明.md              # 新增（P5 产出）
│   └── 04-上架准备清单.md                # 新增（P5.5 产出）
└── .gitignore                           # 改（android 构建产物、keystore）
```

入库：`frontend/android/` 入库（可复现）；`build/`、`.gradle/`、`local.properties`、`keystore/`、`*.jks` 不入库。

---

## 7. 分阶段实施计划

### P0 构建环境（0.5 天）✅ 已完成 2026-10-27

| # | 任务 | 要点 |
|---|---|---|
| 0.1 | 装 JDK 21 | 清华镜像 `Adoptium/21/jdk/x64/windows/OpenJDK21U-jdk_x64_windows_hotspot_21.0.12.1_1.zip` → `D:\jdk21`，**不动系统默认 JDK 17** |
| 0.2 | 装 Android cmdline-tools | 用 `commandlinetools-win-13114758_latest.zip`（旧的 `11076708` 经代理返回 502）→ `D:\android-sdk\cmdline-tools\latest` |
| 0.3 | 装 SDK 包 | `platform-tools 37.0.1`、`platforms;android-36`、`build-tools;36.0.0` 均装好 |
| 0.4 | 环境变量 | 构建时 `JAVA_HOME=D:\jdk21`、`ANDROID_HOME=D:\android-sdk` |
| 0.5 | Gradle 镜像 | `distributionUrl` → `https://mirrors.cloud.tencent.com/gradle/gradle-8.14.3-all.zip` ✅ |
| 0.6 | Maven 镜像 | **实测无需改**：Gradle 的 `google()` 本身就解析到 `https://dl.google.com/dl/android/maven2`，第一次构建直接通过 |

**实测验收**：`java -version` → 21.0.12.1；`sdkmanager --list_installed` 三个包；`gradlew assembleDebug` BUILD SUCCESSFUL（3m59s，含首次下载 Gradle 与依赖）。

### P1 壳工程（0.5 天）✅ 已完成 2026-10-27

| # | 任务 | 结果 |
|---|---|---|
| 1.1 | 装 `@capacitor/cli|core|android@8` | 8.5.3 |
| 1.2 | 写 `capacitor.config.ts` | `com.shisui.app` / 拾穗 / `webDir: dist` |
| 1.3 | `cap add android` | 生成 `frontend/android/`，模板默认 compileSdk/targetSdk 均为 **36**（符合上架底线，无需改） |
| 1.4 | `assembleDebug` | **BUILD SUCCESSFUL**；`app-debug.apk` **4.5MB** |

**产物核对**（`aapt2 dump badging`）：`package=com.shisui.app`、`versionName=1.0`、`minSdk=24`、`targetSdk=36`、`label=拾穗`、权限仅 `INTERNET`。

### P2 打通服务器（1 天，含隧道）✅ 已完成并真机验证 2026-10-27

| # | 任务 | 状态 |
|---|---|---|
| 2.1 | `endpoint.ts`（运行时基址 + 归一化）+ `client.ts`/`sse.ts` 改造 + 登录页服务器地址与「测试连接」 | ✅ |
| 2.2 | 后端 CORS 放行 `https://localhost`；`MAX_UPLOAD_MB=90` | ✅ 预检返回 `access-control-allow-origin: https://localhost` |
| 2.3 | Cloudflare quick tunnel 跑通 | ✅ `cloudflared 2026.10.4` → `https://rating-trim-moment-sleeping.trycloudflare.com` |
| 2.4 | 填进 APP 登录 → 看今日数据 | ✅ 真机：`连接正常（2730 ms）`，登录后显示 38 文件 / 42 记录 / 2 待办 |
| 2.5 | named tunnel + 自有域名 | ⏳ 需域名（quick tunnel 每次重启换地址） |
| 2.6 | history 路由刷新、SSE 流式、上传 50MB | SSE ✅ 真机验证（见下）；上传待测 |

实测细节（Honor Magic V6 / Android 16）：

- 隧道健康检查：`GET /api/health` → `{"status":"ok","db":true,"version":"0.1.0"}`
- 登录 → 今日页数据与网页版一致
- 资料库 2 列网格正常加载真实文件（PDF/MD，含大小与时间）
- **问一句流式**：发送后先显示「正在检索你的记录…」+「停止」按钮，数秒后逐段输出完整回答，末尾 `输入 3394 / 输出 389 tokens` —— 说明 SSE 没被 Cloudflare 缓冲
- **返回键**：问一句 → 资料库，未退出应用

顺带完成的加固：
- 所有 `fetch` 都包了一层网络错误转换 —— 连不上时提示「连不上服务器，请检查服务器地址或网络」，而不是 WebView 里那句英文 `Failed to fetch`。
- SSE 加**心跳**：`app/infra/sse.py` 的 `with_heartbeat()` 在 15 秒无输出时插入 `: ping`，防止 Cloudflare 边缘把「100 秒无数据」的连接掐掉（524）。已用假数据单测：`event a → ping → ping → event b`。

### P3 原生能力（1.5 天）✅ 代码已完成 2026-10-27（待真机验证）

| # | 任务 | 说明 |
|---|---|---|
| 3.1 | 装插件 | `filesystem 8.1.5` / `share 8.0.3` / `app 8.1.2` / `status-bar 8.0.4` |
| 3.2 | 下载 | `src/native/download.ts`：Filesystem 写 `Documents/拾穗/` + Share 唤起「打开方式」 |
| 3.3 | PDF 降级 | `Library.vue` 新增 `pdf-native` 分支：不再塞 iframe（必白屏），改为「下载到手机」卡片 |
| 3.4 | 返回键 | `src/native/back.ts`：先关浮层（抽屉/命令面板/导入状态）→ 回上一页 → 退出 |
| 3.5 | 状态栏 | `src/native/system.ts`：跟随 `data-theme`；`setBackgroundColor` 在 edge-to-edge 下失败会静默忽略 |
| 3.6 | 文件选择器 | 依赖 Capacitor 默认实现，待真机确认 |

**产物**：`app-debug.apk` **7.7MB**（含 4 个插件），权限仍只有 `INTERNET`。

### P4 图标与启动图（0.5 天）

512 主图标 + 自适应图标、启动图（浅/深）、应用名、Play 用 512 图标与 1024×500 功能图形。

### P5 签名与双产物（0.5 天）✅ 已完成 2026-10-27

| # | 任务 | 结果 |
|---|---|---|
| 5.1 | 生成 keystore | `frontend/android/keystore/shisui.jks`（RSA 2048，有效期 30 年），别名为 `shisui` |
| 5.2 | 签名配置 | `android/keystore.properties`（不入库）+ `app/build.gradle` 的 `signingConfigs.release`；没有该文件时自动跳过签名，CI 跑 debug 不会报错 |
| 5.3 | 双产物 | `app-release.apk` **4.1MB**、`app-release.aab` **3.9MB** |
| 5.4 | 校验 | `apksigner verify` 通过：`CN=Shisui, OU=Personal, O=Shisui, L=Shanghai, ST=Shanghai, C=CN`，SHA-256 `255c0997…f697` |

版本号：`versionCode=2`、`versionName=0.2.0`。

> ⚠️ **keystore 与 keystore.properties 必须异地备份**：丢失后无法覆盖升级（只能换包名重新上架）。这两个文件已被 `.gitignore` 排除。

### P5.5 上架备料（0.5 天，不提交）

`04-上架准备清单.md`、隐私政策文案与托管、数据安全表单要点、6 张截图、权限说明、国内商店材料清单（只列不办）。

### P6 联调验收（1 天）

§11 的 28 条用例逐条过，记录结果，问题修完重出包。

---

## 8. 关键配置与代码骨架

### 8.1 `frontend/capacitor.config.ts`

```ts
import type { CapacitorConfig } from '@capacitor/cli'

const config: CapacitorConfig = {
  appId: 'com.shisui.app',      // 见 §14，签名前可改
  appName: '拾穗',
  webDir: 'dist',
  // 不写 server 段：Capacitor 8 默认 androidScheme 就是 https → https://localhost
  android: { backgroundColor: '#f5f2ea' },
  plugins: {
    // 切勿开启 CapacitorHttp：会劫持 fetch，SSE 流式失效
    StatusBar: { style: 'DARK', backgroundColor: '#f5f2ea' },
  },
}
export default config
```

### 8.2 构建脚本

```json
{
  "scripts": {
    "build:app": "vite build && cap sync android",
    "android:debug": "npm run build:app && cd android && gradlew.bat assembleDebug",
    "android:release": "npm run build:app && cd android && gradlew.bat assembleRelease bundleRelease"
  }
}
```

### 8.3 `app/src/debug/AndroidManifest.xml`（仅调试允许明文）

```xml
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
  <application android:usesCleartextTraffic="true" />
</manifest>
```

### 8.4 后端 SSE 头与心跳（`app/api/ask.py`）

```python
headers = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",     # nginx / Cloudflare 不缓冲
    "Connection": "keep-alive",
}
# 生成器里每 15 秒 yield ": ping\n\n"，避免边缘 100 秒空闲超时
```

### 8.5 后端 CORS 与上传上限

```python
cors_origins: list[str] = Field(default_factory=lambda: [
    "http://localhost:5173",
    "http://localhost:6173",
    "https://localhost",        # Android 壳（androidScheme=https）
    "capacitor://localhost",    # 预留 iOS
])
max_upload_mb: int = 90          # Cloudflare 免费版请求体上限 100MB
```

### 8.6 Gradle 仓库（替换不可达源）

```gradle
buildscript { repositories {
  maven { url 'https://dl.google.com/dl/android/maven2' }
  mavenCentral()
} }
allprojects { repositories {
  maven { url 'https://dl.google.com/dl/android/maven2' }
  mavenCentral()
} }
```

---

## 9. Cloudflare Tunnel 实施细节

### 9.1 安装 cloudflared（**需你手动完成**）

本机命令行访问 `github.com` 被拦，官方发布包下不来。三种方式任选：

1. 浏览器打开 `https://github.com/cloudflare/cloudflared/releases/latest`，下载 `cloudflared-windows-amd64.exe`，放到 `D:\tools\cloudflared\`（浏览器通常能通，命令行不通）。
2. `winget install --id Cloudflare.cloudflared`（winget 内部也从 GitHub 拉，可能同样失败）。
3. 都不行则改用备选：云主机 + `frp`（需 ICP 备案域名），另写一篇。

**验收**：`cloudflared --version` 打印版本号。

### 9.2 两个阶段的隧道

**① Quick tunnel（免账号、免域名，P2 联调用）**

```bat
cloudflared tunnel --url http://localhost:8000
:: 输出形如 https://random-words-1234.trycloudflare.com
```

优点：立刻可用，用来验证「手机 4G 能连、SSE 不断、上传正常」。
缺点：**URL 每次重启都变**，不能自定义，不能长期用。

**② Named tunnel（正式，需托管在 Cloudflare 的域名）**

```bat
cloudflared tunnel login                      :: 浏览器授权，选域名
cloudflared tunnel create pim                 :: 生成 <UUID>.json 凭证
cloudflared tunnel route dns pim pim.example.com
```

`%USERPROFILE%\.cloudflared\config.yml`：

```yaml
tunnel: <UUID>
credentials-file: C:\Users\<你>\.cloudflared\<UUID>.json

ingress:
  - hostname: pim.example.com
    service: http://localhost:8000
    originRequest:
      noTLSVerify: true
      connectTimeout: 30s
  - service: http_status:404
```

启动与自启：

```bat
cloudflared tunnel run pim
cloudflared service install        :: 装成 Windows 服务，开机自启
```

**验收**：`curl https://pim.example.com/api/health` 返回 `{"status":"ok",...}`。

### 9.3 域名前提（需要你这边准备）

- 一个域名，**NS 托管到 Cloudflare**（免费套餐即可）。
- 新增 `pim` 的 CNAME（`cloudflared tunnel route dns` 自动建）。
- 备案：Cloudflare 走境外边缘，**不需要 ICP 备案**即可使用；但国内商店上架需要 APP 备案，那时要换境内服务器（§10.3）。

---

## 10. 上架准备（本期只备料）

### 10.1 Google Play 侧

| 材料 | 说明 | 阶段 |
|---|---|---|
| AAB | `bundleRelease`，Play 只收 AAB | P5 |
| 包名 | `com.shisui.app`（永久） | P1 |
| 签名 | Play App Signing（上传密钥 + 平台代签） | P5 |
| targetSdk | ≥ 35（我们做 36） | P0/P1 |
| 应用图标 | 512×512 PNG | P4 |
| 功能图形 | 1024×500 PNG | P4 |
| 截图 | 手机 6 张（≥1080×1920） | P5.5 |
| 简短描述 | ≤80 字 | P5.5 |
| 完整描述 | ≤4000 字 | P5.5 |
| 隐私政策 URL | 需可公开访问（可托管在隧道域名 `/privacy`） | P5.5 |
| 数据安全表单 | 收集邮箱、上传文件、提问内容；**会传给第三方 LLM（DeepSeek）**，需如实申报 | P5.5 |
| 内容分级 | 问卷（无公开 UGC → 低风险） | P5.5 |
| 账号 | Google Play 开发者账号（$25 一次性） | 你办理 |

### 10.2 权限最小化（审核重点）

- 只用 `INTERNET`，**不申请**存储/相机/定位/通知。
- 文件选择走系统 SAF，不需要 `READ_EXTERNAL_STORAGE`。
- 明文 HTTP 只在 debug 变体开启，release 无 `usesCleartextTraffic`。

### 10.3 国内商店侧（要真上架时才办，此处只列）

| 材料 | 说明 | 备注 |
|---|---|---|
| 工信部 APP 备案 | 2023 年起强制，通过接入服务商提交 | **需 ICP 备案域名 + 境内服务器** → 与 Cloudflare Tunnel 冲突，届时换境内云主机 + frp |
| 软件著作权 | 华为/小米等部分商店要求 | 约 30 工作日 |
| 隐私政策 + 用户协议 | 各商店格式略异 | 复用 §10.1 文案 |
| 测试账号 | 审核员要能登录 | 建议建演示账号 |
| 开发者实名 | 个人可注册，部分类目受限 | 需身份证/人脸 |

> 结论：**真上国内商店时，服务器入口要从 Cloudflare Tunnel 换成境内云主机 + 备案**。本期只备料，不动服务器。

---

## 11. 测试计划

### 11.1 设备矩阵

| 设备 | 关注点 |
|---|---|
| 你的主力机（真机，USB 调试） | 主验收 |
| 模拟器 Pixel 8 / API 36 | 回归 |
| 360dp 小屏 | 布局挤压 |
| 深色模式 | 状态栏、配色 |
| 横屏 | 问答输入区 |
| 4G（关 Wi-Fi） | 证明走隧道而非局域网 |

### 11.2 用例（28 条）

| # | 用例 | 期望 |
|---|---|---|
| T1 | 首次启动 | 登录页含服务器地址输入 |
| T2 | 错误地址点「测试连接」 | 中文提示，不崩溃 |
| T3 | 正确地址登录 | 进今日，有真实数据 |
| T4 | 杀进程重开 | 免登录 |
| T5 | **关 Wi-Fi 用 4G** | 同样可用 |
| T6 | 记一笔纯文本 | 成功 |
| T7 | 上传 50MB PDF | 成功，导入状态可见进度 |
| T8 | 上传 >90MB | 明确报「超过 90MB」，不是网络错误 |
| T9 | 资料库切分类 | 弹出层收起、列表刷新 |
| T10 | 下载文件 | 存到 Documents 或弹系统分享 |
| T11 | 打开 PDF | 降级卡片，可外部打开，不白屏 |
| T12 | 打开 Markdown | 正常渲染 |
| T13 | 问一句流式 | 逐字输出 |
| T14 | 长回答（>120s） | 不出现 524 |
| T15 | 点「停止」 | 立即中断 |
| T16 | 附图片提问 | 缩略图 + 可发送 |
| T17 | 待办勾选 | 落库 |
| T18 | 回顾生成 | 正常返回 |
| T19 | 返回键（子页） | 回上一页 |
| T20 | 返回键（根页） | 退出 APP |
| T21 | 弹层打开时返回 | 先关弹层 |
| T22 | 深色模式 | 全站 + 状态栏 |
| T23 | 断网操作 | 中文提示 |
| T24 | 切换服务器 | 需重新登录 |
| T25 | 横屏问答 | 输入区可见 |
| T26 | 长列表滚动 | 不卡不崩 |
| T27 | 冷启动耗时 | ≤3s |
| T28 | `/library` 刷新 | 不 404（SPA 回退） |

---

## 12. 风险登记

| # | 风险 | 影响 | 对策 |
|---|---|---|---|
| R1 | github 不可达 → cloudflared 装不上 | 隧道起不来 | 你手动下载；备选 frp + 云主机（§9.1） |
| R2 | 暂无自有域名 | named tunnel 用不了 | 先 quick tunnel 联调，长期再买 |
| R3 | Cloudflare 100MB 请求体上限 | 大文件 413 | 上限降 90MB（§5.5） |
| R4 | SSE 被缓冲 / 100s 超时 | 不流式 / 524 | no-transform + 15s 心跳（§5.4） |
| R5 | maven.google / gradle 官方源不通 | 构建失败 | 换 dl.google.com 与腾讯镜像（已实测） |
| R6 | history 路由刷新 404 | 白屏 | P2 实测；必要时换 hash 路由 |
| R7 | 签名文件丢失 | 无法覆盖升级 | keystore + 口令双备份 |
| R8 | Cap 8 模板版本与本机不匹配 | 构建报错 | 以生成模板为准调 AGP/Gradle，JDK 固定 21 |
| R9 | 国内商店将来要备案 | 需迁服务器 | §10.3 已标注，不影响本期 |

---

## 13. 回滚与后续

### 13.1 对 Web 版零影响（硬约束）

- `getApiBase()` 无本地值时仍返回 `/api`；
- 下载/返回键用 `isNativePlatform()` 分流；
- 服务器地址块仅在原生环境渲染；
- **P6 结束前用浏览器回归 8 个页面**（复用现有 Playwright 脚本）。

### 13.2 体积预估

Vue dist ≈1.3MB + Cap 运行时/插件 ≈2MB + 图标启动图 0.3MB ≈ **4–6MB**。

### 13.3 升级时机

本期直接用 Cap 8（当前稳定 8.5.3），无需再升。

### 13.4 以后再做

pdf.js 内置、自动更新检查、拍照直传、分享接收、离线只读缓存、国内商店备案与上架。

---

## 14. 包名候选（默认 `com.shisui.app`）

> v1 草案的 `cn.riveretech.shisui` 已废弃——那是拿工作区目录名猜的，包名不需要带公司名。

| # | 包名 | 适用 |
|---|---|---|
| **C（默认）** | `com.shisui.app` | 最通用，三段规范形态，Play / 国内商店都不挑 |
| A | `app.shisui.mobile` | 打算注册 `shisui.app` 域名时最佳 |
| B | `cn.shisui.app` | 明确只服务国内用户 |
| D | `shisui.app` | 最短，两段合法 |
| E | `cn.shisui.pim` | 强调「个人信息管理」属性 |

**为什么不用 `glean`**：Glean 是企业搜索领域公司商标，容易被投诉下架。
**改包名成本**：签名前改 = 改一行配置；上架后改 = 换新应用，数据清零。**P5 签名前最终确认**。

---

## 15. 实施顺序速查

```
P0 装 JDK21 + SDK（镜像）  → gradlew -v 通过
P1 出 debug APK            → 手机能装能开
P2 quick tunnel + 连后端   → 4G 能登录（含 SSE/上传）
P3 原生能力                → T1–T16 绿
P4 图标启动图              → 桌面图标、无白屏
P5 签名出 APK + AAB        → apksigner / bundletool 校验
P5.5 上架备料              → 材料清单齐
P6 28 条用例               → 全绿
```

---

## 16. 脱离电脑运行：后端独立部署研究（2026-11-03）

### 16.1 为什么电脑关机后 APP 不可用

APK 内包含界面，但账号、记录、资料、向量检索及 AI 问答依赖 FastAPI 后端、PostgreSQL/pgvector、后台 Worker 和文件目录。目前这些服务及 cloudflared 运行在电脑上。

现状：手机 → Cloudflare 临时隧道 → 电脑上的 API → 数据库 / 文件 / Worker / 模型服务。

隧道只转发请求，不托管程序或数据。电脑关机、休眠或隧道进程退出都会断开。只换固定域名或 named tunnel 不能解决关机问题，必须把源站也迁到持续在线的机器。

### 16.2 方案比较与建议

| 方案 | 电脑关机后能用 | 对现有代码的影响 | 结论 |
|---|---|---|---|
| 云服务器运行现有 Docker 服务 + 固定 HTTPS 入口 | 能，前提是服务器和上游模型服务正常 | 较小；保留 FastAPI、pgvector 和 Worker | 【AI建议】优先采用 |
| 常开 NAS / 迷你主机 + named tunnel | 能，但依赖家庭供电与网络 | 较小 | 已有设备时可选；并非完全免维护 |
| 托管云数据库、认证、文件及模型服务 | 能，但须确认原生客户端支持与运行限制 | 较大；认证、SQL/RLS、向量检索、队列需适配 | 可评估 WorkBuddy 云服务等，不作为无改造替换 |
| 全部业务移到手机、完全离线 | 不依赖电脑或云后端 | 很大；需本地数据库、检索、文件和模型能力 | 不属于当前版本；AI API 仍可能需要联网 |

【AI建议】个人低并发先以 Linux 云服务器 2 核 / 4GB 内存 / 40GB 以上 SSD 作为试运行起点，不是性能承诺；大文档解析、并发及备份空间需另行实测。无需购买 GPU，当前模型通过外部 API 调用。费用包括服务器、域名、备份、流量及模型调用，地区、续费价、出网费用以采购时官方报价为准。

保留已选 Cloudflare 路线：手机 → 固定 HTTPS 域名 → named tunnel → 云服务器内 API；cloudflared 也迁到云服务器，不再经过电脑。也可选择固定域名 + HTTPS 反向代理直连，届时需配置证书、防火墙和 SSE 禁缓冲。

### 16.3 本轮检查发现的部署缺口

1. `docker-compose.yml` 仅数据库有命名卷；API 和 Worker 未挂载共享文件卷。上传文件写入容器层后，重建容器可能丢失，其他容器也无法访问。需统一 `FILE_STORAGE_DIR`，将同一个持久文件目录挂到 API 及相关 Worker。
2. `deploy/init/01_roles.sql` 使用开发默认角色密码，Compose 连接串也写死默认密码。正式环境需更换数据库管理员、owner、app、worker 及 JWT 密钥；仅修改 `.env` 不足以替换现有写死连接串。
3. 数据库映射 `5432:5432`、API 映射 `8000:8000`。生产应避免将数据库暴露公网；采用隧道时 API 也只在内部网络提供服务。SSH 仅允许可信来源或通过安全管理通道。
4. Compose 中数据库未配置自动重启策略；需补充并验证主机重启后数据库、API、Worker、入口依次恢复。
5. 模型服务除聊天 API 外还有独立 embedding 服务。若任何模型地址指向电脑、本地代理或仅内网可达网关，必须同步替换，否则后端上云仍依赖电脑。
6. 文件备份与数据库备份必须配套，且至少保留一份异机副本；只备份数据库不能恢复原始上传文件。

本轮仅研究并记录，未修改部署配置、未购买资源、未上传个人数据，也未开通托管环境。

### 16.4 迁移执行顺序及验收

1. 确认已有服务器、部署地区、域名与预算；检查模型服务在目标地区的可达性及数据处理要求。境内接入、备案和商店资质按实际接入商与官方要求单独核实，不能用隧道替代合规要求。
2. 准备独立生产配置：强密码、JWT、CORS（当前源码 Android Origin 为 `https://localhost`）、共享文件卷、日志轮转、磁盘告警、重启策略；密钥不进入 APK 或仓库。
3. 暂停本地写入及后台任务，完成数据库与文件的一致性备份。保留原副本，不在迁移过程中清空或覆盖源数据。
4. 在云端恢复数据库角色、扩展和业务数据，并恢复文件目录、所有权和权限。先核对 Alembic 版本，再决定是否迁移；保持 embedding 模型及维度一致，不能为了迁移随意重建向量。
5. 运行 API 和 Worker，验证登录、用户隔离、历史资料下载、上传后解析、向量检索与 AI 流式回答；确认所有依赖均不再指向电脑。
6. 配置固定域名及 named tunnel，在手机服务器设置中切换地址、重新登录。当前 APP 支持运行时改地址，通常不必仅为换后端地址重新打包；若 UI 缺陷需修包则沿用签名。
7. 真正关闭电脑，用手机蜂窝网络验证上述功能；再重启云服务器，检查自动恢复；最后做一次异机备份恢复演练。
8. 云端验证失败可让手机切回原入口（需电脑和原服务重新在线）；保留本地备份直到完整验收，不进行双端同时写入，避免数据分叉。

### 16.5 本轮续验收记录

- 前端 `npm run typecheck`：通过。
- 前端 `npm run build`：通过；仍有主 JS chunk 超过 500KB 的构建提示，非构建失败，后续可按性能测量结果拆包。
- 当前 ADB 设备列表为空，未实施新的手机端操作。T7/T8 上传、T10 下载、T11 PDF 降级、T22 深色及 T25 横屏继续待真机验证，不计为通过。
- 当前仓库 `capacitor.config.ts` 未设置 `server.androidScheme`，代码注释及后端 CORS 使用默认 `https://localhost`；与历史摘要所述 `http` 不一致，后续重打包前以实际配置与真机 Origin 为准，不直接照抄摘要。

### 16.6 官方依据与既有结论修正

Cloudflare 官方 Quick Tunnels 文档明确：仅用于开发测试、无可用性保证、临时主机名每次创建变化、不支持 SSE。之前真机观察到流式返回，仅能证明当时该请求路径有效，不能据此将 Quick Tunnel 当成正式 SSE 承诺；15 秒心跳也不能消除其官方限制。生产应迁入 named tunnel 或经验证的 HTTPS 反向代理。

来源（2026-11-03 查阅）：https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/

### 16.7 实际部署记录（2026-11-03，阿里云北京）

Docker Hub 在该网络持续超时，改用**原生部署**（更省内存，也绕开镜像仓库）：

| 组件 | 落地方式 |
|---|---|
| 系统 | Ubuntu 24.04，2 核 / 2GB（实际 1.6GB）+ 2GB swap |
| 数据库 | 系统 PostgreSQL 16.15 + pgvector 0.6，仅监听 127.0.0.1 |
| 后端 | `/opt/personal-memory/venv` 虚拟环境，systemd `pim-api`（127.0.0.1:8000）+ `pim-worker` |
| 网页 | Nginx 1.24，`/var/www/shisui`，SPA 回退 + `/api` 反代（`proxy_buffering off` 保 SSE） |
| 入口 | Let's Encrypt 证书 + 443 HTTPS，80 仅用于证书续期与跳转 |
| 备份 | `pim-backup.timer` 每日 03:30，pg_dump + 文件打包，保留 7 份 |

安全基线：独立 `shisui` 系统账号运行，systemd 开启 `ProtectSystem=strict`/`NoNewPrivileges`，配置 `640 root:shisui`，数据库无公网端口，内存限制防 OOM。

已实测通过：健康检查 `db:true`、注册/登录、上传落盘、下载内容一致（UTF-8 正常）、CORS 预检放行 `https://localhost`、SSE 逐字流式、后台任务实际调用模型返回 200。

数据迁移：`pg_dump --data-only` 一致性快照 + SHA256 校验，云端重建 schema 后导入 43 账号 / 105 记录 / 3539 文本块 / 79 分析 / 3 待办，原始文件 68 个 140MB 同步完成，表 owner 均为 `pim_owner`（FORCE RLS 生效）。

**已通验证（2026-11-03 14:22，公网侧）**：安全组放开 443 后，从外网用真实证书校验通过——`https://39-96-35-224.sslip.io/api/health` 返回 `db:true`；模拟手机壳 Origin 的预检返回 `access-control-allow-origin: https://localhost`；注册、上传、下载内容一致、SSE 逐字流式全部通过。联调产生的临时账号已删除，现存 42 个账号 / 105 记录 / 68 文件 / 140MB。

**待办**：当前用 `sslip.io` 临时域名过渡，长期应换自有域名并按规定完成备案；备份目前只在本机同盘，需再加一份异机副本；embedding 未单独配置，语义检索暂降级为关键词。

### 16.8 模拟器实测（2026-11-03，Android 16 x86_64 / Pixel 6 尺寸）

用 `system-images;android-36;google_apis;x86_64` 建独立 AVD（`ShisuiTest`），WHPX 加速，`-no-window` 无窗口运行，装 release 包实测。

| 用例 | 结果 |
|---|---|
| 冷启动、登录页渲染 | 通过 |
| 服务器地址归一化（填裸域名 → 自动补 `https://`） | 通过 |
| 测试连接 | 通过，`连接正常（539 ms）` |
| 登录、令牌持久化（重启免登录） | 通过 |
| 今日页数据、统计、最近记录 | 通过（7 记录 / 3 文件 / 1 待办，与云端一致） |
| 记一笔（快速捕获） | 通过（3→4 条，输入框清空，状态“待整理”） |
| 资料库列表、上传（SAF 选择器） | 通过 |
| 文本入库四阶段 | 通过（20 字，1.7s，抽取→分析→向量→关联） |
| PDF 入库四阶段 | 通过（46 字，2.6s） |
| PDF 降级提示（不塞 iframe） | 通过 |
| 下载到手机 | 通过，落盘 `/sdcard/Documents/拾穗/`，字节一致，唤起系统分享 |
| 问一句流式 | 通过，逐字输出，带 `[n]` 引用与 token 统计 |
| 待办新增 / 勾选 | 通过 |
| 深色模式 | 通过（见下方修复项） |
| 返回键分层 | 通过（修好后：关详情 → 回上一页 → 退出） |
| 解析失败提示 | 通过（坏 PDF 显示“无法打开 PDF: startxref not found”并可重试） |

**实测发现并修复的 3 个真实缺陷**：

1. **服务器地址填裸域名无法提交** —— 输入框是 `type="url"`，浏览器原生校验要求带协议，但提示文案写的是“协议会自动补全”。改为 `type="text"` + `inputmode="url"`。
2. **深色模式状态栏图标看不见** —— 原逻辑按应用内主题设置图标色。Android 15+ 强制 edge-to-edge，状态栏底色由**系统主题**决定，应用改不了；于是应用深色 + 系统浅色时，浅色图标压在浅色条上。改为图标跟随系统深浅色，并监听 `prefers-color-scheme` 变化。
3. **详情页按返回会跳走** —— 文件详情是组件内部状态，不在 `closeTopLayer` 里，返回键直接用 `history.back()` 退回上一个标签页。新增 `pushBackLayer()` 注册机制，`Library.vue` 注册一层，返回时先关详情。

版本号随之提升到 `versionCode 3` / `versionName 0.2.1`；同时清掉了 `assets/public` 里历次构建残留的旧哈希资源，APK 由 5.8MB 回到 4.1MB。

**仍受系统限制**：应用内深色时，状态栏那条横条仍是系统浅色（图标已可见）。要彻底一致需在原生 `styles.xml` 里做真正的 edge-to-edge 全屏适配，属体验优化，不影响功能。

### 16.9 手机内预览 PDF：双引擎（2026-11-03）

需求：在 App 内直接预览 PDF，而不是只「下载后用 WPS 打开」。根因是 Android WebView 被移除了 PDF 查看器插件，iframe 必白屏。

**方案：原生 PdfRenderer 优先 + pdf.js 兜底**（用户确认「都加上，不在意包体」）：

| 组件 | 说明 |
|---|---|
| `android/.../PdfRendererPlugin.java` | Capacitor 插件：`open(path)` 打开 PDF（加密文档 reject `PASSWORD`）、`renderPage(docId,page,scale)` 渲染成 PNG 放应用缓存并返回 file URI、`close` 释放；ARGB_8888 铺白底，scale 夹在 1~4 防 OOM |
| `MainActivity` | `registerPlugin(PdfRendererPlugin.class)`（必须在 super.onCreate 之前） |
| `src/native/pdf.ts` | 统一 `PdfHandle`：`openPdf(bytes)` 先试原生，任何失败自动落到 pdf.js；字节先经 Filesystem 写缓存再交给插件，避免大 base64 走桥 |
| `src/components/PdfViewer.vue` | 浏览器式全屏工具栏（页码输入/目录/缩略图/文本选择/全文搜索/缩放/适应宽度/打印/旋转/下载）+ 连续滚动渲染；密码/损坏 PDF 各有提示与重试；卸载时关文档释放内存 |
| `pdfjs-dist@4.10.38` | worker 用 `?url` 引入本地文件，不走 CDN |

顺带统一：**三端 PDF 都走 PdfViewer**（桌面浏览器不再用 iframe，Safari 兼容性差）。

**实测发现并修复的 4 个坑**：

1. `PdfRenderer` 没有内嵌 `PageInfo`，取第 1 页宽高要 `openPage(0)` 再 close；`close()` 不声明受检异常，catch IOException 反而编译错。
2. 渲染出的 PNG 按原始像素宽显示会超出容器（文字被裁一半）——图片/canvas 都要按容器宽自适应。
3. canvas 是运行时插入的元素，**Vue scoped 样式不生效**，必须用内联样式。
4. 渲染中「渲染中…」提示把 canvas 宿主节点卸载了，画好的 canvas 没处挂——先恢复宿主再挂载。

**部署侧新坑**：Nginx 的 mime.types 不认 `.mjs`（pdf.js worker），按 `application/octet-stream` 下发被模块脚本严格 MIME 拒绝。已在服务器 `mime.types` 里给 `application/javascript` 加上 `mjs`。

**验证结果**：
- 模拟器（原生引擎）：3 页 PDF 渲染第 1/2 页文字完整、页码 1/3→2/3，无引擎标记。
- Chromium（pdf.js 兜底）：显示「备用引擎」，1/3→2/3，第 2 页文字完整。
- 版本 `versionCode 4` / `0.2.2`；APK 4.5MB（pdf.js 增加约 0.4MB）。
- 测试账号与文件已清理，云端恢复 42 账号 / 105 记录 / 68 文件。

### 16.10 PDF 阅读体验重构（2026-11-03 晚，versionCode 5 / 0.2.3）

用户真机反馈：PDF 要**一页接一页连续显示**（直接往下滑），不要上一页/下一页按钮；全屏按钮要点得动；全屏里同样连续显示，且**必须支持缩放和横屏**。

重构 `PdfViewer.vue`：

- **连续滚动**：页面按 fit-width 竖排成长列表；IntersectionObserver（rootMargin 150%）懒渲染 ±1 页，滚远 2.5 屏自动卸载，31 页也吃不满内存；右下角页码浮标实时跟随。
- **缩放**：双指捏合 / 双击切换 / Ctrl+滚轮（桌面）/ 全屏顶栏 ＋－ 按钮，范围 100%~400%。实现是把页面流容器宽度设为 `scale*100%`，缩放后的平移直接用原生滚动（`touch-action: pan-x pan-y`），不维护位移状态；缩放时按手势中点调整 scrollLeft/Top 锚定。
- **全屏**：组件内 fixed 覆盖整屏（z-300 深色），顶栏 = 页码 + －/%/＋ + 退出；Esc 可退；详情页的全屏按钮对 PDF 改调查看器自身的全屏（旧通用阅读遮罩仍服务文本类）。
- **横屏**：resize 后防抖 300ms，把按旧宽度渲染的页全部卸载重渲染，横屏铺满宽度自动变清晰。

**实测踩坑**（都在模拟器复现并修掉）：

1. CSS `aspect-ratio` 是**宽/高**，传成 h/w 导致占位页全部算矮、页码滞后。
2. 非全屏时查看器没限高，滚动发生在外层详情页，页码永远不动——给非全屏态固定 `height: 68vh`。
3. 页码估算用「容器宽 × 比例」累加有累计误差，改为直接判定容器中线落在哪个页面元素里（getBoundingClientRect），零误差。
4. 缩放后 `nextTick` 里按缩放前后内容宽高比修正滚动位置，保证手势中点不漂移。

验证（模拟器，原生引擎，10 页 PDF）：连续滚动逐页渲染 ✓、下滑页码 7/10 精确跟随 ✓、全屏进出 ✓、顶栏 ＋ 两次到 156% 页面变宽 ✓、横向拖动看被裁内容 ✓、横屏旋转后铺满宽度且页码跟随 ✓。pdf.js 兜底路径沿用同一组件，行为一致。

版本 `versionCode 5` / `versionName 0.2.3`，APK 4.5MB。测试数据已清理，云端 42 账号 / 105 记录 / 68 文件。

**产物命名**：应用户要求，Gradle 已配置 `outputFileName = "shisui-v{versionName}.apk"`，此后每次打包自动带应用名与版本号，不再叫 app-release.apk。交付给用户时复制一份中文名「拾穗-v0.2.3.apk」方便识别（安装包本体保持 ASCII 名，避免部分机型/adb 对中文路径的兼容问题）。

---

### 16.11 多格式预览与全屏（2026-11-04，versionCode 7 / 0.3.0）

已实现并在无窗口 Android 模拟器的实际 release APK 中验证以下七类素材：DOCX、XLSX、PPTX、PNG、XMind、TXT、PDF。每类均通过原文预览、进入全屏、返回键退出全屏、再次返回关闭详情。XLSX 实测默认工作表及其他工作表标签，未逐个验证标签切换。

实现路径：DOCX/PPTX/PPT/DOC 由服务器 LibreOffice 转 PDF 后复用 PDF 阅读器，保留页面、表格列宽、图片和合并单元格等版式；XLSX/XLS/CSV/TSV 使用 SheetJS；常见图片使用 WebView 解码；XMind/FreeMind 解析为可折叠大纲；文本使用阅读浮层。DOCX 的 mammoth HTML 解析仍保留在代码里作历史组件，但资料库原文预览不再使用。HTML iframe 使用 `sandbox="allow-scripts allow-popups"`：允许目录高亮、阅读进度等文档内脚本，但不放开 `allow-same-origin`，仍与应用登录态隔离。由于 sandbox 会拒绝 `blob:...#anchor` 导航，加载时向 HTML 注入一个只处理 `a[href^="#"]` 的点击脚本，改用 `scrollIntoView` 完成目录跳转。PDF/图片/表格/导图的全屏根节点在 `fs` 时 Teleport 到 body，避免被右侧预览卡的 sticky 层叠上下文困住。资料库文件卡支持单击预览、双击直接进入全屏。上传选择器已补齐图片、旧 Office 和导图扩展名；文件查看器以文件 ID 隔离实例，异步解析使用版本隔离，避免旧文件结果覆盖新文件。

PDF 在原生逐页渲染失败时也可从保留字节降级 pdf.js；放大及全屏后重新渲染，返回键先退出全屏。验收发现旋转后跳页，已增加平时保存的页内归一化阅读锚点和重排恢复保护；两组共四次横竖屏往返均保持第 3 页，页内位置差异小于 0.12 个百分点。初次验收曾出现几何位置与页码不一致，后续未复现；混合尺寸 PDF、快速连续旋转和真机仍需回归，不能视为全部时序已覆盖。

边界：DOCX 并非逐页原版复刻；表格预览限制约 400 行/60 列，不还原完整图表；思维导图当前是大纲而非原画布；HEIC/HEIF 依赖设备解码，不保证全部机型；DOC/XLS/PPT/MM 属已实现但本轮未逐格式实测；本轮仅 PDF 做旋转专项，PDF 和图片支持组件级缩放，其他格式未提供统一缩放控件。

构建：前端生产构建、vue-tsc、Gradle assembleRelease 均通过。最终交付 `outputs/拾穗-v0.3.0.apk`，6,517,572 字节，SHA-256 `448ab4a4bf0df70c622171f545f7c67329e5824fb1a020417971c23a52bb337a`。前端资源以非删除式覆盖同步，可能保留旧哈希资源；这也是包体较上轮增大的因素之一。

验收截图及脚本位于 `outputs/emu/accept-*`、`outputs/emu/pdf-anchor-*` 和 `outputs/emu/accept-cdp.cjs`。本轮单独注册的“安卓预览独立验收”账号及其 7 份素材保留，未清理，未触碰真实账号。模拟器当前为此测试账号登录态。

### 16.12 手机界面重构：问一句改成聊天式布局（2026-11-04，versionCode 8 / 0.4.0）

用户反馈手机整体布局与细节粗糙，特别是「问一句」把历史对话堆在上方，上下都别扭。本轮按聊天应用（DeepSeek 类）的心智重构，同时保留拾穗自己的知识范围、附件、引用和流式回答。

**问一句**

- 手机端历史会话改为左侧抽屉，遮罩关闭、支持键盘选中、改名/删除常显；桌面仍为左侧栏。
- 进入页面不再自动打开最近一条历史，先呈现清爽空态；点历史才恢复对话。
- 标题栏统一为「历史入口 / 会话标题 / 新对话」三段，手机隐藏外壳顶栏，避免双层标题。
- 输入区固定底部圆角容器：知识范围以 chip 形式并入，附件、发送/停止同排；主内容独立滚动，输入区不被底栏遮挡。
- 中文输入法组字期间回车不误发；手机回车换行、按钮发送；仅接近底部时自动跟随流式输出。
- 返回键依次关闭图片预览、引用弹窗、历史抽屉，再退出页面。
- token 统计在手机隐藏，减少阅读噪声。

**其他页面**

- 今日：手机隐藏重复的「记一笔」入口与上传提示，压缩 hero，统计改为轻分隔，首屏直接看到待办与最近记录。
- 记一笔：最近记录回到首屏，修复 `ul` 默认 40px 左内边距导致整块文字右缩的问题。
- 资料库：手机文件卡由半屏网格改为整行列表（徽标 + 标题 + 大小日期），修掉窄屏下大片空白；预览层固定头部、正文独立滚动并补安全区。
- 待办：勾选框保持 22px 视觉、44px 触控热区；空日期显示中文「截止日期」而不是 `dd/mm/yyyy`；长任务换行不挤压优先级。
- 统一 focus-visible、reduced-motion、按钮触控尺寸；青绿品牌色与浅色底保持不变。

**验收**：本地 Chromium headless，390×844、320×844、844×390、1440×1000 及深色共 29 张真实截图，79 条断言全部通过（无水平溢出、输入区可见、历史不在顶部、页面无报错、无资源 404、全部业务 API 为测试 mock）。未覆盖真机软键盘、安全区实测与真实后端时序，需真机再确认。

构建：vue-tsc、vite build、Gradle assembleRelease 通过。交付 `outputs/拾穗-v0.4.0.apk`，4,949,964 字节，SHA-256 `e09e4f4b5407f7b3445241823f916e12e6a5c8edf68370ce7d7df0789a9bb136`。清理历史哈希资源时受批量删除保护限制，仍有 10 个旧 `web-*.js` 残留（不影响运行，包体约多几十 KB）。

**0.4.1 微调**：用户反馈输入区「全部知识」白色胶囊突兀、下方提示句占位置。范围选择器改为轻量文字按钮（文件夹图标 + 当前范围 + 下拉箭头，透明底、悬停浅底、限定分类时转青绿），删除“答案来自你的记录…”提示；同时清掉旧 scope-row 死样式与陈旧哈希资源。交付 `outputs/拾穗-v0.4.1.apk`，4,949,952 字节，SHA-256 `8230d35e72beb8ebe05e6dfdadb8d7861400c70ded113f3196e23f14c127c904`，79 条界面断言复跑通过。

### 16.13 Web 前端生产发布与 worker 恢复（2026-11-05）

核查结论：Web 版（桌面端）后端早已在远程且与本地一致，只有前端静态文件还是旧版本；同时发现后台入库 worker 已停止并被 disable。

- 远程结构：`https://39-96-35-224.sslip.io` → Nginx 443，静态根 `/var/www/shisui`，`/api/` 反代 `127.0.0.1:8000`；`pim-api` active，`/api/health` 返回 `{"status":"ok","db":true}`。
- 后端一致性：`items.py`、`office_convert.py`、`fileparse.py`、`main.py` 的 SHA-256 与本地逐个一致，说明多格式预览等能力已上线。实际导入路径为 venv 的 `site-packages/app`，`/opt/personal-memory/app` 是另一份陈旧副本。
- 前端差异：公网 `index.html` 原引用 `assets/index-CH--aInF.js`（11-03 20:08，改造前界面），本地新构建为 `index-DzJVJp_h.js`。
- 发布：打包 `dist` → sha256 校验 → 备份现网到 `/opt/personal-memory/releases/www-20261105T094711.tar.gz` → `rsync -a --delete` 覆盖 → `root:www-data 750/640`。公网已返回新入口，`Ask` chunk 200 且 MIME 正常，API 健康不变。
- worker：`pim-worker` 自 11-04 14:08 被停止且 disabled。已 `enable --now`，现 active、NRestarts=0、内存约 65MB。向测试账号的一条既有记录投递任务 129，worker 3 秒内取出并完成（`analyze: reused` 幂等命中），证明队列消费正常。
- 数据核对：119 条记录、45 个用户、未完成任务 0；测试未新建账号或文件。历史遗留 10 条 pending（10-19）与 16 条 failed（10-22）为旧数据，当前无对应任务，worker 不会自动重试。

建议：Nginx 对 `/assets/` 设了 30 天 immutable，但 `index.html` 没有显式 `Cache-Control: no-cache`，老用户可能继续命中旧入口；可加 `location = /index.html { add_header Cache-Control "no-cache"; }` 后 `nginx -t && reload`（本次未改系统配置）。

回滚：`sudo tar -xzf /opt/personal-memory/releases/www-20261105T094711.tar.gz -C /var/www/shisui`，再恢复 `root:www-data` 权限。

### 16.14 域名现状与过渡处理（2026-11-05）

`39-96-35-224.sslip.io` 不是自有域名，而是 sslip.io 的免费通配解析：把 IP 的点换成横线，本质仍是 IP。优点零成本、可直接签发证书；缺点是难记、无品牌，且大陆服务器用未备案域名对外提供网页服务不属于长期合规方案。

本轮决定先过渡，不改域名，先让产品里不再把它当门面：

- 原生壳登录页默认折叠为「连接 · 拾穗云端 · 更改」，只有点“更改”才展开地址输入与测试；提供“用回拾穗云端”一键恢复。
- 抽屉里的服务器行显示「拾穗云端」，真实地址只放 `title`，排查时仍可看到。
- 新增 `serverDisplayName()` / `isManagedHost()`，自建域名照常显示原域名，不影响换域名后的行为。
- 生成品牌色访问二维码：`outputs/shisui-qr.svg`、`outputs/shisui-qr.png`（深绿 `#1d3a2c` / 米白 `#faf8f3`），用于分享和扫码，避免手输长地址。

未来换域名的完整清单（需先买域名并在阿里云完成 ICP 备案）：

1. 域名实名 + 阿里云备案（服务器包年包月、备案服务号、幕布/APP 核验，约 7–20 个工作日）。
2. DNS 加 A 记录指向 `39.96.35.224`；安全组保持 80/443。
3. `certbot --nginx -d 新域名` 签证书；Nginx `server_name` 改为新域名，保留旧 `sslip.io` 的 301 跳转与旧证书，避免已装 APK 失效。
4. 前端 `src/api/endpoint.ts` 的 `DEFAULT_REMOTE_HOST` 改为新域名，重新构建 APK（建议同时保留旧域名可用）。
5. 回归：HTTPS、`/api/health`、登录、SSE、上传、下载与证书续期。

注意：`index.html` 目前没有显式 `no-cache`，换域名或发版后老用户可能仍命中旧入口，建议届时一并补上。

### 16.15 问一句：生成文档与思维导图并回流资料库（2026-11-05）

**能力**
- 新增两个工具：`find_library_files`（按名字/内容在资料库定位源文件）与 `generate_document`（生成并入库）。
- 生成类型：`explain` 说明、`interpret` 解读、`summary` 总结、`mindmap` 思维导图（XMind）、`custom` 自由写作。
- 产出的文件写入按用户自动创建的「拾穗生成」分类（源文件同属一个分类时直接放该分类），随即投递 `ingest` 任务，因此**生成物本身也参与后续检索**，形成"提问—产出—再检索"闭环。
- 一次提问最多生成 `GEN_MAX_PER_TURN`（默认 2）份；源文本上限 `GEN_SOURCE_CHARS`（默认 6 万字符）；写作调用使用独立档位 `writer`（`GEN_TIMEOUT` 180s、`GEN_MAX_TOKENS` 8192）。

**关键实现**
- `backend/app/agents/ask/generate.py`：组装源文本 → 写作提示（按类型约束结构）→ 解析大纲 → 构建 XMind（`content.json`/`metadata.json`/`manifest.json`）→ 存盘 + 建 item + 投递 job。
- SSE 新增 `artifact` 事件与 `status.stage=reading|writing`；`done` 事件携带 `artifacts`。
- 新增迁移 `0010_qa_artifacts.py`：`qa_messages.artifacts jsonb`，历史会话重开仍能看到生成卡片。
- 前端：`types.ts` 增 `ChatArtifact`；`stores/ask.ts` 处理流式与历史产物；`Ask.vue` 渲染生成卡片（类型/大小/来源，点击跳资料库）；`Library.vue` 支持 `?open=<itemId>` 直达，`.md` 原文按 Markdown 渲染（此前表格无样式，已补 `styles.css` 表格规则）。

**修复**
- 生成调用不再计入 `max_tool_calls`（改记 `ctx.gen_calls`），否则"解释 + 导图"这类正常请求会触发工具上限并误标 `truncated`。新增回归测试 `test_gen_calls_do_not_consume_tool_budget`。

**验证**
- 后端单测 83 项通过（含生成解析、XMind 结构、引用校验、额度回归）。
- 本地真实模型端到端：上传《拾穗产品演进规划》，一轮生成"总结 + 思维导图"，两文件均入库、`analysisStatus=done`、XMind 33 节点可解析；`truncated=false`。
- 界面实拍：手机卡片、点击直达资料库、思维导图大纲、Markdown 渲染（含表格）、桌面宽度、深色模式；无页面报错。
- 交付 `outputs/拾穗-v0.5.0.apk`（4,951,412 字节，versionCode 11）。

**边界**
- 生成质量依赖模型，长文结构可能松散；源文本超限会被截断（会回传 `truncated` 提示）。
- 生成的回答按设计不强制引用角标，溯源信息在卡片的"依据"里。

**生产发布（2026-11-05 18:09）**
- 后端：`app/` 打包后 rsync 到 `/opt/personal-memory/venv/lib/python3.12/site-packages/app`，旧版备份 `releases/backend-app-20261105T180940.tar.gz`。
- 迁移：线上没有 `alembic.ini`，用 `sudo -u postgres psql` 执行等价 DDL（`alter table qa_messages add column if not exists artifacts jsonb not null default '[]'::jsonb`）并把 `alembic_version` 置为 `0010_qa_artifacts`。以后若要在服务器上跑 alembic，需先补 `alembic.ini` 与 owner 角色的连接串。
- 前端：`dist` 发布到 `/var/www/shisui`，旧版备份 `releases/www-20261105T180940.tar.gz`，入口 `index-D6qKy-TR.js`。
- 线上验证：独立账号上传素材 → 一轮生成说明 + XMind，`truncated=false`，两文件均 `analysisStatus=done` 且落在「拾穗生成」；线上 390×844 实拍卡片与资料库直达正常。
- 验收数据已清理：该账号的 items/collections/qa_sessions/todos/users 归零，文件目录删除；生产恢复 119 条记录、45 个用户。
- 回滚：`rsync` 备份包回 `site-packages/app`、`tar -xzf` 前端备份回 `/var/www/shisui` 并恢复 `root:www-data 750/640`；列可保留（旧代码不读它）。

---

## 附：开工前需要你提供的 3 样

1. **cloudflared 可执行文件**（§9.1，命令行下不了，需手动下载到 `D:\tools\cloudflared\`）。
2. **域名**（长期用；先不给也能做 P0–P2 的 quick tunnel 联调）。
3. **一台能连 USB 的安卓手机**（真机验收比模拟器可信）。
