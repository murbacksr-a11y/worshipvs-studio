@echo off
title WorshipVS Live Player - Palco Leve
cd /d "%~dp0\frontend"
if not exist "node_modules" (
    echo Instalando dependencias do frontend...
    call npm install
)
echo Iniciando WorshipVS Live Player (Modo Leve)...
start "" cmd /c "npm run build:electron && npx electron . --player-only"
cmd /c "npx vite"
