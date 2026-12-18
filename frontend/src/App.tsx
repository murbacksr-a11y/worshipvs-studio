import React, { useCallback, useEffect, useState } from "react";
import {
  Plus,
  Trash2,
  Disc3,
  Cpu,
  ExternalLink,
  AlertTriangle,
  Loader2,
  Radio,
  Cable,
} from "lucide-react";
import { api } from "./api/client";
import { useWorshipStore } from "./store/useWorshipStore";
import { ImportModal } from "./components/ImportModal";
import { TimelineMap } from "./components/TimelineMap";
import { MixerPanel } from "./components/MixerPanel";
import { GuideClickPanel } from "./components/GuideClickPanel";
import { ExportReaperModal } from "./components/ExportReaperModal";
import { LyricsPdfPanel } from "./components/LyricsPdfPanel";
import { LivePlayerView } from "./components/LivePlayerView";
import {
  MidiMappingModal,
  loadMidiBindings,
  saveMidiBindings,
  useMidiController,
} from "./components/MidiMappingModal";
import { StageExtrasModal } from "./components/StageExtrasModal";
import type { MidiActionId, MidiBinding } from "./types/worshipvs";

export function App() {
  const {
    health,
    padCatalog,
    isPlayerView,
    projects,
    activeProject,
    playback,
    peaks,
    audioDevices,
    selectedDeviceId,
    error,
    init,
    refreshProjects,
    selectProject,
    deleteProject,
    updateMixer,
    updateSections,
    updateClick,
    updateGuide,
    updateMasterEq,
    cancelProject,
    selectDevice,
    togglePlayerView,
    toggleSpontaneous,
    updatePad,
    setPlayback,
    clearError,
  } = useWorshipStore();

  const [importOpen, setImportOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [midiOpen, setMidiOpen] = useState(false);
  const [extrasOpen, setExtrasOpen] = useState(false);
  const [midiBindings, setMidiBindings] = useState<MidiBinding[]>(() => loadMidiBindings());
  const [learningAction, setLearningAction] = useState<MidiActionId | null>(null);

  const handleMidiLearned = useCallback((binding: MidiBinding) => {
    setMidiBindings((prev) => {
      const next = [...prev.filter((b) => b.action !== binding.action), binding];
      saveMidiBindings(next);
      return next;
    });
    setLearningAction(null);
  }, []);

  const handleMidiDelete = useCallback((action: MidiActionId) => {
    setMidiBindings((prev) => {
      const next = prev.filter((b) => b.action !== action);
      saveMidiBindings(next);
      return next;
    });
  }, []);

  const handleMidiTrigger = useCallback(
    (action: MidiActionId, val: number) => {
      if (action === "play_pause") {
        void (playback.is_playing ? api.livePause() : api.livePlay()).then(setPlayback);
      } else if (action === "stop") {
        void api.liveStop().then(setPlayback);
      } else if (action === "spontaneous") {
        void toggleSpontaneous();
      } else if (action === "exit_loop") {
        void api.liveExitLoop().then(setPlayback);
      } else if (action === "pad_toggle") {
        void updatePad({ enabled: !playback.pad_enabled });
      } else if (action === "next_song") {
        const ready = projects.filter((p) => p.status === "pronto");
        if (ready.length > 0) {
          const curIdx = ready.findIndex((p) => p.id === activeProject?.id);
          const nextProj = ready[(curIdx + 1) % ready.length];
          void selectProject(nextProj.id);
        }
      } else if (action.startsWith("section_") && activeProject) {
        const idx = Number(action.split("_")[1]) - 1;
        const sec = activeProject.sections[idx];
        if (sec) {
          if (playback.spontaneous_state !== "off") {
            void toggleSpontaneous(sec.id);
          } else if (playback.is_playing) {
            void api.liveJumpSection(sec.id).then(setPlayback);
          } else {
            void api.liveSeek(sec.start_sec).then(setPlayback);
          }
        }
      } else if (action === "cc_pad_vol") {
        void updatePad({ volume: Number((val * 1.4).toFixed(2)) });
      } else if ((action === "cc_click_vol" || action === "cc_guide_vol") && activeProject) {
        const targetId = action === "cc_click_vol" ? "click" : "voz_guia";
        const vol = Number((val * 1.4).toFixed(2));
        const next = activeProject.channels.map((c) =>
          c.id === targetId ? { ...c, volume: vol } : c
        );
        void updateMixer(next);
      }
    },
    [
      activeProject,
      playback.is_playing,
      playback.pad_enabled,
      playback.spontaneous_state,
      projects,
      selectProject,
      setPlayback,
      toggleSpontaneous,
      updateMixer,
      updatePad,
    ]
  );

  const { supported, devices, lastEventText } = useMidiController(
    midiBindings,
    learningAction,
    handleMidiLearned,
    handleMidiTrigger
  );

  useEffect(() => {
    void init();
  }, [init]);

  const isProcessing =
    activeProject &&
    activeProject.status !== "pronto" &&
    activeProject.status !== "erro" &&
    activeProject.status !== "cancelado";

  if (isPlayerView) {
    return (
      <>
        <LivePlayerView
          projects={projects}
          activeProject={activeProject}
          playback={playback}
          peaks={peaks}
          padCatalog={padCatalog}
          audioDevices={audioDevices}
          selectedDeviceId={selectedDeviceId}
          isPlayerOnlyEnv={health?.player_only}
          midiCount={midiBindings.length}
          onSelectProject={selectProject}
          onPlaybackChange={setPlayback}
          onToggleSpontaneous={toggleSpontaneous}
          onUpdatePad={updatePad}
          onUpdateMixer={updateMixer}
          onSelectDevice={selectDevice}
          onOpenMidiModal={() => setMidiOpen(true)}
          onOpenExtrasModal={() => setExtrasOpen(true)}
          onExitPlayerMode={() => togglePlayerView(false)}
        />
        <MidiMappingModal
          open={midiOpen}
          onClose={() => setMidiOpen(false)}
          bindings={midiBindings}
          learningAction={learningAction}
          setLearningAction={setLearningAction}
          onDeleteBinding={handleMidiDelete}
          devices={devices}
          supported={supported}
          lastEventText={lastEventText}
        />
        <StageExtrasModal
          open={extrasOpen}
          onClose={() => setExtrasOpen(false)}
          projects={projects}
          onPlayFromSetlist={async (pid, keepPad) => selectProject(pid, keepPad)}
        />
      </>
    );
  }

  return (
    <div className="flex h-screen overflow-hidden bg-stage-bg text-slate-100">
      {/* Barra Lateral de Músicas / Repertório */}
      <aside className="flex w-72 shrink-0 flex-col border-r border-stage-border bg-stage-panel">
        <div className="border-b border-stage-border p-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-cyan-500/15 text-cyan-400">
              <Disc3 className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-sm font-extrabold tracking-tight text-white">
                WorshipVS Studio
              </h1>
              <p className="text-[11px] text-slate-400">
                Criador de VS &amp; IA (PT-BR)
              </p>
            </div>
          </div>

          <button
            onClick={() => setImportOpen(true)}
            className="mt-4 flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-500 px-4 py-2.5 text-sm font-bold text-slate-950 shadow transition hover:bg-cyan-400"
          >
            <Plus className="h-4 w-4" />
            Novo VS (Importar MP3/WAV)
          </button>

          <div className="mt-2 grid grid-cols-2 gap-1.5">
            <button
              onClick={() => togglePlayerView(true)}
              className="flex items-center justify-center gap-1 rounded-xl border border-purple-500/40 bg-purple-500/15 px-2.5 py-2 text-xs font-bold text-purple-200 hover:bg-purple-500/25"
            >
              <Radio className="h-3.5 w-3.5" />
              Modo Palco
            </button>
            <button
              onClick={() => setMidiOpen(true)}
              className="flex items-center justify-center gap-1 rounded-xl border border-stage-border bg-stage-card px-2.5 py-2 text-xs font-bold text-slate-200 hover:border-cyan-500"
            >
              <Cable className="h-3.5 w-3.5 text-cyan-400" />
              MIDI ({midiBindings.length})
            </button>
          </div>
          <button
            onClick={() => setExtrasOpen(true)}
            className="mt-1.5 flex w-full items-center justify-center gap-1.5 rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-2 text-xs font-bold text-emerald-300 hover:bg-emerald-500/20"
          >
            Setlist • Wi-Fi Remoto • MIDI Telão
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-3">
          <div className="mb-2 px-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Repertório ({projects.length})
          </div>

          {projects.length === 0 ? (
            <div className="rounded-xl border border-dashed border-stage-border p-4 text-center text-xs text-slate-500">
              Nenhuma música importada ainda. Clique em <strong>Novo VS</strong> para começar.
            </div>
          ) : (
            <div className="space-y-1.5">
              {projects.map((p) => {
                const selected = activeProject?.id === p.id;
                return (
                  <div
                    key={p.id}
                    onClick={() => void selectProject(p.id)}
                    className={`group flex cursor-pointer items-center justify-between rounded-xl border p-2.5 transition ${
                      selected
                        ? "border-cyan-500/60 bg-cyan-500/10"
                        : "border-transparent bg-stage-card/50 hover:border-stage-border hover:bg-stage-card"
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-xs font-bold text-white">
                        {p.name}
                      </div>
                      <div className="mt-0.5 flex items-center gap-2 text-[10px] text-slate-400">
                        <span>
                          {p.status === "pronto"
                            ? `${p.analysis.bpm_mean.toFixed(0)} BPM • ${p.analysis.time_signature}`
                            : p.status === "erro"
                            ? "Erro no processamento"
                            : p.status === "cancelado"
                            ? "Cancelado"
                            : p.status === "na_fila"
                            ? "Na fila..."
                            : `${Math.round(p.progress_pct)}% • Processando`}
                        </span>
                      </div>
                    </div>

                    {p.status !== "pronto" && p.status !== "erro" && p.status !== "cancelado" ? (
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          void cancelProject(p.id);
                        }}
                        title="Cancelar processamento / fila"
                        className="rounded px-1.5 py-0.5 text-[10px] font-bold text-amber-300 hover:bg-amber-500/20"
                      >
                        Cancelar
                      </button>
                    ) : (
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          void deleteProject(p.id);
                        }}
                        title="Excluir projeto"
                        className="rounded p-1 text-slate-500 opacity-0 transition hover:bg-rose-500/20 hover:text-rose-400 group-hover:opacity-100"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Rodapé de Diagnóstico do Sistema */}
        {health && (
          <div className="border-t border-stage-border bg-stage-bg/70 p-3 text-[11px] text-slate-400">
            <div className="flex items-center gap-1.5 font-semibold text-slate-300">
              <Cpu className="h-3.5 w-3.5 text-cyan-400" />
              RAM livre: {health.ram_available_gb} / {health.ram_total_gb} GB
            </div>
            <div className="mt-1 flex flex-wrap gap-1.5 text-[10px]">
              <span
                className={`rounded px-1.5 py-0.5 ${
                  health.ffmpeg_ok
                    ? "bg-emerald-500/15 text-emerald-300"
                    : "bg-rose-500/15 text-rose-300"
                }`}
              >
                FFmpeg {health.ffmpeg_ok ? "OK" : "Ausente"}
              </span>
              <span
                className={`rounded px-1.5 py-0.5 ${
                  health.kokoro_ready
                    ? "bg-emerald-500/15 text-emerald-300"
                    : "bg-amber-500/15 text-amber-300"
                }`}
              >
                Voz PT-BR {health.kokoro_ready ? "OK" : "Fallback"}
              </span>
            </div>
          </div>
        )}
      </aside>

      {/* Área Principal */}
      <main className="flex-1 overflow-y-auto p-5">
        {error && (
          <div className="mb-4 flex items-center justify-between rounded-xl border border-rose-500/50 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
            <span className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-rose-400" />
              {error}
            </span>
            <button onClick={clearError} className="font-bold underline">
              Fechar
            </button>
          </div>
        )}

        {!activeProject ? (
          <div className="flex h-full flex-col items-center justify-center text-center">
            <Disc3 className="mb-4 h-16 w-16 text-cyan-500/40" />
            <h2 className="text-xl font-bold text-white">
              Bem-vindo ao WorshipVS Studio
            </h2>
            <p className="mt-2 max-w-md text-sm text-slate-400">
              Importe uma música em <strong>.mp3</strong> ou <strong>.wav</strong> para separar
              automaticamente os 8 instrumentos com IA, gerar Click, Voz Guia em Português-BR e
              exportar pronto para o <strong>REAPER</strong>.
            </p>
            <button
              onClick={() => setImportOpen(true)}
              className="mt-6 flex items-center gap-2 rounded-xl bg-cyan-500 px-6 py-3 text-sm font-bold text-slate-950 hover:bg-cyan-400"
            >
              <Plus className="h-4 w-4" />
              Importar Primeira Música
            </button>
          </div>
        ) : (
          <div className="mx-auto max-w-7xl space-y-4">
            {/* Cabeçalho do Projeto Ativo */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-xl font-extrabold text-white">
                  {activeProject.name}
                </h2>
                <p className="text-xs text-slate-400">
                  Arquivo: {activeProject.source_filename} • Tom:{" "}
                  <strong className="text-cyan-300">{activeProject.analysis.musical_key}</strong> •{" "}
                  {activeProject.processing_profile === "rapido"
                    ? "Modo Rápido (6-Stems)"
                    : activeProject.processing_profile === "cpu_otimizado"
                    ? "8-Stems Otimizado CPU"
                    : "Máxima Fidelidade (RoFormer)"}{" "}
                  •{" "}
                  {activeProject.analysis.grid_mode === "tempo_map"
                    ? "Tempo Map Dinâmico"
                    : "Grid Fixo"}
                </p>
              </div>

              {activeProject.status === "pronto" && (
                <button
                  onClick={() => setExportOpen(true)}
                  className="flex items-center gap-2 rounded-xl bg-emerald-500 px-5 py-2.5 text-sm font-bold text-slate-950 shadow-lg transition hover:bg-emerald-400"
                >
                  <ExternalLink className="h-4 w-4" />
                  Exportar para o REAPER
                </button>
              )}
            </div>

            {/* Progresso da IA ou Erro */}
            {isProcessing && (
              <div className="rounded-2xl border border-cyan-500/40 bg-stage-panel p-5">
                <div className="mb-2 flex items-center justify-between">
                  <div className="flex items-center gap-2 text-sm font-bold text-cyan-300">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    {activeProject.current_stage}
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="font-mono text-sm font-bold text-white">
                      {Math.round(activeProject.progress_pct)}%
                    </span>
                    <button
                      type="button"
                      onClick={() => void cancelProject(activeProject.id)}
                      className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 text-xs font-bold text-amber-300 hover:bg-amber-500/20"
                    >
                      Cancelar
                    </button>
                  </div>
                </div>
                <div className="h-3 w-full overflow-hidden rounded-full bg-stage-bg">
                  <div
                    style={{ width: `${activeProject.progress_pct}%` }}
                    className="h-full rounded-full bg-gradient-to-r from-cyan-500 to-emerald-400 transition-all duration-300"
                  />
                </div>
                <p className="mt-2 text-xs text-slate-400">
                  Processamento em cascata de máxima fidelidade com proteção automática de memória
                  (8 GB RAM). Você pode acompanhar o avanço em tempo real.
                </p>
              </div>
            )}

            {activeProject.status === "erro" && (
              <div className="rounded-2xl border border-rose-500/50 bg-rose-500/10 p-5 text-sm text-rose-200">
                <div className="font-bold">Falha no processamento:</div>
                <div className="mt-1 font-mono text-xs">{activeProject.error_message}</div>
              </div>
            )}

            {activeProject.status === "cancelado" && (
              <div className="rounded-2xl border border-amber-500/40 bg-amber-500/10 p-5 text-sm text-amber-200">
                <div className="font-bold">Processamento cancelado pelo usuário.</div>
                <div className="mt-1 text-xs text-slate-300">
                  Você pode excluir este item na barra lateral ou importar novamente quando desejar.
                </div>
              </div>
            )}

            {activeProject.status === "pronto" && (
              <>
                <TimelineMap
                  project={activeProject}
                  playback={playback}
                  padCatalog={padCatalog}
                  onPlaybackChange={setPlayback}
                  onToggleSpontaneous={toggleSpontaneous}
                  onUpdatePad={updatePad}
                  onSaveSections={updateSections}
                  onProjectReloaded={(proj) => {
                    void selectProject(proj.id);
                  }}
                />

                <MixerPanel
                  project={activeProject}
                  peaks={peaks}
                  audioDevices={audioDevices}
                  selectedDeviceId={selectedDeviceId}
                  onSelectDevice={selectDevice}
                  onUpdateMixer={updateMixer}
                  onUpdateMasterEq={updateMasterEq}
                />

                <GuideClickPanel
                  project={activeProject}
                  onUpdateClick={updateClick}
                  onUpdateGuide={updateGuide}
                  onProjectReloaded={(proj) => {
                    void selectProject(proj.id);
                  }}
                />

                <LyricsPdfPanel
                  project={activeProject}
                  onProjectUpdated={(proj) => {
                    void selectProject(proj.id);
                  }}
                />
              </>
            )}
          </div>
        )}
      </main>

      <ImportModal
        open={importOpen}
        onClose={() => setImportOpen(false)}
        onCreated={(createdProjects) => {
          void refreshProjects();
          if (createdProjects.length > 0) {
            void selectProject(createdProjects[0].id);
          }
        }}
      />

      {activeProject && (
        <ExportReaperModal
          open={exportOpen}
          project={activeProject}
          onClose={() => setExportOpen(false)}
        />
      )}

      <MidiMappingModal
        open={midiOpen}
        onClose={() => setMidiOpen(false)}
        bindings={midiBindings}
        learningAction={learningAction}
        setLearningAction={setLearningAction}
        onDeleteBinding={handleMidiDelete}
        devices={devices}
        supported={supported}
        lastEventText={lastEventText}
      />
      <StageExtrasModal
        open={extrasOpen}
        onClose={() => setExtrasOpen(false)}
        projects={projects}
        onPlayFromSetlist={async (pid, keepPad) => selectProject(pid, keepPad)}
      />
    </div>
  );
}

export default App;
