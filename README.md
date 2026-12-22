# WorshipVS Studio

Criador profissional de **VS (Virtual Sound)**, separador multipista com **IA 100% offline** e **player ao vivo** para ministérios de louvor, desenvolvido em **Português-BR** (Python/FastAPI + React/TypeScript/Electron + integração REAPER).

---

## Principais Recursos

### 1. Criação Automática de VS (100% Offline)
- **Separação de até 8 Stems com IA** (`MDX-Net ONNX` + `HTDemucs 6s` + desdobramento espectral):
  - `Voz Principal`, `Backings`, `Bateria`, `Baixo`, `Guitarras`, `Violão`, `Teclados e Pads`, `Outros`.
  - Perfis disponíveis: **8 Canais (CPU Otimizado)** e **Modo Rápido (6 Canais)**.
- **Análise Musical:** detecção automática de **BPM** (Tempo Map dinâmico ou Grid Fixo), fórmula de compasso (`4/4`, `3/4`, `6/8`), tonalidade e estrutura de seções (`Intro`, `Verso`, `Pré-Refrão`, `Refrão`, `Ponte`, `Solo`, `Ministrando`, `Final`).
- **Click de Estúdio:** 9 timbres (incluindo `Ableton`, `Classic`, `Woodblock`, `Cowbell`, `Digital`, `Percussive`), subdivisões (`1x` a `4x`) e **Tempo 1 acentuado por padrão**.
- **Voz Guia Real (PT-BR):** padrão global **`multitracks_ptbr`** usando samples reais da pasta `Portugese Guides`:
  - **Pré-contagem de 2 compassos:** Compasso 1 = `"Introdução"` | Compasso 2 = `"1, 2, 3, 4"`.
  - **Seções numeradas:** usa arquivos numerados (`Verse 1..6`, `Chorus 1..4`, `Pre Chorus 1..4`, `Bridge 1..4`) com fallback automático para o genérico quando exceder.
  - **Sincronização cravada:** cada anúncio é ancorado no **Tempo 1 (`downbeat`) real do compasso anterior**, mesmo em músicas ao vivo com variação de BPM.
- **Fila Sequencial & Pré-Configuração em Lote:** importe múltiplas músicas de uma vez com fila protegida para PCs de 8 GB RAM, cancelamento seguro e normalização automática (`-1 dBFS`).
- **Transcrição de Letra:** `Whisper Medium` local + corretor ortográfico PT-BR e busca online opcional (`LRCLIB`).

### 2. Palco Ao Vivo & Qualidade Sonora
- **Streaming direto do disco** (baixo uso de RAM e callback em tempo real com latência média `< 2 ms`).
- **Roteamento Flexível:** `Split Igreja L/R` (Click + Guia em L / Banda em R), `ASIO Multicanal (4ch)` e `Ensaio Estéreo`.
- **Loops e Jumps sem estalo:** crossfade automático de `~10 ms` nas transições.
- **Modo Espontâneo:** anuncia `"Espontâneo, 1, 2, 3, 4"` e mantém apenas **Click + Pad Contínuo** no tom da música.
- **Pads Contínuos Integrados:** 5 modelos (`Warm Analog`, `Shimmer`, `Strings`, `Organ Swell`, `Ambient Drone`) em todos os 12 tons.
- **Controles de Encerramento:** **Fade Out suave (3s)** e **Auto-Pad no Final**.
- **EQ Master 3 Bandas + Limiter `-1 dBFS`:** aplicado na saída da Banda (`R`) com *fast-path* de custo zero em `0 dB`.
- **Controle Remoto Wi-Fi (`/remote`), Setlist, MIDI Learn e MIDI Out.**
- **Live Player Leve (`--player-only`):** modo enxuto exclusivo para tocar ao vivo.

### 3. Exportações Profissionais
- **MP3 Split L/R (320 kbps):** Instrumentos, Vozes e Backings.
- **PDF da Banda & PDF Único do Culto (Setlist):** mapa visual colorido, estrutura, compassos e letra sem erros de formatação.
- **Projeto REAPER (`.rpp`) e Pacote Portátil (`.zip`)** com scripts Lua integrados e streaming rápido sem arquivos temporários pesados.
- **Exportar Tudo (1 clique):** gera todos os arquivos em uma pasta escolhida via seletor nativo do Windows.

---

