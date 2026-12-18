import React, { useEffect, useState } from "react";
import { Cable, Trash2, X, Radio } from "lucide-react";
import type { MidiActionId, MidiBinding } from "../types/worshipvs";

const STORAGE_KEY = "worshipvs_midi_bindings_v1";

export const MIDI_ACTIONS: { id: MidiActionId; label: string; kind: "note" | "cc" }[] = [
  { id: "play_pause", label: "Play / Pausar VS", kind: "note" },
  { id: "stop", label: "Parar (Stop)", kind: "note" },
  { id: "spontaneous", label: "Botão ESPONTÂNEO (Entrar / Voltar)", kind: "note" },
  { id: "exit_loop", label: "Sair do Loop Atual", kind: "note" },
  { id: "pad_toggle", label: "Ligar / Desligar Pad Contínuo", kind: "note" },
  { id: "next_song", label: "Próxima Música do Repertório", kind: "note" },
  { id: "section_1", label: "Ir para Seção 1", kind: "note" },
  { id: "section_2", label: "Ir para Seção 2", kind: "note" },
  { id: "section_3", label: "Ir para Seção 3", kind: "note" },
  { id: "section_4", label: "Ir para Seção 4", kind: "note" },
  { id: "section_5", label: "Ir para Seção 5", kind: "note" },
  { id: "section_6", label: "Ir para Seção 6", kind: "note" },
  { id: "cc_click_vol", label: "Fader MIDI: Volume do Click", kind: "cc" },
  { id: "cc_guide_vol", label: "Fader MIDI: Volume da Voz Guia", kind: "cc" },
  { id: "cc_pad_vol", label: "Fader MIDI: Volume do Pad Contínuo", kind: "cc" },
];

export function loadMidiBindings(): MidiBinding[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function saveMidiBindings(bindings: MidiBinding[]): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(bindings));
}

export function useMidiController(
  bindings: MidiBinding[],
  learningAction: MidiActionId | null,
  onLearned: (binding: MidiBinding) => void,
  onTrigger: (action: MidiActionId, valueNormalized: number) => void
) {
  const [devices, setDevices] = useState<string[]>([]);
  const [supported, setSupported] = useState<boolean>(true);
  const [lastEventText, setLastEventText] = useState<string>("Nenhum sinal MIDI recebido");

  useEffect(() => {
    const nav = navigator as Navigator & {
      requestMIDIAccess?: () => Promise<{
        inputs: Map<string, { name?: string; onmidimessage: ((ev: { data: Uint8Array }) => void) | null }>;
        onstatechange: (() => void) | null;
      }>;
    };

    if (!nav.requestMIDIAccess) {
      setSupported(false);
      return;
    }

    let cancelled = false;
    let midiAccessRef: Awaited<ReturnType<NonNullable<typeof nav.requestMIDIAccess>>> | null = null;

    const attachInputs = () => {
      if (!midiAccessRef || cancelled) return;
      const names: string[] = [];
      midiAccessRef.inputs.forEach((input) => {
        names.push(input.name || "Controlador MIDI");
        input.onmidimessage = (ev) => {
          const data = ev.data;
          if (!data || data.length < 3) return;
          const status = data[0] & 0xf0;
          const channel = (data[0] & 0x0f) + 1;
          const d1 = data[1];
          const d2 = data[2];

          let msgType: "note" | "cc" | null = null;
          if (status === 0x90 && d2 > 0) msgType = "note";
          else if (status === 0xb0) msgType = "cc";
          if (!msgType) return;

          setLastEventText(
            `${msgType === "note" ? "Nota" : "CC"} #${d1} (Canal ${channel}, Valor ${d2})`
          );

          if (learningAction) {
            onLearned({
              action: learningAction,
              type: msgType,
              channel,
              number: d1,
            });
            return;
          }

          for (const b of bindings) {
            if (b.type === msgType && b.channel === channel && b.number === d1) {
              onTrigger(b.action, d2 / 127);
            }
          }
        };
      });
      setDevices(names);
    };

    nav
      .requestMIDIAccess()
      .then((access) => {
        if (cancelled) return;
        midiAccessRef = access;
        attachInputs();
        access.onstatechange = attachInputs;
      })
      .catch(() => {
        if (!cancelled) setSupported(false);
      });

    return () => {
      cancelled = true;
      if (midiAccessRef) {
        midiAccessRef.inputs.forEach((inp) => {
          inp.onmidimessage = null;
        });
      }
    };
  }, [bindings, learningAction, onLearned, onTrigger]);

  return { supported, devices, lastEventText };
}

