@echo off
rem PIM API 启动脚本：双击运行，窗口保持打开即服务在跑
title PIM API (127.0.0.1:8000)
cd /d D:\Riveretech\agent\personal-memory\backend
set API_RELOAD=0
"D:\Riveretech\agent\.venv\Scripts\python.exe" run_api_service.py
echo.
echo API 已退出（原因见上方日志或 api_service.log）
pause
