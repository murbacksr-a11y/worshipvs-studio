import React from "react";
import {
  Play,
  Pause,
  Square,
  Repeat,
  ArrowRightCircle,
  Sparkles,
  Waves,
  Cable,
  Sliders,
  Volume2,
  Headphones,
  ArrowLeft,
} from "lucide-react";
import { api } from "../api/client";
import type {
  AudioDevice,
  ChannelMixerState,
  LivePlaybackState,
  PadCatalog,
  RoutingMode,
  SongSection,
  VSProject,
} from "../types/worshipvs";

interface Props {
  projects: VSProject[];
  activeProject: VSProject | null;
  playback: LivePlaybackState;
  peaks: Record<string, number>;
  padCatalog: PadCatalog | null;
  audioDevices: AudioDevice[];
  selectedDeviceId: number | null;
  isPlayerOnlyEnv?: boolean;
  midiCount: number;
  onSelectProject: (id: string) => Promise<void>;
  onPlaybackChange: (pb: LivePlaybackState) => void;
  onToggleSpontaneous: (targetSectionId?: string) => Promise<void>;
  onUpdatePad: (patch: { enabled?: boolean; model?: string; key?: string; volume?: number }) => Promise<void>;
  onUpdateMixer: (channels: ChannelMixerState[], routingMode?: RoutingMode) => Promise<void>;
  onSelectDevice: (id: number | null) => Promise<void>;
  onOpenMidiModal: () => void;
  onOpenExtrasModal: () => void;
  onExitPlayerMode: () => void;
}