## Estrutura do Projeto

```text
├── backend/                     # API FastAPI, motor ao vivo, IA, exportadores e testes
│   ├── app/
│   │   ├── models/              # Modelos Pydantic (VSProject, Click, Guia, EQ, LiveState)
│   │   ├── services/            # stem_separator, music_analysis, guide_tts, live_engine, etc.
│   │   └── main.py              # Rotas REST + WebSocket (/ws) + Controle Remoto (/remote)
│   ├── tests/                   # Suite pytest (test_core_pipeline.py)
│   ├── run_backend.py           # Entrypoint + workers isolados + --verify-runtime
│   └── worshipvs-backend.spec   # Empacotamento PyInstaller (com torchvision nativo)
├── frontend/                    # React + Vite + Tailwind + Zustand + Electron
│   ├── electron/                # Main/Preload (app instalado isolado na porta 8766)
│   ├── build/installer.nsh      # Desinstalador NSIS com limpeza opcional de dados
│   └── src/                     # Interface Studio, Live Player, Mixer, Timeline e Modais
├── scripts/
│   ├── build_portable.ps1       # Build completo + gate --verify-runtime + instalador NSIS
│   ├── certify_battery.py       # Bateria de certificação de 7 estágios
│   ├── verify_and_fix_guide.py  # Auditoria e padronização geral da Voz Guia
│   ├── batch_plena_uncao.py     # Automação local em lote (sem consumo de tokens)
│   └── setup_env.ps1            # Configuração inicial do ambiente Python/Node
├── Iniciar_WorshipVS.bat        # Execução em modo Studio (porta 8765)
└── Iniciar_Live_Player.bat      # Execução em modo Live Player Leve
```

---

## Instalação e Execução (Desenvolvimento)

### Pré-requisitos
- Windows 10/11 (64-bit)
- Python 3.11+
- Node.js 18+
- FFmpeg no `PATH`

### Como rodar via código-fonte
1. Configure o ambiente (na primeira vez):
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\setup_env.ps1
   ```
2. Inicie o **WorshipVS Studio** completo (porta `8765`):
   ```bat
   Iniciar_WorshipVS.bat
   ```
   Ou inicie apenas o **Live Player Leve**:
   ```bat
   Iniciar_Live_Player.bat
   ```

> **Isolamento do Instalador:** a versão empacotada (`WorshipVS Studio Setup 1.0.0.exe`) roda isolada na porta **`8766`** e valida `is_frozen: true`, nunca se conectando ao servidor `.bat` de desenvolvimento (`8765`). Projetos do app instalado ficam em `%USERPROFILE%\Documents\WorshipVS\Projetos` e modelos baixados em `%LOCALAPPDATA%\WorshipVS\models`.

---

## Testes, Auditoria e Padronização

### Testes unitários (`pytest`)
```powershell
backend\.venv\Scripts\python.exe -m pytest backend\tests\test_core_pipeline.py -q
```

### Bateria completa de certificação (7 estágios)
```powershell
backend\.venv\Scripts\python.exe scripts\certify_battery.py
```

### Auditoria e padronização da Voz Guia em projetos existentes
```powershell
backend\.venv\Scripts\python.exe scripts\verify_and_fix_guide.py --all --fix
```

### Gerar o instalador Windows (`.exe` NSIS)
```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1
```
O script valida automaticamente:
1. Presença dos binários nativos de `torchvision` (`_C*.pyd`, `image*.pyd` e DLLs de imagem).
2. `worshipvs-backend.exe --verify-runtime` (`torch`, `torchaudio`, `torchvision::nms`, `MDXSeparator`, `demucs_infer`, `allin1_infer`, `faster_whisper`, `piper`, `kokoro_onnx`, `pedalboard`).
3. Ausência de qualquer `project.json` residual dentro dos recursos empacotados (garantindo instalação **100% zerada**).

O instalador final é gerado em `dist_igreja\WorshipVS Studio Setup 1.0.0.exe`.

---

## Nota sobre Arquivos Ignorados no Git

Modelos de IA (`models/`), samples proprietários (`Click_and_Guide_Samples/`), projetos locais (`projects/`), binários/instaladores (`dist_igreja/`, `*.exe`, `*.zip`) e arquivos de áudio (`*.wav`, `*.mp3`) são mantidos fora do repositório via `.gitignore`.
