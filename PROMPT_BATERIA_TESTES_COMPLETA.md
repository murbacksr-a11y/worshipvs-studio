# Prompt Definitivo — Bateria de Testes & Certificação 100% (WorshipVS Studio)

> Copie e cole o bloco abaixo sempre que quiser certificar que **todo o WorshipVS Studio** (criação de VS, sincronização exata, leveza/fluidez sem engasgos, exportações e player ao vivo) está **100% funcional e otimizado**, gastando o mínimo possível de tokens.

---

## Prompt Pronto para Copiar e Colar (Modo Econômico)

```text
Você está trabalhando no projeto WorshipVS Studio (d:\Denis\PROJETOS\CRIADOR DE VS E SEPRARADOR DE AUDIOS).
Responda em Português-BR, economizando o máximo de tokens (NÃO leia arquivos grandes nem faça explorações amplas antes de rodar a bateria).

Execute imediatamente a bateria completa de certificação 100% em 1 único comando:
  backend\.venv\Scripts\python.exe scripts\certify_battery.py

Depois, leia APENAS o resumo em `logs/last_certification.json` e me entregue um parecer objetivo cobrindo os 7 Portões de Certificação:
1. [Assets, Modelos & Spec]: FFmpeg, beat_this_final0.onnx, Piper PT-BR, Kokoro, Multitracks Click/Guides e PyInstaller Spec OK.
2. [Criação de VS & Sincronização Amostra-a-Amostra]:
   - Silêncio inicial aparado sem cortar o ataque musical;
   - Contagem "Introdução ... 1, 2, 3, 4" cravando o Tempo 1 real exatamente no Click 1 após o "4" (erro < 25ms), mantendo viradas/pickups curtos nos tempos 3-4 da pré-contagem sem compassos quebrados;
   - Click contínuo sem nenhum buraco de 0.0s até o fim (Tempo 1 acentuado por padrão + opção uniforme no painel);
   - Intro vs Verso validado pelo stem vocal (`voz_principal.wav`) sem anúncio falso de "Verso" dentro da Introdução;
   - Mesma contagem exata de samples entre stems, `click.wav` e `voz_guia.wav`.
3. [Leveza & Fluidez em Tempo Real]:
   - Callback do `LiveAudioEngine` testado em 300 blocos consecutivos (Playback Normal, Loop, Modo Espontâneo com Pad Contínuo e Retorno à Seção) com latência P95 < 65% do orçamento de 23.2ms (zero NaN/overflow/xruns);
   - Buffers pré-alocados no Python, WebSocket a 12.5 Hz (80ms), `WaveformBars`/`GuideClickPanel`/`LyricsPdfPanel` memoizados com `React.memo`, e throttle de 120ms nos sliders do Mixer/Pad/MIDI.
4. [Transposição Tonal & Retempo]: Transposição (-6 a +6 st) mantendo `bateria.wav` 100% intacta.
5. [Todas as Exportações]: PDF da Banda (sem `FPDFException`), Pacote Portátil `.ZIP` via streaming (sem `WinError 5`), MP3 Split L/R 320 kbps (Instrumentos/Vozes/Backings), `.RPP` (com tratamento seguro caso REAPER esteja ausente) e `Exportar Tudo para Pasta`.
6. [Modo Palco, Remoto Wi-Fi, Setlist & MIDI]: `/remote`, Setlists com transição de Pad Contínuo e MIDI Learn / MIDI Out funcionais.
7. [Pytest Core & Build Vite/Electron]: 100% dos testes unitários + TypeScript/Vite compilados sem erros.

Se todos os 7 estágios retornarem PASSOU, apenas confirme o status de cada portão com os números medidos. Se algum estágio falhar, inspecione SOMENTE o módulo afetado com busca direcionada, corrija, e rode `scripts\certify_battery.py` novamente até obter 7/7 PASSOU.
```

---

## Comandos Rápidos de Referência

- **Bateria Completa de Certificação (7 Estágios + Métricas de Latência/Sincronização):**
  `backend\.venv\Scripts\python.exe scripts\certify_battery.py` *(ou via `scripts\full_health_audit.py --certify`)*
- **Auditoria Rápida (Assets + API + Pytest — ~60s):**
  `backend\.venv\Scripts\python.exe scripts\full_health_audit.py --quick`
- **Auditoria Completa (+ Build Frontend — ~90s):**
  `backend\.venv\Scripts\python.exe scripts\full_health_audit.py --full`
- **Gerar Novo Instalador Executável Windows (.EXE):**
  `powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1`
