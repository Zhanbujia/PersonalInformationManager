# 03 · GitNexus（可选的代码图谱）

> 定位：**开发期可选的辅助工具**。默认工作流仍然是 `grep` + 类型检查 + 测试；只有在需要"跨文件调用链 / 影响面 / 架构图"时再用它。
> 代码与索引都留在本机，不上传。

## 什么时候值得用

- 改一个后端函数，想知道谁会受影响（例如 `set_extracted_text` → `run_ingest` → worker）。
- 想看模块/执行流全景图，或给新同事讲架构。
- 准备做跨多个文件的改名（先看 `impact`，再动手）。

**不要**用它替代以下东西：定义跳转（pyright / vue-tsc 更准）、文本搜索（`grep` 更快更全）、测试与编译验证。

## 一次性准备

要求 Node 22.18+（本机 22.22 已满足）。

```bash
npm i -g gitnexus@1.6.12

cd D:/Riveretech/agent/personal-memory
export HF_ENDPOINT=https://hf-mirror.com   # 国内直连 huggingface 会超时
gitnexus analyze --index-only --embeddings
```

- `--index-only`：不写 `AGENTS.md` / skills / hooks，避免污染仓库。
- `--embeddings`：生成向量，语义检索才可能有结果（默认不生成）。
- 索引在 `.gitnexus/`，已加入 `.gitignore`，**不要提交**。
- 首次约 6–7 分钟（含向量模型下载），日常增量 45 秒–2 分钟；索引约 **123 MB**（282 个受控文件、7.5k 节点）。

## 看图（本地 UI，不需要外网）

```bash
cd D:/Riveretech/agent/personal-memory
gitnexus serve          # http://localhost:4747
```

浏览器打开 `http://localhost:4747` 就是图谱界面（本机托管，不走 vercel）。
用完 `Ctrl+C` 关掉，别让它常驻吃内存。

## 给编码 agent 用（可选）

MCP 已登记在 `~/.workbuddy/mcp.json`，但**默认关闭**（`disabled: true`）。
需要时在连接器管理里打开 `gitnexus`，再让 agent 用这些工具：

| 工具 | 用途 |
|---|---|
| `context <symbol>` | 某个符号的上下游 |
| `impact <symbol> --direction upstream` | 影响面 |
| `query "..."` | 语义/关键词检索（见下方限制） |
| `detect_changes` | 当前 diff 的影响面 |

手工启动（不接 MCP 时）：

```bash
gitnexus context set_extracted_text
gitnexus impact set_extracted_text --direction upstream
```

## 已知限制（2026-12-08 本机实测，1.6.12）

1. **FTS 关键词检索不可用**：LadybugDB 的 FTS / vector 扩展下载 404（Windows 与 Linux 均如此）。加 `--embeddings` 后 `query` 走语义 exact-scan，**能返回结果**，但排序有噪声，中文查询尤其明显；别把它当精确搜索。
2. **Vue/Pinia 解析盲区**：`store.uploadFiles()` 这类属性访问调用建不出边，`impact` 会给出 0 调用方。**看到 0 不等于没人用**，必须再用 grep 确认。
3. **图不完整**：首次索引有 426/626 个入口未进排名、473 个被调方被截断，官方提示"没有某条流程 ≠ 该流程不存在"。
4. **索引会过期**：改完代码要重新 `analyze`（或 `--watch`），否则 `impact/detect_changes` 依据的是旧图。
5. **体积**：约 123 MB/仓库；`analyze --force` 在本机会被批量删除保护拦住，需要先把 `.gitnexus` 改名移走再重建。

## 维护约定

- 大改（跨模块重构、批量改名）之后重跑一次 `gitnexus analyze --index-only --embeddings`。
- 日常小改不必重跑；用之前先 `gitnexus status` 看索引是否落后于 HEAD。
- 不把 `.gitnexus/`、`AGENTS.md`（由工具生成的那种）提交进仓库。

## 为什么只放本地

服务器（39.96.35.224）只有 2 vCPU / 3.5 GB 内存（可用约 1.7 GB），而 GitNexus 默认图存储池 2 GB，和 API/worker 抢内存有 OOM 风险；`serve` 的 UI 没有鉴权，暴露端口等于公开源码结构。远程也修不了 FTS 404（已实测 linux 包同样缺失）。因此：**索引、MCP、UI 全部放本机**；若以后要在别的设备看图，优先 SSH 隧道而不是公网开放。
