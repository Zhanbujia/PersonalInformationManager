@echo off
rem PIM API 停止脚本：结束占用 8000 端口的进程树
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":8000" ^| findstr "LISTENING"') do (
    echo 结束 PID %%p
    taskkill /F /T /PID %%p
)
echo 完成。
pause
