<#
.SYNOPSIS
    Compila o backend Python (PyInstaller) + empacota o instalador Windows (.exe NSIS)
    e o pacote REAPER para instalar diretamente no notebook (ex: NOTE-LENOVO).
#>
$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"
$ResourcesDir = Join-Path $RootDir "resources"
$DistDir = Join-Path $RootDir "dist_igreja"

$env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")

Write-Host "1/4 Preparando recursos (FFmpeg + beat_this_final0.onnx)..." -ForegroundColor Cyan
$BinOut = Join-Path $ResourcesDir "bin"
$ModelsOut = Join-Path $ResourcesDir "models"
New-Item -ItemType Directory -Path $BinOut -Force | Out-Null
New-Item -ItemType Directory -Path $ModelsOut -Force | Out-Null

$FfmpegCmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($FfmpegCmd) {
    $FfmpegReal = (Get-Item $FfmpegCmd.Source).Target
    if (-not $FfmpegReal) { $FfmpegReal = $FfmpegCmd.Source }
    Copy-Item $FfmpegReal (Join-Path $BinOut "ffmpeg.exe") -Force
    Write-Host "[OK] FFmpeg copiado para resources/bin" -ForegroundColor Green
}

$BulldogOnnx = Join-Path $env:LOCALAPPDATA "Programs\Bulldog Detect BPM\beat_this_final0.onnx"
if (Test-Path $BulldogOnnx) {
    Copy-Item $BulldogOnnx (Join-Path $ModelsOut "beat_this_final0.onnx") -Force
    Write-Host "[OK] beat_this_final0.onnx copiado para resources/models" -ForegroundColor Green
}

$SamplesSrcRoot = Join-Path $RootDir "Click_and_Guide_Samples\Click and Guide Samples"
$SamplesOut = Join-Path $ResourcesDir "samples"
if (Test-Path $SamplesOut) { Remove-Item -Recurse -Force $SamplesOut }
foreach ($SubName in @("Portugese Guides", "Click Tracks")) {
    $SrcDir = Join-Path $SamplesSrcRoot $SubName
    $DstDir = Join-Path $SamplesOut $SubName
    if (Test-Path $SrcDir) {
        Get-ChildItem -Path $SrcDir -Recurse -Filter "*.wav" | Where-Object { $_.FullName -notmatch "__MACOSX" } | ForEach-Object {
            $Rel = $_.FullName.Substring($SrcDir.Length).TrimStart("\")
            $Target = Join-Path $DstDir $Rel
            $ParentDir = Split-Path -Parent $Target
            if (-not (Test-Path $ParentDir)) { New-Item -ItemType Directory -Path $ParentDir -Force | Out-Null }
            Copy-Item $_.FullName $Target -Force
        }
        Write-Host "[OK] Samples WAV copiados: $SubName" -ForegroundColor Green
    }
}

Write-Host "2/4 Compilando backend Python com PyInstaller..." -ForegroundColor Cyan
Push-Location $BackendDir
& ".\.venv\Scripts\pyinstaller.exe" --noconfirm --clean "worshipvs-backend.spec"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou." }
Pop-Location

Write-Host "3/4 Compilando frontend e gerando instalador Windows (.exe NSIS)..." -ForegroundColor Cyan
Push-Location $FrontendDir
npm.cmd run build
if ($LASTEXITCODE -ne 0) { throw "Build do frontend falhou." }
$env:CSC_IDENTITY_AUTO_DISCOVERY = "false"
npx.cmd electron-builder --win
if ($LASTEXITCODE -ne 0) { throw "electron-builder falhou." }
Pop-Location

Write-Host "4/4 Organizando pasta final de distribuição..." -ForegroundColor Cyan
if (Test-Path $DistDir) { Remove-Item -Recurse -Force $DistDir }
New-Item -ItemType Directory -Path $DistDir | Out-Null

$SetupExe = Get-ChildItem (Join-Path $FrontendDir "release") -Filter "*Setup*.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $SetupExe) {
    $SetupExe = Get-ChildItem (Join-Path $FrontendDir "release") -Filter "*.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
}
if ($SetupExe) {
    Copy-Item $SetupExe.FullName (Join-Path $DistDir $SetupExe.Name)
}
Copy-Item -Recurse (Join-Path $RootDir "reaper") (Join-Path $DistDir "REAPER_Pacote")

Write-Host "=============================================" -ForegroundColor Green
Write-Host "  Instalador pronto em: $DistDir" -ForegroundColor Green
Write-Host "=============================================" -ForegroundColor Green
