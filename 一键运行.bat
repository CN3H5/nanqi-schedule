@echo off
rem 一键运行.bat —— 南七日程日常启动入口（v1.4.2）。
rem 【源码优先，自 v0.4.0 起】直接运行 main.py（= 最新代码），改完代码无需重新打包；
rem 只有找不到 Python 时才退回 dist 里的打包产物（它可能是旧版本）。
rem 想验证安装包效果时直接双击 dist\nanqi_schedule\nanqi_schedule.exe，或用 一键发版.bat 重新打包。
setlocal
cd /d "%~dp0"

if exist "%~dp0.venv\Scripts\pythonw.exe" (
  start "" "%~dp0.venv\Scripts\pythonw.exe" main.py
  exit /b 0
)
if exist "%~dp0.venv\Scripts\python.exe" (
  start "" "%~dp0.venv\Scripts\python.exe" main.py
  exit /b 0
)

rem py 启动器的两个标准安装位置：管理员装在 Windows 目录，普通用户装在 LOCALAPPDATA
if exist "%SystemRoot%\pyw.exe" (
  start "" "%SystemRoot%\pyw.exe" main.py
  exit /b 0
)
if exist "%LocalAppData%\Programs\Python\Launcher\pyw.exe" (
  start "" "%LocalAppData%\Programs\Python\Launcher\pyw.exe" main.py
  exit /b 0
)
if exist "%SystemRoot%\py.exe" (
  start "" "%SystemRoot%\py.exe" main.py
  exit /b 0
)
if exist "%LocalAppData%\Programs\Python\Launcher\py.exe" (
  start "" "%LocalAppData%\Programs\Python\Launcher\py.exe" main.py
  exit /b 0
)

rem 没有 Python 才用打包产物兜底（可能是旧版本；重新打包后才是最新）
if exist "dist\nanqi_schedule\nanqi_schedule.exe" (
  start "" "%~dp0dist\nanqi_schedule\nanqi_schedule.exe"
  exit /b 0
)

echo [失败] 没有可用的启动方式：缺少 .venv、py 启动器和 dist 打包产物。
echo 请先运行 一键发版.bat 打包，或安装 Python 后重试。
pause
exit /b 1
