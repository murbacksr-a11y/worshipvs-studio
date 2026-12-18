import React, { useEffect, useState } from "react";
import {
  ListMusic,
  Wifi,
  Send,
  X,
  Plus,
  Trash2,
  Play,
  Copy,
  Check,
  Radio,
  FileDown,
} from "lucide-react";
import { api } from "../api/client";
import type {
  MidiOutConfig,
  RemoteInfo,
  SetlistItem,
  VSProject,
  WorshipSetlist,
} from "../types/worshipvs";

interface Props {
  open: boolean;
  onClose: () => void;
  projects: VSProject[];
  onPlayFromSetlist: (projectId: string, keepPad: boolean) => Promise<void>;
}

export const StageExtrasModal: React.FC<Props> = ({
  open,
  onClose,
  projects,
  onPlayFromSetlist,
}) => {
  const [tab, setTab] = useState<"setlist" | "remote" | "midi_out">("setlist");

  // Setlist state
  const [setlists, setSetlists] = useState<WorshipSetlist[]>([]);
  const [draftName, setDraftName] = useState("Culto Domingo");
  const [draftItems, setDraftItems] = useState<SetlistItem[]>([]);
  const [keepPad, setKeepPad] = useState(true);

  // Remote Wi-Fi state
  const [remoteInfo, setRemoteInfo] = useState<RemoteInfo | null>(null);
  const [copied, setCopied] = useState(false);

  // MIDI Out state
  const [midiPorts, setMidiPorts] = useState<string[]>([]);
  const [midiCfg, setMidiCfg] = useState<MidiOutConfig | null>(null);
  const [midiStatus, setMidiStatus] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    void api.listSetlists().then(setSetlists);
    void api.getRemoteInfo().then(setRemoteInfo);
    void Promise.all([api.getMidiOutPorts(), api.getMidiOutConfig()]).then(
      ([portsRes, cfg]) => {
        setMidiPorts(portsRes.ports);
        setMidiCfg(cfg);
      }
    );
  }, [open]);

  if (!open) return null;

  const readyProjects = projects.filter((p) => p.status === "pronto");

  const handleAddProjectToDraft = (p: VSProject) => {
    setDraftItems((prev) => [
      ...prev,
      {
        project_id: p.id,
        name: p.name,
        musical_key: p.analysis.musical_key,
        bpm: p.analysis.bpm_mean,
        keep_pad_transition: keepPad,
        pad_model: "warm_analog",
      },
    ]);
  };

  const handleSaveSetlist = async () => {
    if (!draftName.trim() || draftItems.length === 0) return;
    const saved = await api.saveSetlist({
      id: "",
      name: draftName.trim(),
      items: draftItems,
    });
    setSetlists((prev) => [saved, ...prev.filter((s) => s.id !== saved.id)]);
  };

  const handleSaveMidiOut = async () => {
    if (!midiCfg) return;
    const saved = await api.saveMidiOutConfig(midiCfg);
    setMidiCfg(saved);
    setMidiStatus("Configuração MIDI Out salva!");
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="flex max-h-[90vh] w-full max-w-3xl flex-col rounded-2xl border border-stage-border bg-stage-panel p-5 shadow-2xl">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <button
              onClick={() => setTab("setlist")}
              className={`flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-bold transition ${
                tab === "setlist"
                  ? "bg-cyan-500 text-slate-950"
                  : "bg-stage-card text-slate-300 hover:text-white"
              }`}
            >
              <ListMusic className="h-4 w-4" /> Setlist do Culto
            </button>
            <button
              onClick={() => setTab("remote")}
              className={`flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-bold transition ${
                tab === "remote"
                  ? "bg-cyan-500 text-slate-950"
                  : "bg-stage-card text-slate-300 hover:text-white"
              }`}
            >
              <Wifi className="h-4 w-4" /> Controle Remoto Wi-Fi
            </button>
            <button
              onClick={() => setTab("midi_out")}
              className={`flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-bold transition ${
                tab === "midi_out"
                  ? "bg-cyan-500 text-slate-950"
                  : "bg-stage-card text-slate-300 hover:text-white"
              }`}
            >
              <Send className="h-4 w-4" /> Telão / Iluminação (MIDI Out)
            </button>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto pr-1">
          {tab === "setlist" && (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {/* Criar Setlist */}
              <div className="space-y-2.5 rounded-xl border border-stage-border bg-stage-bg p-3.5">
                <div className="text-xs font-bold uppercase text-cyan-300">
                  Montar Ordem do Culto
                </div>
                <input
                  value={draftName}
                  onChange={(e) => setDraftName(e.target.value)}
                  placeholder="Nome do Setlist (ex: Culto Domingo Noite)"
                  className="w-full rounded-lg border border-stage-border bg-stage-card px-2.5 py-1.5 text-xs text-white"
                />
                <label className="flex cursor-pointer items-center gap-2 text-[11px] text-slate-300">
                  <input
                    type="checkbox"
                    checked={keepPad}
                    onChange={(e) => setKeepPad(e.target.checked)}
                    className="accent-purple-400"
                  />
                  Manter Pad Contínuo ligado na troca entre músicas
                </label>

                <div className="text-[11px] text-slate-400">Clique p/ adicionar músicas:</div>
                <div className="max-h-32 space-y-1 overflow-y-auto">
                  {readyProjects.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => handleAddProjectToDraft(p)}
                      className="flex w-full items-center justify-between rounded-lg bg-stage-card px-2.5 py-1.5 text-left text-xs text-slate-200 hover:bg-slate-700"
                    >
                      <span className="truncate">{p.name}</span>
                      <Plus className="h-3.5 w-3.5 shrink-0 text-cyan-400" />
                    </button>
                  ))}
                </div>

                {draftItems.length > 0 && (
                  <div className="space-y-1 border-t border-stage-border pt-2">
                    <div className="text-[11px] font-bold text-slate-300">
                      Ordem selecionada ({draftItems.length}):
                    </div>
                    {draftItems.map((it, idx) => (
                      <div
                        key={`${it.project_id}_${idx}`}
                        className="flex items-center justify-between rounded bg-stage-card/70 px-2 py-1 text-xs"
                      >
                        <span className="truncate">
                          {idx + 1}. {it.name} ({it.musical_key})
                        </span>
                        <button
                          onClick={() =>
                            setDraftItems(draftItems.filter((_, i) => i !== idx))
                          }
                          className="text-rose-400"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ))}
                    <button
                      onClick={() => void handleSaveSetlist()}
                      className="w-full rounded-lg bg-emerald-500 py-2 text-xs font-bold text-slate-950 hover:bg-emerald-400"
                    >
                      Salvar Setlist
                    </button>
                  </div>
                )}
              </div>

              {/* Setlists Salvos */}
              <div className="space-y-2.5 rounded-xl border border-stage-border bg-stage-bg p-3.5">
                <div className="text-xs font-bold uppercase text-emerald-300">
                  Setlists Salvos ({setlists.length})
                </div>
                {setlists.length === 0 ? (
                  <div className="text-xs text-slate-500">
                    Nenhum setlist salvo ainda. Monte a lista ao lado e salve.
                  </div>
                ) : (
                  setlists.map((sl) => (
                    <div
                      key={sl.id}
                      className="space-y-1.5 rounded-xl border border-stage-border bg-stage-card p-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-bold text-white">{sl.name}</span>
                        <div className="flex items-center gap-2">
                          <button
                            onClick={async () => {
                              await api.downloadExportFile(
                                api.getSetlistPdfUrl(sl.id),
                                `${sl.name}_Culto_Completo.pdf`
                              );
                            }}
                            title="Baixar PDF único com capa do culto e fichas de todas as músicas"
                            className="flex items-center gap-1 rounded-lg bg-cyan-500/15 px-2 py-1 text-[11px] font-bold text-cyan-300 hover:bg-cyan-500/25"
                          >
                            <FileDown className="h-3.5 w-3.5" />
                            PDF do Culto
                          </button>
                          <button
                            onClick={async () => {
                              await api.deleteSetlist(sl.id);
                              setSetlists(setlists.filter((s) => s.id !== sl.id));
                            }}
                            className="text-slate-400 hover:text-rose-400"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                      <div className="space-y-1">
                        {sl.items.map((it, i) => (
                          <button
                            key={`${it.project_id}_${i}`}
                            onClick={() => {
                              void onPlayFromSetlist(it.project_id, it.keep_pad_transition);
                              onClose();
                            }}
                            className="flex w-full items-center justify-between rounded-lg bg-stage-bg px-2.5 py-1.5 text-xs text-slate-200 hover:border hover:border-cyan-400"
                          >
                            <span className="truncate">
                              {i + 1}. {it.name} • <strong>{it.musical_key}</strong> ({it.bpm.toFixed(0)} BPM)
                            </span>
                            <Play className="h-3.5 w-3.5 text-emerald-400" />
                          </button>
                        ))}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}

          {tab === "remote" && (
            <div className="flex flex-col items-center rounded-xl border border-stage-border bg-stage-bg p-6 text-center">
              <Radio className="mb-2 h-8 w-8 text-cyan-400" />
              <h3 className="text-base font-bold text-white">
                Controle Remoto no Celular / Tablet (Mesmo Wi-Fi)
              </h3>
              <p className="mt-1 max-w-md text-xs text-slate-400">
                Escaneie o QR Code abaixo com a câmera do celular do baterista ou ministro de louvor para controlar Play, Loop, Seções e Botão Espontâneo em tempo real:
              </p>

              {remoteInfo?.qr_svg ? (
                <div
                  className="my-4 rounded-2xl bg-white p-3 shadow-lg"
                  dangerouslySetInnerHTML={{ __html: remoteInfo.qr_svg }}
                />
              ) : (
                <div className="my-4 text-xs text-amber-300">Carregando QR Code...</div>
              )}

              {remoteInfo && (
                <div className="flex items-center gap-2 rounded-xl border border-stage-border bg-stage-card px-4 py-2">
                  <span className="font-mono text-sm font-bold text-cyan-300">
                    {remoteInfo.url}
                  </span>
                  <button
                    onClick={() => {
                      void navigator.clipboard.writeText(remoteInfo.url);
                      setCopied(true);
                      setTimeout(() => setCopied(false), 1800);
                    }}
                    className="rounded-lg bg-slate-800 px-2.5 py-1 text-xs text-white hover:bg-slate-700"
                  >
                    {copied ? <Check className="h-4 w-4 text-emerald-400" /> : <Copy className="h-4 w-4" />}
                  </button>
                </div>
              )}
            </div>
          )}

          {tab === "midi_out" && midiCfg && (
            <div className="space-y-3 rounded-xl border border-stage-border bg-stage-bg p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-bold text-white">
                    Gatilhos MIDI Out (Holyrics / ProPresenter / DMX)
                  </h3>
                  <p className="text-[11px] text-slate-400">
                    Envia uma Nota ou Program Change automaticamente quando o VS entra em cada seção (ex.: via porta virtual loopMIDI).
                  </p>
                </div>
                <label className="flex cursor-pointer items-center gap-2 text-xs font-bold text-cyan-300">
                  <input
                    type="checkbox"
                    checked={midiCfg.enabled}
                    onChange={(e) => setMidiCfg({ ...midiCfg, enabled: e.target.checked })}
                    className="accent-cyan-400"
                  />
                  Ativar MIDI Out
                </label>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs text-slate-400">Porta de Saída MIDI</label>
                  <select
                    value={midiCfg.port_name ?? ""}
                    onChange={(e) =>
                      setMidiCfg({ ...midiCfg, port_name: e.target.value || null })
                    }
                    className="w-full rounded-lg border border-stage-border bg-stage-card px-2.5 py-1.5 text-xs text-white"
                  >
                    <option value="">Selecione uma porta MIDI...</option>
                    {midiPorts.map((p) => (
                      <option key={p} value={p}>
                        {p}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-slate-400">Canal MIDI (1–16)</label>
                  <input
                    type="number"
                    min={1}
                    max={16}
                    value={midiCfg.channel}
                    onChange={(e) =>
                      setMidiCfg({ ...midiCfg, channel: Number(e.target.value) || 1 })
                    }
                    className="w-full rounded-lg border border-stage-border bg-stage-card px-2.5 py-1.5 text-xs text-white"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                {Object.entries(midiCfg.triggers).map(([secName, trig]) => (
                  <div
                    key={secName}
                    className="flex items-center justify-between gap-2 rounded-lg border border-stage-border bg-stage-card px-2.5 py-2"
                  >
                    <span className="text-xs font-bold text-white">{secName}</span>
                    <div className="flex items-center gap-1">
                      <select
                        value={trig.type}
                        onChange={(e) =>
                          setMidiCfg({
                            ...midiCfg,
                            triggers: {
                              ...midiCfg.triggers,
                              [secName]: {
                                ...trig,
                                type: e.target.value as "note" | "pc",
                              },
                            },
                          })
                        }
                        className="rounded bg-stage-bg px-1 py-0.5 text-[11px] text-slate-200"
                      >
                        <option value="note">Nota</option>
                        <option value="pc">PC</option>
                      </select>
                      <input
                        type="number"
                        min={0}
                        max={127}
                        value={trig.number}
                        onChange={(e) =>
                          setMidiCfg({
                            ...midiCfg,
                            triggers: {
                              ...midiCfg.triggers,
                              [secName]: {
                                ...trig,
                                number: Number(e.target.value) || 0,
                              },
                            },
                          })
                        }
                        className="w-12 rounded bg-stage-bg px-1.5 py-0.5 text-xs text-cyan-300"
                      />
                      <button
                        type="button"
                        onClick={() =>
                          void api.testMidiOut(trig.type, trig.number, midiCfg.channel)
                        }
                        className="rounded bg-cyan-500/20 px-1.5 py-0.5 text-[10px] font-bold text-cyan-300 hover:bg-cyan-500/35"
                      >
                        Testar
                      </button>
                    </div>
                  </div>
                ))}
              </div>

              <div className="flex items-center justify-between pt-2">
                <span className="text-xs text-emerald-300">{midiStatus || ""}</span>
                <button
                  onClick={() => void handleSaveMidiOut()}
                  className="rounded-xl bg-cyan-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-cyan-400"
                >
                  Salvar Gatilhos MIDI Out
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
