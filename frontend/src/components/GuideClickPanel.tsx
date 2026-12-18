import React, { useState } from "react";
import { Mic, Bell, Upload, Volume2 } from "lucide-react";
import { api } from "../api/client";
import type { ClickConfig, GuideVoiceConfig, VSProject } from "../types/worshipvs";

interface Props {
  project: VSProject;
  onUpdateClick: (cfg: ClickConfig) => Promise<void>;
  onUpdateGuide: (cfg: GuideVoiceConfig) => Promise<void>;
  onProjectReloaded: (proj: VSProject) => void;
}

export const GuideClickPanel: React.FC<Props> = React.memo(({
  project,
  onUpdateClick,
  onUpdateGuide,
  onProjectReloaded,
}) => {
  const [clickCfg, setClickCfg] = useState<ClickConfig>(project.click_config);
  const [guideCfg, setGuideCfg] = useState<GuideVoiceConfig>(project.guide_config);
  const [savingClick, setSavingClick] = useState(false);
  const [savingGuide, setSavingGuide] = useState(false);
  const [previewing, setPreviewing] = useState(false);

  React.useEffect(() => {
    setClickCfg(project.click_config);
    setGuideCfg(project.guide_config);
  }, [project.click_config, project.guide_config]);

  const handlePreviewVoice = async () => {
    setPreviewing(true);
    try {
      const sampleText = project.sections[0]?.cue_text || "Refrão, 1, 2, 3, 4";
      const blob = await api.previewGuideVoice(sampleText, guideCfg.voice_id, guideCfg.speed);
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audio.onended = () => URL.revokeObjectURL(url);
      await audio.play();
    } finally {
      setPreviewing(false);
    }
  };

  const handleSaveClick = async () => {
    setSavingClick(true);
    try {
      await onUpdateClick(clickCfg);
    } finally {
      setSavingClick(false);
    }
  };

  const handleSaveGuide = async () => {
    setSavingGuide(true);
    try {
      await onUpdateGuide(guideCfg);
    } finally {
      setSavingGuide(false);
    }
  };

  const handleCustomVoice = async (secId: string, file: File) => {
    const updated = await api.uploadCustomCue(project.id, secId, file);
    onProjectReloaded(updated);
  };

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      {/* Metrônomo / Click */}
      <div className="rounded-2xl border border-stage-border bg-stage-panel p-4 shadow-lg">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Bell className="h-5 w-5 text-amber-400" />
            <h3 className="text-sm font-bold text-white">Metrônomo (Click Sincronizado)</h3>
          </div>
          <div className="flex items-center gap-3">
            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={clickCfg.accent_first_beat ?? true}
                onChange={(e) => setClickCfg({ ...clickCfg, accent_first_beat: e.target.checked })}
                className="accent-amber-400"
              />
              Acentuar Tempo 1
            </label>
            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={clickCfg.enabled}
                onChange={(e) => setClickCfg({ ...clickCfg, enabled: e.target.checked })}
                className="accent-amber-400"
              />
              Ativado
            </label>
          </div>
        </div>

        <div className="grid grid-cols-3 gap-2.5">
          <div>
            <label className="mb-1 block text-xs text-slate-400">Timbre do Click</label>
            <select
              value={clickCfg.timbre}
              onChange={(e) =>
                setClickCfg({
                  ...clickCfg,
                  timbre: e.target.value as ClickConfig["timbre"],
                })
              }
              className="w-full rounded-lg border border-stage-border bg-stage-bg px-2 py-1.5 text-xs text-white"
            >
              <option value="classic">Classic (Multitracks)</option>
              <option value="gentle">Gentle (Multitracks)</option>
              <option value="woodblock">Woodblock (Multitracks)</option>
              <option value="cowbell">Cowbell (Multitracks)</option>
              <option value="digital">Digital (Multitracks)</option>
              <option value="blip">Blip (Multitracks)</option>
              <option value="percussive">Percussive (Multitracks)</option>
              <option value="saw">Saw (Multitracks)</option>
              <option value="ableton">Ableton DSP</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs text-slate-400">Subdivisão</label>
            <select
              value={clickCfg.subdivision}
              onChange={(e) =>
                setClickCfg({
                  ...clickCfg,
                  subdivision: Number(e.target.value) as ClickConfig["subdivision"],
                })
              }
              className="w-full rounded-lg border border-stage-border bg-stage-bg px-2 py-1.5 text-xs text-white"
            >
              <option value={1}>Semínima (1x)</option>
              <option value={2}>Colcheia (2x)</option>
              <option value={3}>Tercina / 6/8 (3x)</option>
              <option value={4}>Semicolcheia (4x)</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs text-slate-400">Pré-Contagem</label>
            <select
              value={clickCfg.count_in_bars}
              onChange={(e) =>
                setClickCfg({
                  ...clickCfg,
                  count_in_bars: Number(e.target.value),
                })
              }
              className="w-full rounded-lg border border-stage-border bg-stage-bg px-2 py-1.5 text-xs text-white"
            >
              <option value={2}>2 Compassos (Intro + 1-4)</option>
              <option value={1}>1 Compasso (1-4)</option>
            </select>
          </div>
        </div>

        <div className="mt-3 flex justify-end">
          <button
            onClick={handleSaveClick}
            disabled={savingClick}
            className="rounded-lg bg-amber-500 px-4 py-1.5 text-xs font-bold text-slate-950 hover:bg-amber-400 disabled:opacity-50"
          >
            {savingClick ? "Regerando Click..." : "Aplicar ao Click"}
          </button>
        </div>
      </div>

      {/* Voz Guia PT-BR */}
      <div className="rounded-2xl border border-stage-border bg-stage-panel p-4 shadow-lg">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Mic className="h-5 w-5 text-cyan-400" />
            <h3 className="text-sm font-bold text-white">Voz Guia Offline (PT-BR)</h3>
          </div>
          <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={guideCfg.enabled}
              onChange={(e) => setGuideCfg({ ...guideCfg, enabled: e.target.checked })}
              className="accent-cyan-400"
            />
            Ativada
          </label>
        </div>

        <div className="grid grid-cols-3 gap-2.5">
          <div>
            <label className="mb-1 block text-xs text-slate-400">Voz Guia PT-BR</label>
            <select
              value={guideCfg.voice_id}
              onChange={(e) =>
                setGuideCfg({
                  ...guideCfg,
                  voice_id: e.target.value as GuideVoiceConfig["voice_id"],
                })
              }
              className="w-full rounded-lg border border-stage-border bg-stage-bg px-2 py-1.5 text-xs text-white"
            >
              <option value="multitracks_ptbr">Multitracks PT-BR (Gravada)</option>
              <option value="piper_faber">Faber (Piper PT-BR Offline)</option>
              <option value="pf_dora">Dora (Kokoro Feminina)</option>
              <option value="pm_alex">Alex (Kokoro Masculino)</option>
              <option value="pm_santa">Santa (Kokoro Grave)</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs text-slate-400">Velocidade</label>
            <input
              type="number"
              step="0.05"
              min="0.8"
              max="1.4"
              value={guideCfg.speed}
              onChange={(e) =>
                setGuideCfg({ ...guideCfg, speed: parseFloat(e.target.value) || 1.05 })
              }
              className="w-full rounded-lg border border-stage-border bg-stage-bg px-2 py-1.5 text-xs text-white"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs text-slate-400">Antecipação (tempos)</label>
            <input
              type="number"
              step="1"
              min="1"
              max="8"
              value={guideCfg.lead_in_beats}
              onChange={(e) =>
                setGuideCfg({
                  ...guideCfg,
                  lead_in_beats: parseFloat(e.target.value) || 4,
                })
              }
              className="w-full rounded-lg border border-stage-border bg-stage-bg px-2 py-1.5 text-xs text-white"
            />
          </div>
        </div>

        <div className="mt-3 flex items-center justify-between gap-2">
          <div className="flex flex-wrap gap-1.5">
            {project.sections.slice(0, 4).map((sec) => (
              <label
                key={sec.id}
                title={`Substituir áudio da cue "${sec.name}" por gravação própria`}
                className="flex cursor-pointer items-center gap-1 rounded border border-stage-border bg-stage-bg px-2 py-1 text-[10px] text-slate-300 hover:border-cyan-500"
              >
                <Upload className="h-3 w-3 text-cyan-400" />
                {sec.name}
                <input
                  type="file"
                  accept=".wav,.mp3"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) void handleCustomVoice(sec.id, f);
                  }}
                />
              </label>
            ))}
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={() => void handlePreviewVoice()}
              disabled={previewing}
              className="flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3 py-1.5 text-xs font-semibold text-cyan-300 hover:bg-cyan-500/20 disabled:opacity-50"
            >
              <Volume2 className="h-3.5 w-3.5" />
              {previewing ? "Ouvindo..." : "Pré-escutar"}
            </button>
            <button
              onClick={handleSaveGuide}
              disabled={savingGuide}
              className="rounded-lg bg-cyan-500 px-4 py-1.5 text-xs font-bold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
            >
              {savingGuide ? "Sintetizando..." : "Regerar Voz Guia"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
});
