<#
.SYNOPSIS
    Script de setup automático do ambiente para o Criador de VS & Separador com IA.
    Funciona tanto no PC de processamento (CPU/GPU) quanto no notebook da igreja.
#>

param(
    [switch]$UseCuda,
    [switch]$SkipModels
)

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"
$VenvDir = Join-Path $BackendDir ".venv"

Write-Host "=============================================" -ForegroundColor Cyan
Write-Host "  Setup Criador de VS & Separador com IA     " -ForegroundColor Cyan
Write-Host "=============================================" -ForegroundColor Cyan

# 1. Localizar Python 3.11
$PythonExe = $null
$Candidates = @(
    "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe",
    "C:\Program Files\Python311\python.exe",
    "C:\Python311\python.exe"
)
foreach ($c in $Candidates) {
    if (Test-Path $c) { $PythonExe = $c; break }
}
if (-not $PythonExe) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notmatch "WindowsApps") {
        $PythonExe = $cmd.Source
    }
}

if (-not $PythonExe) {
    Write-Host "Python 3.11 não encontrado. Instalando via winget..." -ForegroundColor Yellow
    winget install -e --id Python.Python.3.11 --silent --accept-package-agreements --accept-source-agreements
    foreach ($c in $Candidates) {
        if (Test-Path $c) { $PythonExe = $c; break }
    }
}

if (-not $PythonExe) {
    throw "Não foi possível localizar o Python 3.11 após a instalação. Reinicie o terminal e tente novamente."
}
Write-Host "[OK] Python: $PythonExe" -ForegroundColor Green

# 2. Verificar Node.js & FFmpeg
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    Write-Host "Node.js não encontrado no PATH atual. Verifique se já foi instalado e reinicie o terminal se necessário." -ForegroundColor Yellow
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "FFmpeg não encontrado no PATH atual. Verifique se já foi instalado e reinicie o terminal se necessário." -ForegroundColor Yellow
}

# 3. Criar venv Python
if (-not (Test-Path $VenvDir)) {
    Write-Host "Criando ambiente virtual em $VenvDir..." -ForegroundColor Cyan
    & $PythonExe -m venv $VenvDir
}

$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$VenvPip = Join-Path $VenvDir "Scripts\pip.exe"

Write-Host "Atualizando pip, setuptools e wheel..." -ForegroundColor Cyan
& $VenvPython -m pip install --upgrade pip setuptools wheel

# 4. Instalar PyTorch (CPU ou CUDA)
if ($UseCuda) {
    Write-Host "Instalando PyTorch com suporte CUDA 12.1..." -ForegroundColor Cyan
    & $VenvPip install torch torchaudio --index-url https://download.pytorch.org/whl/cu121
} else {
    Write-Host "Instalando PyTorch CPU (otimizado para 8 GB RAM sem GPU NVIDIA)..." -ForegroundColor Cyan
    & $VenvPip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
}

# 5. Instalar dependências Python
Write-Host "Instalando dependências do backend..." -ForegroundColor Cyan
& $VenvPip install -r (Join-Path $BackendDir "requirements.txt")

# Instalar Beat This! (sem puxar deps redundantes se possível)
Write-Host "Instalando Beat This! (CPJKU)..." -ForegroundColor Cyan
& $VenvPip install https://github.com/CPJKU/beat_this/archive/main.zip

# 6. Baixar modelos se não pulado
if (-not $SkipModels) {
    Write-Host "Baixando pesos dos modelos de IA e TTS PT-BR..." -ForegroundColor Cyan
    & $VenvPython (Join-Path $PSScriptRoot "download_models.py")
}

# 7. Instalar dependências do Frontend (se package.json existir)
$PackageJson = Join-Path $FrontendDir "package.json"
if ((Test-Path $PackageJson) -and (Get-Command npm -ErrorAction SilentlyContinue)) {
    Write-Host "Instalando dependências do frontend Electron/React..." -ForegroundColor Cyan
    Push-Location $FrontendDir
    npm.cmd install
    Pop-Location
}

Write-Host "=============================================" -ForegroundColor Green
Write-Host "  Setup concluído com sucesso!               " -ForegroundColor Green
Write-Host "=============================================" -ForegroundColor Green
