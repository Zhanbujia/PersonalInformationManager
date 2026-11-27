"""API 常驻启动入口（生产/日常使用用，替代 run_api.py）。

和 run_api.py 的两点区别：
1. 关闭 --reload：热重载在本机（Windows）已被证实不可靠——曾出现
   "watchfiles 报了 Reloading 但旧进程仍在用旧代码服务"，且 reloader
   父子进程结构让进程更容易被连带杀掉。日常运行不需要它。
2. 可被计划任务等外部托管：自动 chdir 到本目录（保证 .env 被读到），
   并把 uvicorn 日志追加到 api_service.log，方便事后排查"为什么挂了"。

用法：
    python run_api_service.py             # 前台跑（日志进 api_service.log）
    计划任务: schtasks /Run /TN PIM_API    # 推荐，独立于任何终端/会话
"""

from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE)  # .env / 相对路径都以 backend/ 为基准
sys.path.insert(0, BASE)

os.environ.setdefault("API_RELOAD", "0")

# uvicorn 的日志走 stderr；接一个追加式文件，进程退出原因也能留下来
_log_path = os.path.join(BASE, "api_service.log")
_log = open(_log_path, "a", buffering=1, encoding="utf-8", errors="replace")
sys.stdout = _log
sys.stderr = _log

from run_api import main  # noqa: E402

if __name__ == "__main__":
    main()
