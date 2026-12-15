"""登录/注册的滑动窗口限流（进程内）。

为什么放进程内：当前是单实例单进程部署（uvicorn 单 worker），一份内存计数就够，
不需要额外引入 Redis。多 worker 时额度会按进程各算一份，这属于已知边界。

只用来挡「同一来源在窗口内反复撞库 / 批量注册」，不参与业务逻辑；
窗口一过计数自然清空，不会永久封禁任何地址。
"""

from __future__ import annotations

import threading
import time
from collections import deque


class SlidingWindowLimiter:
    def __init__(self, max_keys: int = 4096) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._max_keys = max_keys

    def allow(self, key: str, limit: int, window: float, now: float | None = None) -> bool:
        """窗口内次数未超限则记一次并返回 True；超限返回 False 且不再计数。"""
        if limit <= 0:
            return True
        t = time.monotonic() if now is None else now
        cutoff = t - window
        with self._lock:
            hits = self._hits.get(key)
            if hits is None:
                hits = deque()
                self._hits[key] = hits
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(t)
            if len(self._hits) > self._max_keys:
                self._prune(cutoff)
        return True

    def _prune(self, cutoff: float) -> None:
        for key in [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]:
            self._hits.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
