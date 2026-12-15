# 03 · GitNexus（远程可选服务）

> 定位：**开发期可选的代码图谱**，跑在服务器上，本机不起任何服务。
> 默认工作流仍然是 `grep` + 类型检查 + 测试；需要调用链/影响面/架构图时再用。

## 访问方式

| 用途 | 地址 | 认证 |
|---|---|---|
| 图谱界面 | https://gitnexus.<your-domain>/ | Basic auth，用户名 `gitnexus`，口令见服务器 `/root/.gitnexus-ui-password` |
| MCP（给 agent 用） | https://gitnexus.<your-domain>/api/mcp | Bearer token，见服务器 `/etc/gitnexus/mcp.env` |

MCP 已登记在 `~/.workbuddy/mcp.json`（`streamableHttp` + Authorization 头），工具为**只读**（`GITNEXUS_MCP_READ_ONLY=1`）：`context / impact / trace / query / detect_changes / rename / cypher…` 共 17 个。

## 开关（随时关，随时开）

服务器上：

```bash
sudo gn off      # 停服务，内存立即释放
sudo gn on       # 启动并等到 UI 200，约 2 秒
sudo gn status   # 状态 + 当前内存 + UI 探活
sudo gn logs 50  # 最近日志
sudo gn reindex  # 停服 → git pull → 重建索引 → 启服
```

实测（2 vCPU / 3.5 GB 服务器）：

| 状态 | 内存 |
|---|---|
| 停止 | 0（系统可用内存回到约 1.6 GB） |
| 启动后空闲 | 38–56 MB |
| 一次 `context` 查询后 | 约 262 MB |
| 上限 | `MemoryMax=384M`（`MemoryHigh=320M`），超了只杀本服务 |

启动耗时约 2.1 秒，索引在磁盘上，不用重建。

## 资源约束

```ini
GITNEXUS_LBUG_BUFFER_POOL_SIZE=134217728   # 128 MiB，低于 64 MiB 查询会报 buffer pool full
GITNEXUS_QUERY_MAX_RSS_MB=384
GITNEXUS_MCP_READ_ONLY=1
NODE_OPTIONS=--max-old-space-size=160
MemoryHigh=320M / MemoryMax=384M / OOMScoreAdjust=600
```

服务器索引约 54 MB（`--skip-fts`，未生成向量），仓库在 `/opt/gitnexus/repo`，服务用户 `gitnexus`，只监听 `127.0.0.1:4747`，由 nginx 反代。

## UI 后端地址补丁（重要）

前端包把后端写死成 `http://localhost:4747`，直接反代会在浏览器里停在"启动本地服务器"页（HTTPS 页面请求 http://localhost 属于混合内容，被浏览器拦掉）。
部署时已把 `web/assets/*.js` 里的 `http://localhost:4747` 替换为同源 `https://gitnexus.<your-domain>`，备份为 `*.orig`；`gn on/restart/reindex` 会自动重打补丁，所以升级 npm 包后也不用手工修。
若页面仍停在启动引导：`Ctrl+Shift+R` 强刷（文件名没变，普通刷新可能命中缓存）。

## 已知限制（2026-12-08 实测）

1. **没有 FTS、没有向量**：服务器索引是 `--skip-fts` 且未跑 `--embeddings`，`query` 的语义检索基本不可用；`context / impact / trace` 正常。要语义检索得加 embeddings，内存会再涨约 100 MB，不建议在这台机器上开。
2. **Vue/Pinia 属性调用建不出边**：`store.uploadFiles()` 这类会漏，`impact` 报 0 不等于没人用，必须 grep 复核。
3. **索引会过期**：服务器仓库是独立克隆，改完代码要 `sudo gn reindex`，否则图是旧的。
4. **前端字体走 Google Fonts**：国内可能加载慢，界面可用但字体回退。
5. **UI 口令泄露 = 源码结构泄露**：不要把口令提交进仓库；怀疑泄露就重置：
   `sudo htpasswd -bc /etc/nginx/.gitnexus.htpasswd gitnexus '<新口令>'`

## 为什么不放本机

本机只保留 `.gitnexus/` 索引作离线兜底，不常驻进程；远程服务的开关与内存都在服务器侧控制，本机零占用。

## 本机兜底（一般不用）

```bash
cd D:/Riveretech/agent/personal-memory
gitnexus serve          # http://localhost:4747
```

只在服务器不可用时临时用；用完 `Ctrl+C`。