interface ModalProps {
  open: boolean;
  onClose: () => void;
  bindings: MidiBinding[];
  learningAction: MidiActionId | null;
  setLearningAction: (a: MidiActionId | null) => void;
  onDeleteBinding: (action: MidiActionId) => void;
  devices: string[];
  supported: boolean;
  lastEventText: string;
}

export const MidiMappingModal: React.FC<ModalProps> = ({
  open,
  onClose,
  bindings,
  learningAction,
  setLearningAction,
  onDeleteBinding,
  devices,
  supported,
  lastEventText,
}) => {
  if (!open) return null;

  const bindingByAction = new Map(bindings.map((b) => [b.action, b]));

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="flex max-h-[88vh] w-full max-w-2xl flex-col rounded-2xl border border-stage-border bg-stage-panel p-5 shadow-2xl">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Cable className="h-5 w-5 text-cyan-400" />
            <h2 className="text-lg font-bold text-white">Controlador MIDI &amp; Pedais (MIDI Learn)</h2>
          </div>
          <button
            onClick={() => {
              setLearningAction(null);
              onClose();
            }}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="mb-3 rounded-xl border border-stage-border bg-stage-bg p-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-slate-300">
              Dispositivos detectados:{" "}
              <strong className="text-cyan-300">
                {!supported
                  ? "Web MIDI indisponível"
                  : devices.length > 0
                  ? devices.join(", ")
                  : "Nenhum controlador USB-MIDI conectado"}
              </strong>
            </span>
            <span className="flex items-center gap-1 font-mono text-[11px] text-emerald-300">
              <Radio className="h-3.5 w-3.5" /> {lastEventText}
            </span>
          </div>
          <p className="mt-1 text-[11px] text-slate-400">
            Clique em <strong>Mapear (Aprender)</strong> ao lado de qualquer comando e pise no pedal ou toque o botão/fader do seu controlador MIDI.
          </p>
        </div>

        <div className="flex-1 space-y-1.5 overflow-y-auto pr-1">
          {MIDI_ACTIONS.map((item) => {
            const bound = bindingByAction.get(item.id);
            const isLearning = learningAction === item.id;
            return (
              <div
                key={item.id}
                className="flex items-center justify-between rounded-xl border border-stage-border bg-stage-card/70 px-3 py-2"
              >
                <div>
                  <div className="text-xs font-bold text-white">{item.label}</div>
                  <div className="text-[11px] text-slate-400">
                    {bound
                      ? `Mapeado: ${bound.type === "note" ? "Nota" : "CC"} #${bound.number} (Canal ${bound.channel})`
                      : "Não mapeado"}
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setLearningAction(isLearning ? null : item.id)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                      isLearning
                        ? "animate-pulse bg-amber-500 text-slate-950"
                        : "bg-cyan-500/15 text-cyan-300 hover:bg-cyan-500/25"
                    }`}
                  >
                    {isLearning ? "Aguardando MIDI..." : "Mapear (Aprender)"}
                  </button>
                  {bound && (
                    <button
                      type="button"
                      onClick={() => onDeleteBinding(item.id)}
                      title="Remover mapeamento"
                      className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-500/20 hover:text-rose-300"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
