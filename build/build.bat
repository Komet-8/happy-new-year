@echo off
REM ==========================================================
REM   DHP Windows 一键构建脚本
REM   - 双击运行
REM   - 在你已有的 venv 里跑（确保 venv 已激活，或在脚本里手动 set）
REM   - 输出：dist\dhp-app.exe
REM ==========================================================
setlocal enabledelayedexpansion

echo.
echo === DHP Windows 构建脚本 ===
echo.

REM 切到仓库根目录（脚本所在目录的父目录）
cd /d "%~dp0\.."

REM 检查 Python
where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 找不到 python.exe，请确认已激活 venv 或安装了 Python 3.11
    pause
    exit /b 1
)

REM 检查并安装构建工具
echo [1/4] 检查构建依赖...
python -c "import nuitka" 2>nul
if errorlevel 1 (
    echo     首次构建，安装 Nuitka + pywebview ...
    python -m pip install --quiet nuitka ordered-set zstandard pywebview
    if errorlevel 1 (
        echo [错误] 依赖安装失败
        pause
        exit /b 1
    )
)

REM 检查公钥是否存在
set PUBKEY_ARG=
if exist build\keys\dhp_public.pem (
    echo [2/4] 找到公钥，将启用 license 校验
    set PUBKEY_ARG=--pubkey build\keys\dhp_public.pem
) else (
    echo [2/4] 未找到 build\keys\dhp_public.pem
    echo     当前构建不带 license（任何机器可运行）
    echo     若需要 license 保护：先运行 python build\keygen.py
)

REM 跑构建
echo [3/4] 调用 Nuitka 编译（5-15 分钟）...
python build\build.py %PUBKEY_ARG%
if errorlevel 1 (
    echo [错误] 构建失败，看上面的报错
    pause
    exit /b 1
)

REM 输出位置
echo.
echo [4/4] 构建完成。
echo.
if exist dist\dhp-app.exe (
    echo  → dist\dhp-app.exe
    for %%I in (dist\dhp-app.exe) do echo    大小：%%~zI bytes
) else (
    echo  ⚠ 没找到 dist\dhp-app.exe，请查看 build 输出
)
echo.
pause
