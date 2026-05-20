# DHP Windows 构建脚本（PowerShell 版）
# 用法：右键 "用 PowerShell 运行"，或在终端 .\build\build.ps1

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

function Write-Step($msg) { Write-Host "`n=== $msg ===" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "  $msg" -ForegroundColor Green }
function Write-Warn($msg) { Write-Host "  $msg" -ForegroundColor Yellow }
function Write-Err($msg)  { Write-Host "  $msg" -ForegroundColor Red }

Write-Step "DHP Windows 构建"

# 1. 检查 Python
try {
    $pyver = (python --version) 2>&1
    Write-Ok "Python: $pyver"
} catch {
    Write-Err "找不到 python，请激活 venv 或装 Python 3.11"
    exit 1
}

# 2. 检查 / 装构建依赖
Write-Step "1/3 检查 Nuitka"
$hasNuitka = $false
try { python -c "import nuitka" 2>$null; if ($LASTEXITCODE -eq 0) { $hasNuitka = $true } } catch {}
if (-not $hasNuitka) {
    Write-Warn "首次构建，装 Nuitka + pywebview ..."
    python -m pip install --quiet nuitka ordered-set zstandard pywebview
}
Write-Ok "Nuitka 就绪"

# 3. 检查公钥
Write-Step "2/3 检查 license 公钥"
$pubArg = @()
if (Test-Path "build\keys\dhp_public.pem") {
    Write-Ok "启用 license 校验"
    $pubArg = @("--pubkey", "build\keys\dhp_public.pem")
} else {
    Write-Warn "未找到公钥（build\keys\dhp_public.pem），构建无 license 版本"
    Write-Warn "需要 license？先 python build\keygen.py"
}

# 4. 编译
Write-Step "3/3 调用 Nuitka（5-15 分钟）"
python build\build.py @pubArg
if ($LASTEXITCODE -ne 0) {
    Write-Err "构建失败"
    exit 1
}

# 5. 报告
$exe = "dist\dhp-app.exe"
if (Test-Path $exe) {
    $size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
    Write-Host "`n  ✓ 构建完成：$exe ($size MB)" -ForegroundColor Green
    Write-Host "    双击即可启动，首次启动会生成访问令牌到 %APPDATA%\dhp\token"
} else {
    Write-Err "没找到 $exe"
}
