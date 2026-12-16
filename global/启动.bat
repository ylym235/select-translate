@echo off
chcp 65001 >nul
title 划译 Global
set "DIR=%~dp0"
if exist "%LOCALAPPDATA%\hermes\installs" (
  for /d %%d in ("%LOCALAPPDATA%\hermes\installs\*") do (
    for /d %%e in ("%%d\environments\*") do (
      if exist "%%e\venv\Scripts\pythonw.exe" set "PY=%%e\venv\Scripts\pythonw.exe"
    )
  )
)
if not defined PY (
  echo 没找到 Hermes 的 Python，请手动设置 PY 变量。
  pause
  exit /b 1
)
cd /d "%DIR%"
start "" "%PY%" "%DIR%translate_daemon.py"
echo 划译 Global 已启动
echo.
echo   Ctrl+Alt+T   翻译选中的文字（任何程序）
echo   Ctrl+Alt+Y   查看上一条译文
echo   Esc          关闭译文窗口
echo.
timeout /t 2 >nul