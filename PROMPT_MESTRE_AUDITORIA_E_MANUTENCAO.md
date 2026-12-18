# Prompt Mestre — Auditoria, Manutenção e Criação de VS (WorshipVS Studio)

> Copie e cole o bloco abaixo sempre que abrir uma nova conversa para economizar até **80% de tokens** mantendo qualidade máxima.

---

```text
Você está trabalhando no projeto WorshipVS Studio (d:\Denis\PROJETOS\CRIADOR DE VS E SEPRARADOR DE AUDIOS).
Responda sempre em Português-BR e siga estas regras de economia de tokens:
1. NÃO leia arquivos inteiros nem faça várias explorações soltas no início: comece executando apenas `backend\.venv\Scripts\python.exe scripts/full_health_audit.py --quick` (ou `--full` após edições).
2. Leia apenas trechos pontuais necessários com `rg`/`Select-String` + `read_file` com faixa de linhas.
3. Antes de responder ou encerrar alterações, garanta que as 6 travas críticas estão intactas:
   - [Click Contínuo & Tempo 1]: `ClickConfig.accent_first_beat` (padrão `True`: Tempo 1 acentuado em `accents` e tempos 2-4 em `quarter`; se `False`, todos uniformes). Click sem lacunas de `0.0s` até o fim da música, inclusive após pré-contagem e no Modo Espontâneo (`live_engine.py`).
   - [Tempo 1 Cravado na Pré-Contagem]: `prepend_count_in_to_audio_files` (`grid_aligner.py`) crava o `first_db` (Tempo 1 real) exatamente em `target_entry_sec` (Click 1 logo após `"1, 2, 3, 4"`), preservando viradas/pickups curtas sobre o final da contagem sem criar compassos quebrados.
   - [Intro vs Verso Blindado]: `analyze_song_structure` (`music_analysis.py`) valida atividade vocal sustentada em `stems/voz_principal.wav`, impede que trechos instrumentais iniciais virem `Verso` falso, funde Intros consecutivas e usa o helper único `should_announce_section_cue` (`guide_tts.py` + `reaper_exporter.py`).
   - [Separação 8 / 6 Canais]: Máxima Separação (`cpu_otimizado` / `maxima_fidelidade` = 8 stems com Demucs + Roformer) e Modo Rápido (`rapido` = 6 stems em ~5–6 min).
   - [Transposição & Tom]: `pitch_tempo_processor.py` transpõe harmônicos (-6 a +6 st) preservando `bateria.wav` intacta e atualizando o Tom no PDF/Timeline.
   - [Palco & Automação]: Live Player leve (`Iniciar_Live_Player.bat` / `--player-only`), Botão Espontâneo (anúncio Piper PT-BR + `"1, 2, 3, 4"` no BPM + Click + Pad contínuo 5 timbres/12 tons), Setlist com QR Wi-Fi (`/remote`), MIDI Learn e MIDI Out.

Minha solicitação para esta sessão é:
[DESCREVA AQUI O QUE DESEJA AJUSTAR, TESTAR OU CRIAR]
```

---

## Comandos Diretos de Diagnóstico (1 Clique)

- **Auditoria rápida (Assets + API + Pytest Core — ~60s):**
  `backend\.venv\Scripts\python.exe scripts/full_health_audit.py --quick`
- **Auditoria completa (+ Build TypeScript/Vite — ~90s):**
  `backend\.venv\Scripts\python.exe scripts/full_health_audit.py --full`
- **Subir apenas o Live Player de Palco:**
  `Iniciar_Live_Player.bat`
