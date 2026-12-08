@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0" || goto :fail

set "RELEASE_VERSION=1.4.2"
if exist "%~dp0.venv\Scripts\python.exe" (
  set "PY=%~dp0.venv\Scripts\python.exe"
) else (
  set "PY=py"
)

echo 南七日程 %RELEASE_VERSION% 发版准备
"%PY%" -X utf8 -c "from nanqi import __version__; raise SystemExit(0 if __version__ == '%RELEASE_VERSION%' else '源码版本为 ' + __version__ + '，本次发版需要 %RELEASE_VERSION%。')" || goto :fail

echo.
echo [1/5] 检查测试和打包依赖
where node >nul 2>&1 || (
  echo 找不到 Node.js，无法运行 JavaScript 测试。
  goto :fail
)
"%PY%" -X utf8 -c "import pytest, PyInstaller, PySide6" >nul 2>&1 || (
  "%PY%" -X utf8 -m pip install -r requirements-lock.txt || goto :fail
)

echo.
echo [2/5] 运行 Python 测试
"%PY%" -X utf8 -m pytest tests -q || goto :fail

echo.
echo [3/5] 运行 JavaScript 测试
for %%F in (tests\js\*.test.cjs tests\test_*.cjs) do (
  node --test "%%F" || goto :fail
)

echo.
choice /c YN /n /m "[4/5] 运行真窗口冒烟测试？按 Y 运行，按 N 跳过。"
if errorlevel 3 goto :fail
if errorlevel 2 goto :build
if not errorlevel 1 goto :fail
"%PY%" -X utf8 tests\ui_smoke.py || goto :fail
"%PY%" -X utf8 tests\ui_v2_smoke.py || goto :fail
"%PY%" -X utf8 tests\ui_import_smoke.py || goto :fail
"%PY%" -X utf8 tests\ui_erc_api_smoke.py || goto :fail

:build
echo.
echo [5/5] 打包、自查并生成发布文件
"%PY%" -X utf8 packaging\prepare_release.py "%RELEASE_VERSION%" || goto :fail
echo.
pause
exit /b 0

:fail
echo.
echo 发版准备中止。请查看上方报错。
pause
exit /b 1
