import React, { useState } from "react";
import { Upload, X, Sliders, Music2, Zap } from "lucide-react";
import { api } from "../api/client";
import type {
  ClickConfig,
  GridMode,
  GuideVoiceConfig,
  ProcessingProfile,
  RoutingMode,
  VSProject,
} from "../types/worshipvs";

interface Props {
  open: boolean;
  onClose: () => void;
  onCreated: (projects: VSProject[]) => void;
}

export const ImportModal: React.FC<Props> = ({ open, onClose, onCreated }) => {
  const [files, setFiles] = useState<File[]>([]);
  const [name, setName] = useState("");
  const [gridMode, setGridMode] = useState<GridMode>("tempo_map");
  const [routingMode, setRoutingMode] = useState<RoutingMode>("split_lr");
  const [processingProfile, setProcessingProfile] =
    useState<ProcessingProfile>("cpu_otimizado");
  const [targetBpm, setTargetBpm] = useState("");
  const [clickTimbre, setClickTimbre] = useState<ClickConfig["timbre"]>("ableton");
  const [countInBars, setCountInBars] = useState<number>(2);
  const [accentFirstBeat, setAccentFirstBeat] = useState<boolean>(true);
  const [guideVoiceId, setGuideVoiceId] = useState<GuideVoiceConfig["voice_id"]>("multitracks_ptbr");
  const [autoNormalize, setAutoNormalize] = useState<boolean>(true);
  const [submitting, setSubmitting] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  if (!open) return null;

  const handleFiles = (selected: FileList | null) => {
    const list = selected ? Array.from(selected) : [];
    setFiles(list);
    if (list.length === 1 && !name) {
      setName(list[0].name.replace(/\.[^/.]+$/, ""));
    } else if (list.length > 1) {
      setName("");
    }
    setErr(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (files.length === 0) {
      setErr("Selecione um ou mais arquivos .mp3 ou .wav.");
      return;
    }
    setSubmitting(true);
    setErr(null);
    try {
      const created: VSProject[] = [];
      for (let i = 0; i < files.length; i++) {
        const f = files[i];
        const proj = await api.importProject({
          file: f,
          name: files.length === 1 ? name.trim() || undefined : undefined,
          gridMode,
          routingMode,
          processingProfile,
          targetBpm: gridMode === "grid_fixo" && targetBpm ? Number(targetBpm) : undefined,
          clickTimbre,
          countInBars,
          accentFirstBeat,
          guideVoiceId,
          autoNormalize,
        });
        created.push(proj);
      }
      onCreated(created);
      setFiles([]);
      setName("");
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Falha ao importar música");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-stage-border bg-stage-panel p-6 shadow-2xl">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Music2 className="h-5 w-5 text-cyan-400" />
            <h2 className="text-lg font-bold text-white">Novo VS — Importar Música (ou Lote em Fila)</h2>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-700 bg-stage-bg/60 p-5 transition hover:border-cyan-500">
            <Upload className="mb-2 h-7 w-7 text-cyan-400" />
            <span className="text-sm font-medium text-slate-200">
              {files.length === 0
                ? "Clique para escolher 1 ou várias músicas (.MP3, .WAV, .FLAC, .M4A)"
                : files.length === 1
                ? files[0].name
                : `${files.length} músicas selecionadas para processamento em fila`}
            </span>
            <span className="mt-1 text-xs text-slate-400">
              Separa instrumentos, detecta BPM/Tom, gera Click, Voz Guia PT-BR e Letra p/ PDF
            </span>
            <input
              type="file"
              multiple
              accept=".mp3,.wav,.flac,.m4a"
              className="hidden"
              onChange={(e) => handleFiles(e.target.files)}
            />
          </label>

          {files.length === 1 && (
            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-400">
                Nome do Louvor
              </label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Ex: Bondade de Deus - Tom G"
                className="w-full rounded-lg border border-stage-border bg-stage-bg px-3 py-2 text-sm text-white focus:border-cyan-500 focus:outline-none"
              />
            </div>
          )}

          <div>
            <label className="mb-1 flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-slate-400">
              <Zap className="h-3.5 w-3.5 text-amber-400" /> Modo de Processamento &amp; Separação
            </label>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <button
                type="button"
                onClick={() => setProcessingProfile("cpu_otimizado")}
                className={`flex flex-col items-start rounded-xl border p-3 text-left transition ${
                  processingProfile === "cpu_otimizado"
                    ? "border-cyan-500 bg-cyan-500/10 shadow-md ring-1 ring-cyan-500"
                    : "border-stage-border bg-stage-bg/60 hover:border-slate-600"
                }`}
              >
                <div className="flex items-center gap-1.5 font-bold text-sm text-white">
                  <span className="inline-block h-2.5 w-2.5 rounded-full bg-cyan-400" />
                  8 Canais (Máxima Separação)
                </div>
                <div className="mt-1 text-xs text-slate-300">
                  Separa <strong>Voz e Backings</strong>, <strong>Violão e Guitarras</strong>, Bateria, Baixo, Teclados e Pads (~15-20 min em CPU).
                </div>
                <span className="mt-2 rounded bg-cyan-500/20 px-2 py-0.5 text-[10px] font-semibold text-cyan-300">
                  Ideal para VS Final / Igreja
                </span>
              </button>

              <button
                type="button"
                onClick={() => setProcessingProfile("rapido")}
                className={`flex flex-col items-start rounded-xl border p-3 text-left transition ${
                  processingProfile === "rapido"
                    ? "border-amber-400 bg-amber-400/10 shadow-md ring-1 ring-amber-400"
                    : "border-stage-border bg-stage-bg/60 hover:border-slate-600"
                }`}
              >
                <div className="flex items-center gap-1.5 font-bold text-sm text-white">
                  <Zap className="h-3.5 w-3.5 text-amber-400" />
                  Modo Rápido (6 Canais)
                </div>
                <div className="mt-1 text-xs text-slate-300">
                  HTDemucs direto em 1 passagem: Voz, Bateria, Baixo, Guitarras, Teclados e Outros (~4-6 min em CPU).
                </div>
                <span className="mt-2 rounded bg-amber-500/20 px-2 py-0.5 text-[10px] font-semibold text-amber-300">
                  3x mais rápido / Ensaio Imediato
                </span>
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-slate-400">
                <Sliders className="h-3.5 w-3.5" /> Alinhamento de BPM
              </label>
              <select
                value={gridMode}
                onChange={(e) => setGridMode(e.target.value as GridMode)}
                className="w-full rounded-lg border border-stage-border bg-stage-bg px-3 py-2 text-sm text-white focus:border-cyan-500 focus:outline-none"
              >
                <option value="tempo_map">Tempo Map Dinâmico (preserva áudio)</option>
                <option value="grid_fixo">Grid Fixo (BPM cravado p/ loops)</option>
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-400">
                Roteamento Padrão ao Vivo
              </label>
              <select
                value={routingMode}
                onChange={(e) => setRoutingMode(e.target.value as RoutingMode)}
                className="w-full rounded-lg border border-stage-border bg-stage-bg px-3 py-2 text-sm text-white focus:border-cyan-500 focus:outline-none"
              >
                <option value="split_lr">Split Igreja L/R (Fones L / Mesa R)</option>
                <option value="asio_multichannel">ASIO Multicanal (1-2 VS / 3 Click / 4 Guia)</option>
                <option value="stereo_mix">Estéreo Padrão (Ensaio)</option>
              </select>
            </div>
          </div>

          {gridMode === "grid_fixo" && (
            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-400">
                BPM Alvo (opcional — deixe vazio para usar o BPM detectado)
              </label>
              <input
                type="number"
                step="0.5"
                min="40"
                max="220"
                value={targetBpm}
                onChange={(e) => setTargetBpm(e.target.value)}
                placeholder="Ex: 72"
                className="w-full rounded-lg border border-stage-border bg-stage-bg px-3 py-2 text-sm text-white focus:border-cyan-500 focus:outline-none"
              />
            </div>
          )}

          {/* Pré-Configuração Inicial de Click, Voz Guia & Normalização */}
          <div className="rounded-xl border border-stage-border bg-stage-bg/50 p-3.5">
            <div className="mb-2 text-xs font-bold uppercase tracking-wide text-cyan-300">
              Pré-Configuração do Click, Guia &amp; Volume
            </div>
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-400">
                  Timbre do Click
                </label>
                <select
                  value={clickTimbre}
                  onChange={(e) => setClickTimbre(e.target.value as ClickConfig["timbre"])}
                  className="w-full rounded-lg border border-stage-border bg-stage-bg px-2.5 py-1.5 text-xs text-white"
                >
                  <option value="ableton">Ableton Wood (Padrão)</option>
                  <option value="classic">Clássico Worship</option>
                  <option value="woodblock">Woodblock</option>
                  <option value="cowbell">Cowbell</option>
                  <option value="digital">Digital</option>
                  <option value="percussive">Percussivo</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-400">
                  Pré-Contagem
                </label>
                <select
                  value={countInBars}
                  onChange={(e) => setCountInBars(Number(e.target.value))}
                  className="w-full rounded-lg border border-stage-border bg-stage-bg px-2.5 py-1.5 text-xs text-white"
                >
                  <option value={2}>2 Compassos (Intro + 1-2-3-4)</option>
                  <option value={1}>1 Compasso (1-2-3-4)</option>
                  <option value={0}>Sem Pré-Contagem</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-400">
                  Voz Guia PT-BR
                </label>
                <select
                  value={guideVoiceId}
                  onChange={(e) => setGuideVoiceId(e.target.value as GuideVoiceConfig["voice_id"])}
                  className="w-full rounded-lg border border-stage-border bg-stage-bg px-2.5 py-1.5 text-xs text-white"
                >
                  <option value="multitracks_ptbr">Multitracks PT-BR (Áudios Reais)</option>
                  <option value="piper_faber">Piper Faber (PT-BR Offline)</option>
                  <option value="pf_dora">Dora (PT-BR Neural)</option>
                  <option value="pm_alex">Alex (PT-BR Masculina)</option>
                </select>
              </div>
            </div>
            <div className="mt-2.5 flex flex-wrap gap-4 text-xs text-slate-300">
              <label className="flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={accentFirstBeat}
                  onChange={(e) => setAccentFirstBeat(e.target.checked)}
                  className="accent-cyan-400"
                />
                Acentuar Tempo 1 no Click
              </label>
              <label className="flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={autoNormalize}
                  onChange={(e) => setAutoNormalize(e.target.checked)}
                  className="accent-cyan-400"
                />
                Normalizar volume automaticamente (-1 dBFS)
              </label>
            </div>
          </div>

          {err && (
            <div className="rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              {err}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-stage-border px-4 py-2 text-sm text-slate-300 hover:bg-slate-800"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={submitting || files.length === 0}
              className="rounded-lg bg-cyan-500 px-5 py-2 text-sm font-bold text-slate-950 transition hover:bg-cyan-400 disabled:opacity-50"
            >
              {submitting
                ? "Enviando para fila..."
                : files.length > 1
                ? `Adicionar ${files.length} Músicas na Fila`
                : "Iniciar Análise e Separação"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
