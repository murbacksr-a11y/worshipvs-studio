import React, { useState } from "react";
import {
  Play,
  Pause,
  Square,
  Repeat,
  ArrowRightCircle,
  Edit3,
  Check,
  Plus,
  Trash2,
  Crosshair,
  Sparkles,
  Waves,
} from "lucide-react";
import { api } from "../api/client";
import type {
  LivePlaybackState,
  PadCatalog,
  SectionType,
  SongSection,
  VSProject,
} from "../types/worshipvs";

interface Props {
  project: VSProject;
  playback: LivePlaybackState;
  padCatalog: PadCatalog | null;
  onPlaybackChange: (pb: LivePlaybackState) => void;
  onToggleSpontaneous: (targetSectionId?: string) => Promise<void>;
  onUpdatePad: (patch: { enabled?: boolean; model?: string; key?: string; volume?: number }) => Promise<void>;
  onSaveSections: (sections: SongSection[]) => Promise<void>;
  onProjectReloaded?: (proj: VSProject) => void;
}

const SECTION_TYPES: SectionType[] = [
  "Intro",
  "Verso",
  "Pré-Refrão",
  "Refrão",
  "Ponte",
  "Solo",
  "Ministrando",
  "Final",
];

const SECTION_COLOR_MAP: Record<SectionType, string> = {
  Intro: "#64748B",
  Verso: "#3B82F6",
  "Pré-Refrão": "#F59E0B",
  Refrão: "#EF4444",
  Ponte: "#8B5CF6",
  Solo: "#EC4899",
  Ministrando: "#10B981",
  Final: "#06B6D4",
};