function fmtTime(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export const LivePlayerView: React.FC<Props> = ({
  projects,
  activeProject,
  playback,
  peaks,
  padCatalog,
  audioDevices,
  selectedDeviceId,
  isPlayerOnlyEnv,
  midiCount,
  onSelectProject,
  onPlaybackChange,
  onToggleSpontaneous,
  onUpdatePad,
  onUpdateMixer,
  onSelectDevice,
  onOpenMidiModal,
  onOpenExtrasModal,
  onExitPlayerMode,
}) => {
  const readyProjects = projects.filter((p) => p.status === "pronto");
  const spState = playback.spontaneous_state;
  const isSpontActive = spState === "active";
  const isSpontCounting = spState === "counting_in";
  const isSpontExiting = spState === "exiting";

  const padModels = padCatalog?.models ?? [
    { id: "warm_analog", name: "Warm Analog Worship", description: "" },
    { id: "shimmer_worship", name: "Shimmer Atmosférico", description: "" },
    { id: "strings_orchestra", name: "Strings / Orquestra", description: "" },
    { id: "organ_swell", name: "Organ / B3 Swell", description: "" },
    { id: "ambient_drone", name: "Ambient Drone Suave", description: "" },
  ];
  const padKeys = padCatalog?.keys ?? [
    "C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B",
  ];

  const handleTogglePlay = async () => {
    const pb = playback.is_playing ? await api.livePause() : await api.livePlay();
    onPlaybackChange(pb);
  };

  const handleSection = async (sec: SongSection) => {
    if (spState !== "off") {
      await onToggleSpontaneous(sec.id);
      return;
    }
    if (playback.is_playing) {
      onPlaybackChange(await api.liveJumpSection(sec.id));
    } else {
      onPlaybackChange(await api.liveSeek(sec.start_sec));
    }
  };

  const setGroupVolume = (group: "click" | "voz_guia" | "banda" | "voz", val: number) => {
    if (!activeProject) return;
    const next = activeProject.channels.map((ch) => {
      if (group === "click" && ch.id === "click") return { ...ch, volume: val };
      if (group === "voz_guia" && ch.id === "voz_guia") return { ...ch, volume: val };
      if (group === "banda" && ch.category === "banda") return { ...ch, volume: val };
      if (group === "voz" && ch.category === "voz") return { ...ch, volume: val };
      return ch;
    });
    void onUpdateMixer(next);
  };

  const avgVol = (cat: "click" | "voz_guia" | "banda" | "voz"): number => {
    if (!activeProject) return 1.0;
    const list = activeProject.channels.filter((c) =>
      cat === "click" || cat === "voz_guia" ? c.id === cat : c.category === cat
    );
    if (!list.length) return 1.0;
    return list.reduce((acc, c) => acc + c.volume, 0) / list.length;
  };

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-stage-bg text-slate-100">
      {/* Barra Superior Compacta de Palco */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-stage-border bg-stage-panel px-4 py-2.5">
        <div className="flex items-center gap-3">
          {!isPlayerOnlyEnv && (
            <button
              onClick={onExitPlayerMode}
              className="flex items-center gap-1.5 rounded-lg border border-stage-border bg-stage-card px-3 py-1.5 text-xs font-semibold text-slate-300 hover:text-white"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Modo Completo
            </button>
          )}
          <div>
            <div className="flex items-center gap-2">
              <span className="inline-block h-2.5 w-2.5 rounded-full bg-emerald-400" />
              <h1 className="text-sm font-extrabold tracking-tight text-white">
                WorshipVS Live Player
              </h1>
              <span className="rounded bg-cyan-500/15 px-2 py-0.5 text-[10px] font-bold text-cyan-300">
                MODO PALCO LEVE
              </span>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {activeProject && (
            <div className="flex items-center gap-1 rounded-lg border border-stage-border bg-stage-bg p-1">
              <button
                onClick={() => void onUpdateMixer(activeProject.channels, "split_lr")}
                className={`rounded px-2 py-1 text-[11px] font-semibold ${
                  activeProject.routing_mode === "split_lr"
                    ? "bg-cyan-500 text-slate-950"
                    : "text-slate-300"
                }`}
              >
                <Headphones className="mr-1 inline h-3 w-3" /> Split L/R
              </button>
              <button
                onClick={() => void onUpdateMixer(activeProject.channels, "asio_multichannel")}
                className={`rounded px-2 py-1 text-[11px] font-semibold ${
                  activeProject.routing_mode === "asio_multichannel"
                    ? "bg-cyan-500 text-slate-950"
                    : "text-slate-300"
                }`}
              >
                ASIO 4ch
              </button>
              <button
                onClick={() => void onUpdateMixer(activeProject.channels, "stereo_mix")}
                className={`rounded px-2 py-1 text-[11px] font-semibold ${
                  activeProject.routing_mode === "stereo_mix"
                    ? "bg-cyan-500 text-slate-950"
                    : "text-slate-300"
                }`}
              >
                Estéreo
              </button>
            </div>
          )}

          <select
            value={selectedDeviceId ?? ""}
            onChange={(e) =>
              void onSelectDevice(e.target.value === "" ? null : Number(e.target.value))
            }
            className="max-w-[210px] rounded-lg border border-stage-border bg-stage-bg px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">Saída Padrão do Windows</option>
            {audioDevices.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name} ({d.channels}ch)
              </option>
            ))}
          </select>

          <button
            onClick={onOpenExtrasModal}
            className="flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-bold text-emerald-300 hover:bg-emerald-500/20"
          >
            Setlist / Wi-Fi / Telão
          </button>

          <button
            onClick={onOpenMidiModal}
            className="flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3 py-1.5 text-xs font-bold text-cyan-300 hover:bg-cyan-500/20"
          >
            <Cable className="h-3.5 w-3.5" />
            MIDI ({midiCount})
          </button>
        </div>
      </header>

      <div className="grid flex-1 grid-cols-1 overflow-hidden lg:grid-cols-12">
        {/* Esquerda: Setlist / Músicas Prontas */}
        <aside className="flex flex-col border-r border-stage-border bg-stage-panel/70 p-3 lg:col-span-3 overflow-y-auto">
          <div className="mb-2 text-[11px] font-bold uppercase tracking-wider text-slate-400">
            Músicas Prontas ({readyProjects.length})
          </div>
          {readyProjects.length === 0 ? (
            <div className="rounded-xl border border-dashed border-stage-border p-4 text-center text-xs text-slate-500">
              Nenhum VS pronto ainda. Processe uma música no WorshipVS Studio completo.
            </div>
          ) : (
            <div className="space-y-1.5">
              {readyProjects.map((p, i) => {
                const selected = activeProject?.id === p.id;
                return (
                  <button
                    key={p.id}
                    onClick={() => void onSelectProject(p.id)}
                    className={`flex w-full items-center justify-between rounded-xl border p-3 text-left transition ${
                      selected
                        ? "border-cyan-400 bg-cyan-500/15 shadow"
                        : "border-stage-border bg-stage-card/60 hover:bg-stage-card"
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="truncate text-sm font-bold text-white">
                        {i + 1}. {p.name}
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-400">
                        Tom <strong className="text-cyan-300">{p.analysis.musical_key}</strong> •{" "}
                        {p.analysis.bpm_mean.toFixed(0)} BPM • {p.analysis.time_signature}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </aside>

        {/* Centro: Transporte Gigante + Botão Espontâneo + Mapa de Seções */}
        <section className="flex flex-col overflow-y-auto p-4 lg:col-span-6">
          {!activeProject ? (
            <div className="flex h-full items-center justify-center text-sm text-slate-400">
              Selecione uma música ao lado para tocar ao vivo.
            </div>
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-stage-border bg-stage-panel p-4">
                <div>
                  <h2 className="text-lg font-extrabold text-white">{activeProject.name}</h2>
                  <div className="font-mono text-xs text-slate-400">
                    {fmtTime(playback.position_sec)} / {fmtTime(activeProject.analysis.duration_sec)} •
                    Compasso <strong className="text-amber-300">{playback.current_bar}.{playback.current_beat}</strong> •{" "}
                    {activeProject.analysis.bpm_mean.toFixed(1)} BPM • Tom{" "}
                    <strong className="text-cyan-300">{activeProject.analysis.musical_key}</strong>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    onClick={() => void handleTogglePlay()}
                    className={`flex items-center gap-2 rounded-xl px-5 py-3 text-sm font-extrabold transition ${
                      playback.is_playing
                        ? "bg-amber-500 text-slate-950 hover:bg-amber-400"
                        : "bg-emerald-500 text-slate-950 hover:bg-emerald-400"
                    }`}
                  >
                    {playback.is_playing ? <Pause className="h-5 w-5" /> : <Play className="h-5 w-5" />}
                    {playback.is_playing ? "PAUSAR" : "PLAY"}
                  </button>

                  <button
                    onClick={async () => onPlaybackChange(await api.liveFadeStop(3.0, false))}
                    disabled={!playback.is_playing}
                    title="Encerra o louvor baixando o volume suavemente em 3 segundos"
                    className={`flex items-center gap-1.5 rounded-xl border px-3.5 py-3 text-sm font-bold transition disabled:opacity-40 ${
                      playback.fade_out_active
                        ? "animate-pulse border-amber-400 bg-amber-500/20 text-amber-200"
                        : "border-stage-border bg-stage-card text-slate-200 hover:border-amber-400 hover:text-amber-200"
                    }`}
                  >
                    Fade 3s
                  </button>

                  <button
                    onClick={async () =>
                      onPlaybackChange(await api.liveAutoPad(!playback.auto_pad_on_end))
                    }
                    title="Assume automaticamente o Pad Contínuo no tom da música quando ela chegar ao final"
                    className={`flex items-center gap-1.5 rounded-xl border px-3 py-3 text-xs font-bold transition ${
                      playback.auto_pad_on_end
                        ? "border-emerald-400 bg-emerald-500/20 text-emerald-200"
                        : "border-stage-border bg-stage-card text-slate-300 hover:text-white"
                    }`}
                  >
                    Auto-Pad {playback.auto_pad_on_end ? "ON" : "OFF"}
                  </button>

                  <button
                    onClick={async () => onPlaybackChange(await api.liveStop())}
                    className="flex items-center gap-1.5 rounded-xl border border-stage-border bg-stage-card px-4 py-3 text-sm font-bold text-slate-200 hover:bg-slate-700"
                  >
                    <Square className="h-4 w-4" /> STOP
                  </button>

                  <button
                    onClick={() => void onToggleSpontaneous()}
                    className={`flex items-center gap-2 rounded-xl px-5 py-3 text-sm font-extrabold shadow-lg transition ${
                      isSpontActive
                        ? "animate-pulse bg-purple-600 text-white ring-2 ring-purple-300"
                        : isSpontCounting || isSpontExiting
                        ? "animate-pulse bg-amber-500 text-slate-950"
                        : "border border-purple-400/50 bg-purple-500/20 text-purple-200 hover:bg-purple-500/35"
                    }`}
                  >
                    <Sparkles className="h-4 w-4" />
                    {isSpontActive
                      ? "ESPONTÂNEO ATIVO (Click + Pad) — Voltar VS"
                      : isSpontCounting
                      ? "Contando 1–4 p/ Espontâneo..."
                      : isSpontExiting
                      ? "Contando 1–4 p/ Voltar..."
                      : "ESPONTÂNEO (Click + Pad)"}
                  </button>
                </div>
              </div>

              {playback.loop_enabled && (
                <button
                  onClick={async () => onPlaybackChange(await api.liveExitLoop())}
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-rose-600 py-3 text-sm font-bold text-white hover:bg-rose-500"
                >
                  <ArrowRightCircle className="h-5 w-5" />
                  SAIR DO LOOP ATUAL (x{playback.loop_count + 1})
                </button>
              )}

              {/* Grid de Seções Grandão p/ Palco */}
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                {activeProject.sections.map((sec, idx) => {
                  const isCurrent = playback.current_section_id === sec.id && spState === "off";
                  const isLoop = playback.loop_enabled && playback.loop_section_id === sec.id;
                  return (
                    <div
                      key={sec.id}
                      onClick={() => void handleSection(sec)}
                      style={{ borderColor: isCurrent ? "#fff" : sec.color_hex }}
                      className={`cursor-pointer rounded-2xl border-2 p-3.5 transition ${
                        isLoop
                          ? "bg-rose-950/70 ring-2 ring-rose-500"
                          : isCurrent
                          ? "bg-slate-800"
                          : "bg-stage-panel hover:bg-stage-card"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="rounded bg-stage-bg px-1.5 py-0.5 font-mono text-xs text-slate-400">
                            {idx + 1}
                          </span>
                          <span className="text-base font-extrabold text-white">{sec.name}</span>
                        </div>
                        <button
                          onClick={async (e) => {
                            e.stopPropagation();
                            onPlaybackChange(await api.liveToggleLoop(sec.id));
                          }}
                          className={`rounded-lg px-2.5 py-1 text-xs font-bold ${
                            isLoop
                              ? "bg-rose-500 text-white"
                              : "bg-stage-bg text-slate-300 hover:bg-cyan-500 hover:text-slate-950"
                          }`}
                        >
                          <Repeat className="mr-1 inline h-3 w-3" />
                          Loop
                        </button>
                      </div>
                      <div className="mt-1 text-xs text-slate-400">
                        {isSpontActive
                          ? "Clique p/ contar 1-4 e voltar aqui"
                          : `Comp. ${sec.start_bar}–${sec.end_bar} • ${fmtTime(sec.start_sec)}`}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </section>

        {/* Direita: Pad Contínuo Multi-Timbres + Faders de Palco */}
        <aside className="flex flex-col gap-4 border-l border-stage-border bg-stage-panel/70 p-4 lg:col-span-3 overflow-y-auto">
          {/* Painel Pad Contínuo */}
          <div className="rounded-2xl border border-purple-500/35 bg-stage-card/80 p-3.5">
            <div className="mb-2.5 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Waves className="h-4 w-4 text-purple-400" />
                <span className="text-xs font-extrabold uppercase text-white">Pad Contínuo</span>
              </div>
              <button
                onClick={() => void onUpdatePad({ enabled: !playback.pad_enabled })}
                className={`rounded-lg px-3 py-1 text-xs font-bold transition ${
                  playback.pad_enabled
                    ? "bg-purple-500 text-white"
                    : "bg-stage-bg text-slate-300 hover:text-white"
                }`}
              >
                {playback.pad_enabled ? "LIGADO" : "DESLIGADO"}
              </button>
            </div>

            <div className="space-y-2.5">
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">Modelo / Timbre do Pad</label>
                <select
                  value={playback.pad_model}
                  onChange={(e) => void onUpdatePad({ model: e.target.value })}
                  className="w-full rounded-lg border border-stage-border bg-stage-bg px-2.5 py-1.5 text-xs text-white"
                >
                  {padModels.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="mb-1 block text-[11px] text-slate-400">Tom do Pad</label>
                  <select
                    value={playback.pad_key}
                    onChange={(e) => void onUpdatePad({ key: e.target.value })}
                    className="w-full rounded-lg border border-stage-border bg-stage-bg px-2 py-1.5 text-xs font-bold text-cyan-300"
                  >
                    {padKeys.map((k) => (
                      <option key={k} value={k}>
                        Tom {k}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] text-slate-400">
                    Volume ({Math.round(playback.pad_volume * 100)}%)
                  </label>
                  <input
                    type="range"
                    min="0"
                    max="1.4"
                    step="0.02"
                    value={playback.pad_volume}
                    onChange={(e) => void onUpdatePad({ volume: parseFloat(e.target.value) })}
                    className="mt-1.5 w-full accent-purple-400"
                  />
                </div>
              </div>
            </div>
          </div>

          {/* Faders de Palco */}
          {activeProject && (
            <div className="rounded-2xl border border-stage-border bg-stage-card/80 p-3.5 space-y-3">
              <div className="flex items-center gap-2 text-xs font-extrabold uppercase text-white">
                <Sliders className="h-4 w-4 text-cyan-400" /> Mix Rápido de Palco
              </div>

              {(
                [
                  { id: "click", label: "Click / Metrônomo (L)", color: "accent-amber-400" },
                  { id: "voz_guia", label: "Voz Guia PT-BR (L)", color: "accent-cyan-400" },
                  { id: "banda", label: "Banda / Instrumentos (R)", color: "accent-emerald-400" },
                  { id: "voz", label: "Vozes / Backings (R)", color: "accent-pink-400" },
                ] as const
              ).map((g) => {
                const v = avgVol(g.id);
                const pk = peaks[g.id] ?? 0;
                return (
                  <div key={g.id}>
                    <div className="mb-1 flex items-center justify-between text-[11px]">
                      <span className="font-semibold text-slate-200">{g.label}</span>
                      <span className="font-mono text-slate-400">{Math.round(v * 100)}%</span>
                    </div>
                    <input
                      type="range"
                      min="0"
                      max="1.4"
                      step="0.02"
                      value={v}
                      onChange={(e) => setGroupVolume(g.id, parseFloat(e.target.value))}
                      className={`w-full ${g.color}`}
                    />
                    <div className="mt-0.5 h-1 w-full overflow-hidden rounded-full bg-stage-bg">
                      <div
                        style={{ width: `${Math.min(100, pk * 100)}%` }}
                        className="h-full bg-cyan-400/80 transition-all duration-75"
                      />
                    </div>
                  </div>
                );
              })}

              <div className="pt-1 text-[10px] text-slate-400 flex items-center gap-1">
                <Volume2 className="h-3 w-3" /> Atalhos: Espaço Play • E Espontâneo • 1–9 Seções
              </div>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
};
