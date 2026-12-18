"""Página web leve e responsiva (/remote) para Controle Remoto do WorshipVS via Wi-Fi no celular/tablet."""

REMOTE_HTML = """<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no" />
  <title>WorshipVS Remoto — Controle de Palco</title>
  <style>
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; }
    body { margin: 0; background: #090d16; color: #f1f5f9; padding: 14px; }
    .card { background: #111827; border: 1px solid #253147; border-radius: 16px; padding: 14px; margin-bottom: 12px; }
    .row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; justify-content: space-between; }
    h1 { font-size: 17px; margin: 0; color: #22d3ee; }
    .meta { font-family: monospace; font-size: 13px; color: #94a3b8; margin-top: 4px; }
    .btn { border: none; border-radius: 12px; padding: 13px 16px; font-weight: 800; font-size: 14px; cursor: pointer; color: #090d16; flex: 1; min-width: 90px; }
    .btn-play { background: #10b981; }
    .btn-pause { background: #f59e0b; }
    .btn-stop { background: #334155; color: #f8fafc; }
    .btn-spont { background: #7c3aed; color: #ffffff; width: 100%; margin-top: 8px; font-size: 15px; }
    .btn-spont.active { background: #ec4899; animation: pulse 1.2s infinite; }
    .btn-loop { background: #e11d48; color: #fff; width: 100%; margin-top: 8px; }
    .grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }
    .sec { background: #1e293b; border: 2px solid #334155; border-radius: 12px; padding: 12px; color: #fff; text-align: left; cursor: pointer; }
    .sec.current { border-color: #ffffff; background: #0f172a; }
    .sec-name { font-weight: 800; font-size: 14px; }
    .sec-sub { font-size: 11px; color: #94a3b8; margin-top: 2px; }
    select { width: 100%; padding: 10px; border-radius: 10px; background: #090d16; color: #fff; border: 1px solid #334155; font-size: 14px; }
    @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.75} }
  </style>
</head>
<body>
  <div class="card">
    <div class="row">
      <h1>WorshipVS Remoto</h1>
      <span id="statusBadge" style="font-size:11px;color:#34d399;">Conectando...</span>
    </div>
    <div id="songMeta" class="meta">Carregando músicas...</div>
  </div>

  <div class="card">
    <select id="songSelect" onchange="loadSong(this.value)"></select>
  </div>

  <div class="card">
    <div class="row">
      <button id="playBtn" class="btn btn-play" onclick="togglePlay()">PLAY</button>
      <button class="btn btn-stop" onclick="post('/api/live/fade-stop', {duration_sec: 3.0, keep_pad: false})">FADE 3s</button>
      <button class="btn btn-stop" onclick="post('/api/live/stop')">STOP</button>
      <button class="btn btn-stop" onclick="togglePad()">PAD: <span id="padLbl">OFF</span></button>
    </div>
    <button id="autoPadBtn" class="btn btn-stop" style="width:100%;margin-top:8px;font-size:12px;" onclick="toggleAutoPad()">
      AUTO-PAD NO FINAL: <span id="autoPadLbl">OFF</span>
    </button>
    <button id="spontBtn" class="btn btn-spont" onclick="post('/api/live/spontaneous', {action:'toggle'})">
      ESPONTÂNEO (Click + Pad)
    </button>
    <button id="loopExitBtn" class="btn btn-loop" style="display:none" onclick="post('/api/live/exit-loop')">
      SAIR DO LOOP ATUAL
    </button>
  </div>

  <div class="card">
    <div style="font-size:12px;font-weight:700;color:#94a3b8;margin-bottom:8px;">SEÇÕES DO LOUVOR</div>
    <div id="secGrid" class="grid"></div>
  </div>

  <script>
    let state = { is_playing: false, pad_enabled: false, spontaneous_state: 'off', current_section_id: null };
    let projects = [];
    let currentProj = null;

    async function post(url, body) {
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: body ? JSON.stringify(body) : undefined,
      });
      if (res.ok) applyState(await res.json());
    }

    function togglePlay() {
      post(state.is_playing ? '/api/live/pause' : '/api/live/play');
    }

    function togglePad() {
      post('/api/live/pad', { enabled: !state.pad_enabled });
    }

    function toggleAutoPad() {
      post('/api/live/auto-pad', { enabled: !state.auto_pad_on_end });
    }

    async function loadSong(id) {
      if (!id) return;
      await post('/api/live/load/' + id);
      currentProj = projects.find(p => p.id === id) || null;
      renderSections();
    }

    function applyState(st) {
      if (!st) return;
      state = st;
      const pb = document.getElementById('playBtn');
      pb.textContent = st.is_playing ? 'PAUSAR' : 'PLAY';
      pb.className = 'btn ' + (st.is_playing ? 'btn-pause' : 'btn-play');
      document.getElementById('padLbl').textContent = st.pad_enabled ? ('ON (' + st.pad_key + ')') : 'OFF';
      document.getElementById('autoPadLbl').textContent = st.auto_pad_on_end ? 'ON' : 'OFF';

      const sb = document.getElementById('spontBtn');
      sb.className = 'btn btn-spont' + (st.spontaneous_state !== 'off' ? ' active' : '');
      sb.textContent = st.spontaneous_state === 'active'
        ? 'ESPONTÂNEO ATIVO — TOQUE P/ VOLTAR'
        : (st.spontaneous_state === 'counting_in' ? 'CONTANDO 1-4...' : 'ESPONTÂNEO (Click + Pad)');

      document.getElementById('loopExitBtn').style.display = st.loop_enabled ? 'block' : 'none';
      if (currentProj) {
        document.getElementById('songMeta').textContent =
          currentProj.name + ' • Comp. ' + st.current_bar + '.' + st.current_beat +
          ' • Tom ' + currentProj.analysis.musical_key + ' (' + currentProj.analysis.bpm_mean.toFixed(0) + ' BPM)';
      }
      renderSections();
    }

    function jumpSec(id) {
      post('/api/live/jump/' + id);
    }

    function renderSections() {
      const g = document.getElementById('secGrid');
      if (!currentProj) { g.innerHTML = ''; return; }
      g.innerHTML = currentProj.sections.map(s => {
        const cur = state.current_section_id === s.id ? ' current' : '';
        return '<button class="sec' + cur + '" data-id="' + s.id + '" style="border-color:' + (cur ? '#fff' : s.color_hex) + '" onclick="jumpSec(this.dataset.id)">' +
          '<div class="sec-name">' + s.name + '</div>' +
          '<div class="sec-sub">Comp. ' + s.start_bar + '-' + s.end_bar + '</div></button>';
      }).join('');
    }

    async function init() {
      const res = await fetch('/api/projects');
      projects = (await res.json()).filter(p => p.status === 'pronto');
      const sel = document.getElementById('songSelect');
      sel.innerHTML = projects.map(p => '<option value="' + p.id + '">' + p.name + ' (' + p.analysis.musical_key + ')</option>').join('');
      if (projects.length > 0) {
        currentProj = projects[0];
        renderSections();
      }
      const stRes = await fetch('/api/live/state');
      if (stRes.ok) applyState((await stRes.json()).playback);

      const proto = location.protocol === 'https:' ? 'wss://' : 'ws://';
      const ws = new WebSocket(proto + location.host + '/ws');
      ws.onopen = () => document.getElementById('statusBadge').textContent = 'Wi-Fi Conectado';
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === 'live_tick') applyState(msg.playback);
        } catch {}
      };
      ws.onclose = () => document.getElementById('statusBadge').textContent = 'Reconectando...';
    }
    init();
  </script>
</body>
</html>
"""
