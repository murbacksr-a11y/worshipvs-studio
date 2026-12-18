# Prompt Evolutivo — WorshipVS Studio (Futuras Melhorias com Economia de Tokens)

Use este prompt em novas conversas quando quiser evoluir o **WorshipVS Studio** mantendo estabilidade total, baixo consumo de CPU/RAM e economia máxima de tokens:

```text
Você vai evoluir o WorshipVS Studio no workspace d:\Denis\PROJETOS\CRIADOR DE VS E SEPRARADOR DE AUDIOS.

REGRAS DE ECONOMIA E SEGURANÇA:
1. Leia apenas os arquivos estritamente necessários para a tarefa (use grep/Select-String antes de abrir arquivos inteiros).
2. NUNCA apague nem modifique projetos salvos da igreja em projects/ (ex.: projects/a58f867f7d).
3. Preserve o padrão de leveza do LiveAudioEngine: zero alocações pesadas no _audio_callback, WebSocket em ~12.5 Hz e Fast-Path quando EQ Master está em 0 dB.
4. Após editar o backend, execute sempre:
   backend\.venv\Scripts\python.exe -m pytest backend\tests\test_core_pipeline.py -q
   backend\.venv\Scripts\python.exe scripts\certify_battery.py
5. Após editar o frontend, execute:
   cd frontend; cmd /c npm run build
6. Se for gerar novo instalador para o PC da igreja:
   powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1

IDEIAS DE PRÓXIMAS EVOLUÇÕES (OPCIONAL):
- Sincronização de Letra no Palco com destaque palavra-a-palavra ou linha-a-linha em tempo real usando timestamps do Whisper.
- Suporte a atalhos de Pedal MIDI USB / Teclado mapeáveis pelo usuário (Play/Pause, Fade-Out, Próxima Seção, Loop, Espontâneo).
- Modo Dark/High-Contrast otimizado para telas sob luz forte de palco.
- Exportação de Stems individuais em FLAC/WAV compactado para backup em nuvem da igreja.

Descreva brevemente o plano (3-5 linhas) e execute a melhoria solicitada abaixo:
[DESCREVA AQUI SUA NOVA MELHORIA]
```