function formatTime(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

const WaveformBars = React.memo(({ peaks }: { peaks: number[] }) => {
  const bars = peaks.length ? peaks : new Array(120).fill(0.2);
  return (
    <div className="relative z-10 flex h-full items-center gap-[1px] px-1">
      {bars.map((pk, i) => (
        <div
          key={i}
          style={{ height: `${Math.max(8, pk * 90)}%` }}
          className="flex-1 rounded-full bg-cyan-400/75"
        />
      ))}
    </div>
  );
});

export const TimelineMap: React.FC<Props> = ({
  project,
  playback,
  padCatalog,
  onPlaybackChange,
  onToggleSpontaneous,
  onUpdatePad,
  onSaveSections,
  onProjectReloaded,
}) => {
  const [editing, setEditing] = useState(false);
  const [aligning, setAligning] = useState(false);
  const [transposing, setTransposing] = useState(false);
  const [draftSections, setDraftSections] = useState<SongSection[]>(project.sections);

  React.useEffect(() => {
    setDraftSections(project.sections);
  }, [project.sections]);

  const duration = Math.max(1, project.analysis.duration_sec || 1);
  const progressPct = Math.min(100, Math.max(0, (playback.position_sec / duration) * 100));

  const handleTogglePlay = React.useCallback(async () => {
    const pb = playback.is_playing ? await api.livePause() : await api.livePlay();
    onPlaybackChange(pb);
  }, [playback.is_playing, onPlaybackChange]);

  const handleStop = async () => {
    const pb = await api.liveStop();
    onPlaybackChange(pb);
  };

  const handleSectionClick = React.useCallback(
    async (sec: SongSection) => {
      if (playback.is_playing) {
        const pb = await api.liveJumpSection(sec.id);
        onPlaybackChange(pb);
      } else {
        const pb = await api.liveSeek(sec.start_sec);
        onPlaybackChange(pb);
      }
    },
    [playback.is_playing, onPlaybackChange]
  );

  const handleToggleLoop = async (e: React.MouseEvent, secId: string) => {
    e.stopPropagation();
    const pb = await api.liveToggleLoop(secId);
    onPlaybackChange(pb);
  };

  const handleExitLoop = React.useCallback(async () => {
    const pb = await api.liveExitLoop();
    onPlaybackChange(pb);
  }, [onPlaybackChange]);

  // Atalhos de teclado ao vivo: Espaço (Play/Pause), 1-9 (Seções), L (Loop), Esc (Sair Loop)
  React.useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (editing) return;
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;

      if (e.code === "Space") {
        e.preventDefault();
        void handleTogglePlay();
      } else if (e.key === "e" || e.key === "E") {
        e.preventDefault();
        void onToggleSpontaneous();
      } else if (e.key === "l" || e.key === "L") {
        const targetId = playback.current_section_id || project.sections[0]?.id;
        if (targetId) {
          e.preventDefault();
          void api.liveToggleLoop(targetId).then(onPlaybackChange);
        }
      } else if (e.key === "Escape") {
        if (playback.loop_enabled) {
          e.preventDefault();
          void handleExitLoop();
        }
      } else if (/^[1-9]$/.test(e.key)) {
        const idx = Number(e.key) - 1;
        const sec = project.sections[idx];
        if (sec) {
          e.preventDefault();
          void handleSectionClick(sec);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    editing,
    handleTogglePlay,
    handleExitLoop,
    handleSectionClick,
    onPlaybackChange,
    onToggleSpontaneous,
    playback.current_section_id,
    playback.loop_enabled,
    project.sections,
  ]);

  const handleSaveEdit = async () => {
    const sorted = [...draftSections].sort((a, b) => a.start_sec - b.start_sec);
    await onSaveSections(sorted);
    setEditing(false);
  };

  const beatsPerBar =
    project.analysis.time_signature === "3/4"
      ? 3
      : project.analysis.time_signature === "6/8"
      ? 6
      : 4;
  const barSec = (60.0 * beatsPerBar) / Math.max(40, project.analysis.bpm_mean);

  const nudgeSectionStart = (idx: number, deltaBars: number) => {
    const next = [...draftSections];
    const sec = next[idx];
    const newStart = Math.max(
      0,
      Math.min(sec.end_sec - 0.5, Number((sec.start_sec + deltaBars * barSec).toFixed(2)))
    );
    next[idx] = { ...sec, start_sec: newStart };
    if (idx > 0 && next[idx - 1].end_sec > newStart) {
      next[idx - 1] = { ...next[idx - 1], end_sec: newStart };
    }
    setDraftSections(next);
  };

  return (
    <div className="rounded-2xl border border-stage-border bg-stage-panel p-4 shadow-lg">
      {/* Barra de Transporte e Métrica Musical */}
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button
            onClick={handleTogglePlay}
            className={`flex items-center gap-2 rounded-xl px-5 py-2.5 text-sm font-bold transition ${
              playback.is_playing
                ? "bg-amber-500 text-slate-950 hover:bg-amber-400"
                : "bg-emerald-500 text-slate-950 hover:bg-emerald-400"
            }`}
          >
            {playback.is_playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
            {playback.is_playing ? "Pausar" : "Play"}
          </button>

          <button
            onClick={async () => onPlaybackChange(await api.liveFadeStop(3.0, false))}
            disabled={!playback.is_playing}
            title="Abaixa o volume suavemente em 3 segundos antes de parar"
            className={`flex items-center gap-1.5 rounded-xl border px-3 py-2.5 text-xs font-bold transition disabled:opacity-40 ${
              playback.fade_out_active
                ? "animate-pulse border-amber-400 bg-amber-500/20 text-amber-200"
                : "border-stage-border bg-stage-card text-slate-200 hover:border-amber-400 hover:text-amber-200"
            }`}
          >
            Fade Out (3s)
          </button>

          <button
            onClick={async () => onPlaybackChange(await api.liveAutoPad(!playback.auto_pad_on_end))}
            title="Ativa Pad Contínuo no tom automaticamente quando a música terminar"
            className={`flex items-center gap-1.5 rounded-xl border px-3 py-2.5 text-xs font-bold transition ${
              playback.auto_pad_on_end
                ? "border-emerald-400 bg-emerald-500/20 text-emerald-200"
                : "border-stage-border bg-stage-card text-slate-300 hover:text-white"
            }`}
          >
            Auto-Pad Final: {playback.auto_pad_on_end ? "ON" : "OFF"}
          </button>

          <button
            onClick={handleStop}
            className="flex items-center gap-1.5 rounded-xl border border-stage-border bg-stage-card px-3.5 py-2.5 text-sm font-medium text-slate-200 hover:bg-slate-700"
          >
            <Square className="h-4 w-4" /> Stop
          </button>

          <button
            onClick={() => void onToggleSpontaneous()}
            title="Entra no Modo Espontâneo anunciando na Guia e contando 1-4 no BPM, mantendo apenas Click + Pad Contínuo no tom"
            className={`flex items-center gap-1.5 rounded-xl px-4 py-2.5 text-sm font-bold transition ${
              playback.spontaneous_state === "active"
                ? "animate-pulse bg-purple-600 text-white ring-2 ring-purple-300"
                : playback.spontaneous_state === "counting_in" ||
                  playback.spontaneous_state === "exiting"
                ? "animate-pulse bg-amber-500 text-slate-950"
                : "border border-purple-400/50 bg-purple-500/15 text-purple-200 hover:bg-purple-500/30"
            }`}
          >
            <Sparkles className="h-4 w-4" />
            {playback.spontaneous_state === "active"
              ? "Espontâneo (Voltar VS)"
              : playback.spontaneous_state === "counting_in"
              ? "Contando 1–4..."
              : playback.spontaneous_state === "exiting"
              ? "Voltando ao VS..."
              : "Espontâneo"}
          </button>

          {playback.loop_enabled && (
            <button
              onClick={handleExitLoop}
              className="flex animate-pulse items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-2.5 text-sm font-bold text-white hover:bg-rose-500"
            >
              <ArrowRightCircle className="h-4 w-4" />
              Sair do Loop (x{playback.loop_count + 1})
            </button>
          )}
        </div>

        {/* Display Digital de Tempo e Compasso */}
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-4 rounded-xl border border-stage-border bg-stage-bg px-4 py-2 font-mono">
            <div>
              <div className="text-[10px] uppercase text-slate-400">Tempo</div>
              <div className="text-base font-bold text-cyan-400">
                {formatTime(playback.position_sec)}{" "}
                <span className="text-xs text-slate-500">/ {formatTime(duration)}</span>
              </div>
            </div>
            <div className="h-7 w-px bg-stage-border" />
            <div>
              <div className="text-[10px] uppercase text-slate-400">Compasso</div>
              <div className="text-base font-bold text-amber-400">
                {playback.current_bar}.{playback.current_beat}
              </div>
            </div>
            <div className="h-7 w-px bg-stage-border" />
            <div>
              <div className="text-[10px] uppercase text-slate-400">BPM / Métrica</div>
              <div className="text-sm font-bold text-white">
                {project.analysis.bpm_mean.toFixed(1)} BPM • {project.analysis.time_signature}
                {project.analysis.has_tempo_variation && (
                  <span className="ml-1.5 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-300">
                    Variável
                  </span>
                )}
              </div>
            </div>
          </div>

          <button
            type="button"
            disabled={aligning}
            onClick={async () => {
              setAligning(true);
              try {
                const updated = await api.alignBeat1(project.id, playback.position_sec);
                onProjectReloaded?.(updated);
              } finally {
                setAligning(false);
              }
            }}
            title="Define a posição atual da agulha como Tempo 1 do compasso e realinha Click e Voz Guia"
            className="flex items-center gap-1.5 rounded-xl border border-stage-border bg-stage-card px-3 py-2 text-xs font-semibold text-amber-300 hover:border-amber-400 hover:text-amber-200 disabled:opacity-50"
          >
            <Crosshair className="h-3.5 w-3.5" />
            {aligning ? "Alinhando..." : "Marcar Tempo 1 Aqui"}
          </button>

          <button
            onClick={() => (editing ? void handleSaveEdit() : setEditing(true))}
            className={`flex items-center gap-1.5 rounded-xl px-3 py-2 text-xs font-semibold transition ${
              editing
                ? "bg-cyan-500 text-slate-950 hover:bg-cyan-400"
                : "border border-stage-border bg-stage-card text-slate-300 hover:text-white"
            }`}
          >
            {editing ? <Check className="h-4 w-4" /> : <Edit3 className="h-4 w-4" />}
            {editing ? "Salvar Mapa" : "Editar Seções"}
          </button>
        </div>
      </div>

      {/* Barra de Atalhos + Pad Contínuo Rápido */}
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
        <span>
          Atalhos: <kbd className="rounded bg-stage-bg px-1.5 py-0.5 text-slate-200">Espaço</kbd> Play •{" "}
          <kbd className="rounded bg-stage-bg px-1.5 py-0.5 text-slate-200">E</kbd> Espontâneo •{" "}
          <kbd className="rounded bg-stage-bg px-1.5 py-0.5 text-slate-200">1–9</kbd> Seções •{" "}
          <kbd className="rounded bg-stage-bg px-1.5 py-0.5 text-slate-200">L</kbd> Loop •{" "}
          <kbd className="rounded bg-stage-bg px-1.5 py-0.5 text-slate-200">Esc</kbd> Sair Loop
        </span>

        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-purple-500/30 bg-stage-bg px-2.5 py-1">
          <Waves className="h-3.5 w-3.5 text-purple-400" />
          <span className="font-semibold text-purple-200">Pad Contínuo:</span>
          <button
            type="button"
            onClick={() => void onUpdatePad({ enabled: !playback.pad_enabled })}
            className={`rounded px-2 py-0.5 text-[10px] font-bold ${
              playback.pad_enabled ? "bg-purple-500 text-white" : "bg-slate-800 text-slate-300"
            }`}
          >
            {playback.pad_enabled ? "ON" : "OFF"}
          </button>
          <select
            value={playback.pad_model}
            onChange={(e) => void onUpdatePad({ model: e.target.value })}
            className="rounded border border-stage-border bg-stage-card px-1.5 py-0.5 text-[11px] text-white"
          >
            {(
              padCatalog?.models ?? [
                { id: "warm_analog", name: "Warm Analog Worship", description: "" },
                { id: "shimmer_worship", name: "Shimmer Atmosférico", description: "" },
                { id: "strings_orchestra", name: "Strings / Orquestra", description: "" },
                { id: "organ_swell", name: "Organ / B3 Swell", description: "" },
                { id: "ambient_drone", name: "Ambient Drone Suave", description: "" },
              ]
            ).map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
          <select
            value={playback.pad_key}
            onChange={(e) => void onUpdatePad({ key: e.target.value })}
            className="rounded border border-stage-border bg-stage-card px-1.5 py-0.5 text-[11px] font-bold text-cyan-300"
          >
            {(padCatalog?.keys ?? ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]).map(
              (k) => (
                <option key={k} value={k}>
                  {k}
                </option>
              )
            )}
          </select>
          <input
            type="range"
            min="0"
            max="1.4"
            step="0.02"
            value={playback.pad_volume}
            onChange={(e) => void onUpdatePad({ volume: parseFloat(e.target.value) })}
            title="Volume do Pad Contínuo"
            className="w-16 accent-purple-400"
          />
        </div>
      </div>

      {/* Waveform + Agulha de Posição */}
      <div
        className="relative mb-3 h-16 w-full cursor-pointer overflow-hidden rounded-xl border border-stage-border bg-stage-bg"
        onClick={async (e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
          const pb = await api.liveSeek(ratio * duration);
          onPlaybackChange(pb);
        }}
      >
        {project.sections.map((sec) => {
          const left = (sec.start_sec / duration) * 100;
          const width = ((sec.end_sec - sec.start_sec) / duration) * 100;
          return (
            <div
              key={sec.id}
              style={{
                left: `${left}%`,
                width: `${width}%`,
                backgroundColor: sec.color_hex,
                opacity: playback.loop_section_id === sec.id ? 0.32 : 0.14,
              }}
              className="absolute inset-y-0 border-r border-white/15"
            />
          );
        })}

        <WaveformBars peaks={project.waveform_peaks} />

        <div
          style={{ left: `${progressPct}%` }}
          className="absolute inset-y-0 z-20 w-0.5 bg-white shadow-[0_0_8px_#fff]"
        />
      </div>

      {/* Barra Compacta de Transposição Rápida */}
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-stage-border bg-stage-bg/80 px-3 py-2">
        <span className="text-[11px] font-semibold text-slate-400">
          Ajuste de Tom em Tempo Real (preserva a Bateria original)
        </span>
        <div className="flex items-center gap-1.5">
          <span className="text-[11px] text-slate-400">Tom:</span>
          <button
            type="button"
            disabled={transposing || (project.analysis.semitone_shift ?? 0) <= -6}
            onClick={async () => {
              setTransposing(true);
              try {
                const nextSemi = (project.analysis.semitone_shift ?? 0) - 1;
                const updated = await api.transposeProject(project.id, nextSemi);
                onProjectReloaded?.(updated);
              } finally {
                setTransposing(false);
              }
            }}
            className="rounded border border-stage-border bg-stage-card px-2 py-0.5 text-xs font-bold text-slate-200 hover:border-cyan-400 disabled:opacity-40"
          >
            -1 st
          </button>
          <span className="min-w-[44px] text-center font-mono text-xs font-extrabold text-amber-300">
            {project.analysis.musical_key}
            {(project.analysis.semitone_shift ?? 0) !== 0 &&
              ` (${(project.analysis.semitone_shift ?? 0) > 0 ? "+" : ""}${project.analysis.semitone_shift})`}
          </span>
          <button
            type="button"
            disabled={transposing || (project.analysis.semitone_shift ?? 0) >= 6}
            onClick={async () => {
              setTransposing(true);
              try {
                const nextSemi = (project.analysis.semitone_shift ?? 0) + 1;
                const updated = await api.transposeProject(project.id, nextSemi);
                onProjectReloaded?.(updated);
              } finally {
                setTransposing(false);
              }
            }}
            className="rounded border border-stage-border bg-stage-card px-2 py-0.5 text-xs font-bold text-slate-200 hover:border-cyan-400 disabled:opacity-40"
          >
            +1 st
          </button>
          {transposing && <span className="text-[10px] text-cyan-300">Transpondo...</span>}
        </div>
      </div>

      {/* Mapa de Seções Clicáveis com Botão de Loop Inteligente */}
      {!editing ? (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5">
          {project.sections.map((sec, idx) => {
            const isCurrent = playback.current_section_id === sec.id;
            const isLoop = playback.loop_enabled && playback.loop_section_id === sec.id;
            const isQueued = playback.queued_section_id === sec.id;

            return (
              <div
                key={sec.id}
                onClick={() => void handleSectionClick(sec)}
                style={{ borderColor: isCurrent ? "#fff" : sec.color_hex }}
                className={`group relative cursor-pointer rounded-xl border-2 p-2.5 transition ${
                  isLoop
                    ? "bg-rose-950/60 ring-2 ring-rose-500"
                    : isCurrent
                    ? "bg-slate-800/95"
                    : "bg-stage-card/80 hover:bg-stage-card"
                }`}
              >
                <div className="flex items-start justify-between gap-1">
                  <div>
                    <div className="flex items-center gap-1.5">
                      {idx < 9 && (
                        <span className="rounded bg-stage-bg px-1 font-mono text-[10px] text-slate-400">
                          {idx + 1}
                        </span>
                      )}
                      <span
                        className="inline-block h-2.5 w-2.5 rounded-full"
                        style={{ backgroundColor: sec.color_hex }}
                      />
                      <span className="text-sm font-bold text-white">{sec.name}</span>
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-400">
                      Comp. {sec.start_bar}–{sec.end_bar} • {formatTime(sec.start_sec)}
                    </div>
                  </div>

                  <button
                    onClick={(e) => void handleToggleLoop(e, sec.id)}
                    title={isLoop ? "Desativar Loop" : "Ativar Loop nesta seção"}
                    className={`flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-bold transition ${
                      isLoop
                        ? "bg-rose-500 text-white"
                        : "bg-slate-900/80 text-slate-300 hover:bg-cyan-500 hover:text-slate-950"
                    }`}
                  >
                    <Repeat className="h-3 w-3" />
                    {isLoop ? "EM LOOP" : "Loop"}
                  </button>
                </div>

                {isQueued && (
                  <div className="mt-1.5 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">
                    Entrando no próximo compasso...
                  </div>
                )}
              </div>
            );
          })}
        </div>
      ) : (
        <div className="space-y-2 rounded-xl border border-stage-border bg-stage-bg p-3">
          <div className="flex items-center justify-between">
            <span className="text-xs text-slate-400">
              Ajuste fino de tempos (segundos / compasso), nomes e frases da Voz Guia:
            </span>
            <button
              onClick={() => {
                const lastEnd = draftSections[draftSections.length - 1]?.end_sec ?? 0;
                const newEnd = Math.min(duration, Number((lastEnd + 8 * barSec).toFixed(2)));
                setDraftSections([
                  ...draftSections,
                  {
                    id: `sec_${Date.now()}`,
                    name: "Nova Seção",
                    type: "Ministrando",
                    start_sec: Number(Math.max(0, lastEnd - 4 * barSec).toFixed(2)),
                    end_sec: newEnd > lastEnd ? newEnd : duration,
                    start_bar: 1,
                    end_bar: 2,
                    color_hex: SECTION_COLOR_MAP.Ministrando,
                    cue_text: "Ministrando",
                    loop_cue_text: "Repetindo Ministrando",
                  },
                ]);
              }}
              className="flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1 text-xs font-semibold text-cyan-300 hover:bg-slate-700"
            >
              <Plus className="h-3.5 w-3.5" /> Adicionar Seção
            </button>
          </div>

          {draftSections.map((sec, idx) => (
            <div
              key={sec.id}
              className="grid grid-cols-1 gap-2 rounded-lg border border-stage-border bg-stage-card p-2 sm:grid-cols-12"
            >
              <input
                value={sec.name}
                onChange={(e) => {
                  const next = [...draftSections];
                  next[idx] = { ...sec, name: e.target.value };
                  setDraftSections(next);
                }}
                className="rounded border border-stage-border bg-stage-bg px-2 py-1 text-xs text-white sm:col-span-2"
                placeholder="Nome"
              />
              <select
                value={sec.type}
                onChange={(e) => {
                  const tp = e.target.value as SectionType;
                  const next = [...draftSections];
                  next[idx] = { ...sec, type: tp, color_hex: SECTION_COLOR_MAP[tp] };
                  setDraftSections(next);
                }}
                className="rounded border border-stage-border bg-stage-bg px-2 py-1 text-xs text-white sm:col-span-2"
              >
                {SECTION_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>

              <div className="flex items-center gap-1 sm:col-span-3">
                <button
                  type="button"
                  title="-1 Compasso no início"
                  onClick={() => nudgeSectionStart(idx, -1)}
                  className="rounded bg-stage-bg px-1.5 py-1 text-[10px] text-slate-300 hover:text-white"
                >
                  -1c
                </button>
                <input
                  type="number"
                  step="0.05"
                  value={sec.start_sec}
                  onChange={(e) => {
                    const next = [...draftSections];
                    next[idx] = { ...sec, start_sec: parseFloat(e.target.value) || 0 };
                    setDraftSections(next);
                  }}
                  className="w-16 rounded border border-stage-border bg-stage-bg px-1.5 py-1 text-xs text-cyan-300"
                  title="Início (s)"
                />
                <span className="text-xs text-slate-500">→</span>
                <input
                  type="number"
                  step="0.05"
                  value={sec.end_sec}
                  onChange={(e) => {
                    const next = [...draftSections];
                    next[idx] = { ...sec, end_sec: parseFloat(e.target.value) || sec.start_sec + 1 };
                    setDraftSections(next);
                  }}
                  className="w-16 rounded border border-stage-border bg-stage-bg px-1.5 py-1 text-xs text-cyan-300"
                  title="Fim (s)"
                />
                <button
                  type="button"
                  title="+1 Compasso no início"
                  onClick={() => nudgeSectionStart(idx, 1)}
                  className="rounded bg-stage-bg px-1.5 py-1 text-[10px] text-slate-300 hover:text-white"
                >
                  +1c
                </button>
              </div>

              <input
                value={sec.cue_text}
                onChange={(e) => {
                  const next = [...draftSections];
                  next[idx] = { ...sec, cue_text: e.target.value };
                  setDraftSections(next);
                }}
                className="rounded border border-stage-border bg-stage-bg px-2 py-1 text-xs text-white sm:col-span-2"
                placeholder="Voz Guia"
              />
              <input
                value={sec.loop_cue_text}
                onChange={(e) => {
                  const next = [...draftSections];
                  next[idx] = { ...sec, loop_cue_text: e.target.value };
                  setDraftSections(next);
                }}
                className="rounded border border-stage-border bg-stage-bg px-2 py-1 text-xs text-white sm:col-span-2"
                placeholder="Frase Loop"
              />

              <button
                type="button"
                onClick={() => setDraftSections(draftSections.filter((_, i) => i !== idx))}
                disabled={draftSections.length <= 1}
                className="flex items-center justify-center rounded bg-stage-bg px-2 py-1 text-rose-400 hover:bg-rose-500/20 disabled:opacity-40 sm:col-span-1"
                title="Remover seção"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
