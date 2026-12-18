import React from "react";
import { Volume2, Headphones, Radio } from "lucide-react";
import type {
  AudioDevice,
  ChannelMixerState,
  MasterEqConfig,
  RouteTarget,
  RoutingMode,
  VSProject,
} from "../types/worshipvs";

interface Props {
  project: VSProject;
  peaks: Record<string, number>;
  audioDevices: AudioDevice[];
  selectedDeviceId: number | null;
  onSelectDevice: (id: number | null) => void;
  onUpdateMixer: (channels: ChannelMixerState[], routingMode?: RoutingMode) => void;
  onUpdateMasterEq?: (config: MasterEqConfig) => void;
}

export const MixerPanel: React.FC<Props> = ({
  project,
  peaks,
  audioDevices,
  selectedDeviceId,
  onSelectDevice,
  onUpdateMixer,
  onUpdateMasterEq,
}) => {
  const updateChannel = (id: string, patch: Partial<ChannelMixerState>) => {
    const next = project.channels.map((ch) => (ch.id === id ? { ...ch, ...patch } : ch));
    onUpdateMixer(next);
  };

  const applyRoutingPreset = (mode: RoutingMode) => {
    onUpdateMixer(project.channels, mode);
  };

  const routeOptions: { value: RouteTarget; label: string }[] =
    project.routing_mode === "asio_multichannel"
      ? [
          { value: "ASIO_1_2", label: "ASIO 1-2 (VS)" },
          { value: "ASIO_3", label: "ASIO 3 (Click)" },
          { value: "ASIO_4", label: "ASIO 4 (Guia)" },
          { value: "L", label: "Canal L" },
          { value: "R", label: "Canal R" },
        ]
      : [
          { value: "L", label: "L (Fones)" },
          { value: "R", label: "R (Mesa)" },
          { value: "LR", label: "L+R (Estéreo)" },
        ];

  return (
    <div className="rounded-2xl border border-stage-border bg-stage-panel p-4 shadow-lg">
      {/* Cabeçalho do Mixer e Presets */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Volume2 className="h-5 w-5 text-cyan-400" />
          <h3 className="text-base font-bold text-white">Mixer Multipista de VS</h3>
          <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs text-slate-300">
            10 Faixas
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 rounded-xl border border-stage-border bg-stage-bg p-1">
            <button
              onClick={() => applyRoutingPreset("split_lr")}
              className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition ${
                project.routing_mode === "split_lr"
                  ? "bg-cyan-500 text-slate-950"
                  : "text-slate-300 hover:text-white"
              }`}
            >
              <Headphones className="mr-1 inline h-3.5 w-3.5" />
              Split Igreja L/R
            </button>
            <button
              onClick={() => applyRoutingPreset("asio_multichannel")}
              className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition ${
                project.routing_mode === "asio_multichannel"
                  ? "bg-cyan-500 text-slate-950"
                  : "text-slate-300 hover:text-white"
              }`}
            >
              <Radio className="mr-1 inline h-3.5 w-3.5" />
              ASIO Multicanal
            </button>
            <button
              onClick={() => applyRoutingPreset("stereo_mix")}
              className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition ${
                project.routing_mode === "stereo_mix"
                  ? "bg-cyan-500 text-slate-950"
                  : "text-slate-300 hover:text-white"
              }`}
            >
              Ensaio Estéreo
            </button>
          </div>

          <select
            value={selectedDeviceId ?? ""}
            onChange={(e) =>
              onSelectDevice(e.target.value === "" ? null : Number(e.target.value))
            }
            className="max-w-[230px] rounded-xl border border-stage-border bg-stage-bg px-2.5 py-1.5 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
          >
            <option value="">Saída Padrão do Windows</option>
            {audioDevices.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name} ({d.channels}ch)
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Grade de Channel Strips */}
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-5 lg:grid-cols-10">
        {project.channels.map((ch) => {
          const peak = Math.min(1, peaks[ch.id] ?? 0);
          return (
            <div
              key={ch.id}
              className="flex flex-col items-center rounded-xl border border-stage-border bg-stage-card/85 p-2.5"
            >
              {/* Barra de cor + Nome */}
              <div
                className="mb-1.5 h-1.5 w-full rounded-full"
                style={{ backgroundColor: ch.color_hex }}
              />
              <div
                title={ch.name}
                className="mb-2 h-8 text-center text-[11px] font-bold leading-tight text-slate-100"
              >
                {ch.name}
              </div>

              {/* VU + Slider Vertical */}
              <div className="mb-2.5 flex h-32 items-center gap-2">
                <div className="relative h-full w-2 overflow-hidden rounded-full bg-stage-bg">
                  <div
                    style={{ height: `${Math.round(peak * 100)}%` }}
                    className={`absolute bottom-0 w-full transition-all duration-75 ${
                      peak > 0.85
                        ? "bg-rose-500"
                        : peak > 0.6
                        ? "bg-amber-400"
                        : "bg-emerald-400"
                    }`}
                  />
                </div>
                <input
                  type="range"
                  min={0}
                  max={1.5}
                  step={0.01}
                  value={ch.volume}
                  onChange={(e) =>
                    updateChannel(ch.id, { volume: parseFloat(e.target.value) })
                  }
                  style={{ writingMode: "vertical-lr", direction: "rtl" }}
                  className="h-28 w-5 cursor-pointer accent-cyan-400"
                />
              </div>

              <div className="mb-2 font-mono text-[10px] text-slate-400">
                {Math.round(ch.volume * 100)}%
              </div>

              {/* Mute / Solo */}
              <div className="mb-2 flex w-full gap-1">
                <button
                  onClick={() => updateChannel(ch.id, { mute: !ch.mute })}
                  className={`flex-1 rounded py-1 text-[11px] font-bold transition ${
                    ch.mute
                      ? "bg-rose-600 text-white"
                      : "bg-stage-bg text-slate-400 hover:text-white"
                  }`}
                >
                  M
                </button>
                <button
                  onClick={() => updateChannel(ch.id, { solo: !ch.solo })}
                  className={`flex-1 rounded py-1 text-[11px] font-bold transition ${
                    ch.solo
                      ? "bg-amber-500 text-slate-950"
                      : "bg-stage-bg text-slate-400 hover:text-white"
                  }`}
                >
                  S
                </button>
              </div>

              {/* Roteamento L / R / ASIO */}
              <select
                value={ch.route_target}
                onChange={(e) => {
                  const rt = e.target.value as RouteTarget;
                  const pan = rt === "L" ? -1.0 : rt === "R" ? 1.0 : 0.0;
                  updateChannel(ch.id, { route_target: rt, pan });
                }}
                className="w-full rounded border border-stage-border bg-stage-bg px-1 py-1 text-[10px] font-semibold text-cyan-300 focus:outline-none"
              >
                {routeOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          );
        })}
      </div>

      {/* Master Banda: EQ 3 Bandas Leve + Limiter -1 dBFS */}
      {onUpdateMasterEq && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-stage-border bg-stage-bg/75 px-3.5 py-2.5 text-xs">
          <div className="flex items-center gap-2">
            <span className="font-bold text-cyan-300">Master Banda (Mesa R):</span>
            <button
              type="button"
              onClick={() =>
                onUpdateMasterEq({
                  low_db: project.master_eq?.low_db ?? 0,
                  mid_db: project.master_eq?.mid_db ?? 0,
                  high_db: project.master_eq?.high_db ?? 0,
                  limiter_enabled: !(project.master_eq?.limiter_enabled ?? true),
                })
              }
              className={`rounded-lg px-2.5 py-1 text-[11px] font-bold transition ${
                project.master_eq?.limiter_enabled ?? true
                  ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40"
                  : "bg-stage-card text-slate-400 border border-stage-border"
              }`}
            >
              Limiter -1 dBFS: {(project.master_eq?.limiter_enabled ?? true) ? "ON" : "OFF"}
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-4">
            {(
              [
                { key: "low_db", label: "Grave" },
                { key: "mid_db", label: "Médio" },
                { key: "high_db", label: "Agudo" },
              ] as const
            ).map((band) => {
              const curEq: MasterEqConfig = project.master_eq ?? {
                low_db: 0,
                mid_db: 0,
                high_db: 0,
                limiter_enabled: true,
              };
              const val = curEq[band.key];
              return (
                <label key={band.key} className="flex items-center gap-2 text-slate-300">
                  <span className="w-11 font-semibold">{band.label}</span>
                  <input
                    type="range"
                    min={-6}
                    max={6}
                    step={0.5}
                    value={val}
                    onChange={(e) =>
                      onUpdateMasterEq({ ...curEq, [band.key]: parseFloat(e.target.value) })
                    }
                    className="w-20 cursor-pointer accent-cyan-400"
                  />
                  <span className="w-11 text-right font-mono text-[11px] text-cyan-300">
                    {val > 0 ? `+${val.toFixed(1)}` : val.toFixed(1)}dB
                  </span>
                </label>
              );
            })}
            <button
              type="button"
              onClick={() =>
                onUpdateMasterEq({
                  low_db: 0,
                  mid_db: 0,
                  high_db: 0,
                  limiter_enabled: project.master_eq?.limiter_enabled ?? true,
                })
              }
              className="rounded border border-stage-border px-2 py-0.5 text-[10px] text-slate-400 hover:text-white"
            >
              Zerar EQ
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
