@echo off
title WorshipVS Studio - Criador Profissional de VS
cd /d "%~dp0\frontend"
if not exist "node_modules" (
    echo Instalando dependencias do frontend...
    call npm install
)
echo Iniciando WorshipVS Studio...
call npm run dev
