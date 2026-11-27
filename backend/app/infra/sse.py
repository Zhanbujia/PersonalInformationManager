"""SSE 编码。

协议有两条容易写错的地方：
1. 事件之间必须用**空行**（`\\n\\n`）分隔，前端按这个切。
2. `data:` 里不能有裸换行，所以一律 `json.dumps`，它会把换行转义成 `\\n`。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from typing import Any


def sse(event: str, data: dict[str, Any] | str) -> str:
    payload = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


SSE_HEADERS = {
    # 关掉 Nginx 的缓冲，否则 token 会攒一批才推给浏览器
    "X-Accel-Buffering": "no",
    # no-transform 同时约束 Cloudflare：不让边缘改写/压缩流式响应
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
}


async def with_heartbeat(
    source: AsyncIterator[str], interval: float = 15.0
) -> AsyncIterator[str]:
    """在源流长时间没有输出时插入 SSE 注释行（`: ping`）。

    为什么需要：走了 Cloudflare Tunnel 之后，边缘对「100 秒没有任何字节」的连接会直接断掉
    （客户端看到 524）。而模型思考期间可能几十秒不吐字，正好踩中。

    SSE 规范里以 `:` 开头的是注释，客户端必须忽略——前端的解析器只认 `event:` / `data:`，
    天然会把心跳丢掉，不需要任何客户端配合。
    """
    agen = source.__aiter__()
    pending: asyncio.Future[str] | None = None
    try:
        while True:
            if pending is None:
                pending = asyncio.ensure_future(agen.__anext__())
            done, _ = await asyncio.wait({pending}, timeout=interval)
            if not done:
                yield ": ping\n\n"
                continue
            fut, pending = pending, None
            try:
                item = fut.result()
            except StopAsyncIteration:
                return
            yield item
    finally:
        if pending is not None:
            pending.cancel()
        aclose = getattr(agen, "aclose", None)
        if aclose is not None:
            with contextlib.suppress(Exception):
                await aclose()

