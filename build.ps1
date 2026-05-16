# ===================================================
# build.ps1  --  StatusChecker EXE builder
# Usage:  .\build.ps1
# Output: dist\StatusChecker.exe
# ===================================================

Set-Location $PSScriptRoot
Write-Host ""
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  StatusChecker EXE Builder" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host ""

# ── Step 1: Check Python ──────────────────────────
Write-Host "[1/3] Checking Python..." -ForegroundColor Yellow
$pyver = python --version 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "  ERROR: Python not found in PATH" -ForegroundColor Red
    exit 1
}
Write-Host "  $pyver" -ForegroundColor Green

# ── Step 2: Install dependencies ──────────────────
Write-Host ""
Write-Host "[2/3] Installing dependencies..." -ForegroundColor Yellow
pip install --quiet --upgrade pyinstaller pillow customtkinter aiohttp aiohttp-socks pandas openpyxl xlrd stem requests certifi
if ($LASTEXITCODE -eq 0) {
    Write-Host "  All dependencies ready" -ForegroundColor Green
} else {
    Write-Host "  WARNING: Some packages may have failed -- continuing" -ForegroundColor Yellow
}

# ── Step 3: Build EXE ─────────────────────────────
Write-Host ""
if (Test-Path "icon.ico") {
    Write-Host "[3/3] Building EXE with PyInstaller  (icon.ico found)..." -ForegroundColor Yellow
} else {
    Write-Host "[3/3] Building EXE with PyInstaller  (no icon.ico -- EXE will use default icon)..." -ForegroundColor Yellow
}
Write-Host "  This may take 2-5 minutes..." -ForegroundColor Gray
Write-Host ""

pyinstaller StatusChecker.spec --clean --noconfirm

if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "  BUILD FAILED -- check errors above" -ForegroundColor Red
    exit 1
}

# ── Done ──────────────────────────────────────────
Write-Host ""
Write-Host "==========================================" -ForegroundColor Green
Write-Host "  BUILD SUCCESSFUL" -ForegroundColor Green
Write-Host "==========================================" -ForegroundColor Green
Write-Host ""

$exe = "dist\StatusChecker.exe"
if (Test-Path $exe) {
    $size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
    Write-Host "  Output : $((Resolve-Path $exe).Path)" -ForegroundColor Cyan
    Write-Host "  Size   : $size MB" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "  Keep these alongside the EXE:" -ForegroundColor Yellow
    Write-Host "    status-checker.py  (core logic -- must be next to EXE)" -ForegroundColor Gray
    Write-Host "    icon.ico           (window + taskbar icon)" -ForegroundColor Gray
    Write-Host "    config.json        (auto-created on first run)" -ForegroundColor Gray
    Write-Host ""
    $open = Read-Host "  Open dist folder? (y/n)"
    if ($open -eq "y") { explorer dist }
}
