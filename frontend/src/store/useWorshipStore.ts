import { create } from "zustand";
import { api, WS_URL } from "../api/client";
import type {
  AudioDevice,
  ChannelMixerState,
  ClickConfig,
  GuideVoiceConfig,
  HealthStatus,
  LivePlaybackState,
  MasterEqConfig,
  PadCatalog,
  RoutingMode,
  SongSection,
  VSProject,
} from "../types/worshipvs";

interface WorshipState {
  health: HealthStatus | null;
  padCatalog: PadCatalog | null;
  isPlayerView: boolean;
  projects: VSProject[];
  activeProject: VSProject | null;
  playback: LivePlaybackState;
  peaks: Record<string, number>;
  audioDevices: AudioDevice[];
  selectedDeviceId: number | null;
  loading: boolean;
  error: string | null;

  init: () => Promise<void>;
  refreshProjects: () => Promise<void>;
  selectProject: (id: string, keepPad?: boolean) => Promise<void>;
  deleteProject: (id: string) => Promise<void>;
  updateMixer: (channels: ChannelMixerState[], routingMode?: RoutingMode) => Promise<void>;
  updateSections: (sections: SongSection[]) => Promise<void>;
  updateClick: (config: ClickConfig) => Promise<void>;
  updateGuide: (config: GuideVoiceConfig) => Promise<void>;
  updateMasterEq: (config: MasterEqConfig) => Promise<void>;
  cancelProject: (id: string) => Promise<void>;
  selectDevice: (deviceId: number | null) => Promise<void>;
  togglePlayerView: (playerOnly?: boolean) => void;
  toggleSpontaneous: (targetSectionId?: string) => Promise<void>;
  updatePad: (patch: { enabled?: boolean; model?: string; key?: string; volume?: number }) => Promise<void>;
  setPlayback: (pb: LivePlaybackState) => void;
  clearError: () => void;
}

const DEFAULT_PLAYBACK: LivePlaybackState = {
  is_playing: false,
  position_sec: 0,
  current_bar: 1,
  current_beat: 1,
  loop_enabled: false,
  loop_count: 0,
  spontaneous_state: "off",
  pad_enabled: false,
  pad_model: "warm_analog",
  pad_key: "C",
  pad_volume: 0.65,
  auto_pad_on_end: false,
  fade_out_active: false,
};

const INITIAL_PLAYER_MODE =
  typeof window !== "undefined" &&
  new URLSearchParams(window.location.search).get("mode") === "player";

let wsRef: WebSocket | null = null;
let mixerTimer: ReturnType<typeof setTimeout> | null = null;
let pendingMixerPayload: { id: string; channels: ChannelMixerState[]; routingMode?: RoutingMode } | null = null;
let padTimer: ReturnType<typeof setTimeout> | null = null;
let pendingPadPatch: { enabled?: boolean; model?: string; key?: string; volume?: number } = {};

export const useWorshipStore = create<WorshipState>((set, get) => ({
  health: null,
  padCatalog: null,
  isPlayerView: INITIAL_PLAYER_MODE,
  projects: [],
  activeProject: null,
  playback: DEFAULT_PLAYBACK,
  peaks: {},
  audioDevices: [],
  selectedDeviceId: null,
  loading: false,
  error: null,

  init: async () => {
    try {
      const [health, projects, devices, padCatalog] = await Promise.all([
        api.health(),
        api.listProjects(),
        api.listAudioDevices(),
        api.getPadCatalog().catch(() => null),
      ]);
      set({
        health,
        projects,
        audioDevices: devices,
        padCatalog,
        isPlayerView: INITIAL_PLAYER_MODE || Boolean(health.player_only),
      });

      if (projects.length > 0 && !get().activeProject) {
        await get().selectProject(projects[0].id);
      }

      if (!wsRef) {
        const connectWs = () => {
          const ws = new WebSocket(WS_URL);
          ws.onmessage = (evt) => {
            try {
              const msg = JSON.parse(evt.data);
              if (msg.type === "live_tick") {
                set({ playback: msg.playback, peaks: msg.peaks || {} });
              } else if (msg.type === "project_progress") {
                const { activeProject, projects: curList } = get();
                const updatedList = curList.map((p) =>
                  p.id === msg.project_id
                    ? {
                        ...p,
                        status: msg.status,
                        progress_pct: msg.progress_pct,
                        current_stage: msg.current_stage,
                        error_message: msg.error_message,
                      }
                    : p
                );
                set({ projects: updatedList });
                if (activeProject && activeProject.id === msg.project_id) {
                  if (msg.status === "pronto" || msg.status === "erro") {
                    void get().selectProject(msg.project_id);
                  } else {
                    set({
                      activeProject: {
                        ...activeProject,
                        status: msg.status,
                        progress_pct: msg.progress_pct,
                        current_stage: msg.current_stage,
                      },
                    });
                  }
                }
              }
            } catch {
              // ignore malformed event
            }
          };
          ws.onclose = () => {
            wsRef = null;
            setTimeout(connectWs, 2000);
          };
          wsRef = ws;
        };
        connectWs();
      }
    } catch (e) {
      set({ error: e instanceof Error ? e.message : "Erro ao conectar ao backend" });
    }
  },

  refreshProjects: async () => {
    const projects = await api.listProjects();
    set({ projects });
  },

  selectProject: async (id: string, keepPad = false) => {
    set({ loading: true, error: null });
    try {
      const proj = await api.getProject(id);
      set({ activeProject: proj, loading: false });
      if (proj.status === "pronto") {
        const pb = await api.liveLoad(proj.id, keepPad);
        set({ playback: pb });
      }
    } catch (e) {
      set({
        loading: false,
        error: e instanceof Error ? e.message : "Erro ao abrir projeto",
      });
    }
  },

  deleteProject: async (id: string) => {
    await api.deleteProject(id);
    const { activeProject } = get();
    const projects = await api.listProjects();
    set({
      projects,
      activeProject: activeProject?.id === id ? projects[0] ?? null : activeProject,
    });
  },

  updateMixer: async (channels, routingMode) => {
    const cur = get().activeProject;
    if (!cur) return;
    // Atualização otimista imediata na UI; coalescência de 120ms no disco/HTTP ao arrastar faders ou knobs MIDI
    const nextProj = { ...cur, channels, routing_mode: routingMode ?? cur.routing_mode };
    set({ activeProject: nextProj });
    pendingMixerPayload = { id: cur.id, channels, routingMode };
    if (mixerTimer) return;
    mixerTimer = setTimeout(() => {
      const payload = pendingMixerPayload;
      pendingMixerPayload = null;
      mixerTimer = null;
      if (!payload) return;
      void api
        .updateMixer(payload.id, payload.channels, payload.routingMode)
        .then((updated) => {
          if (!pendingMixerPayload && get().activeProject?.id === updated.id) {
            set({ activeProject: updated });
          }
        })
        .catch((e) => {
          set({ error: e instanceof Error ? e.message : "Erro ao atualizar mixer" });
        });
    }, 120);
  },

  updateSections: async (sections) => {
    const cur = get().activeProject;
    if (!cur) return;
    set({ loading: true });
    try {
      const updated = await api.updateSections(cur.id, sections);
      set({ activeProject: updated, loading: false });
    } catch (e) {
      set({ loading: false, error: e instanceof Error ? e.message : "Erro ao atualizar seções" });
    }
  },

  updateClick: async (config) => {
    const cur = get().activeProject;
    if (!cur) return;
    set({ loading: true });
    try {
      const updated = await api.updateClick(cur.id, config);
      set({ activeProject: updated, loading: false });
    } catch (e) {
      set({ loading: false, error: e instanceof Error ? e.message : "Erro ao atualizar Click" });
    }
  },

  updateGuide: async (config) => {
    const cur = get().activeProject;
    if (!cur) return;
    set({ loading: true });
    try {
      const updated = await api.updateGuide(cur.id, config);
      set({ activeProject: updated, loading: false });
    } catch (e) {
      set({ loading: false, error: e instanceof Error ? e.message : "Erro ao atualizar Voz Guia" });
    }
  },

  updateMasterEq: async (config) => {
    const cur = get().activeProject;
    if (!cur) return;
    set({ activeProject: { ...cur, master_eq: config } });
    try {
      const updated = await api.updateMasterEq(cur.id, config);
      if (get().activeProject?.id === updated.id) {
        set({ activeProject: updated });
      }
    } catch (e) {
      set({ error: e instanceof Error ? e.message : "Erro ao atualizar EQ Master" });
    }
  },

  cancelProject: async (id) => {
    try {
      await api.cancelProject(id);
      await get().refreshProjects();
    } catch (e) {
      set({ error: e instanceof Error ? e.message : "Erro ao cancelar projeto" });
    }
  },

  selectDevice: async (deviceId) => {
    const pb = await api.setAudioDevice(deviceId);
    set({ selectedDeviceId: deviceId, playback: pb });
  },

  togglePlayerView: (playerOnly) => {
    set((s) => ({
      isPlayerView: playerOnly !== undefined ? playerOnly : !s.isPlayerView,
    }));
  },

  toggleSpontaneous: async (targetSectionId) => {
    const pb = await api.liveSpontaneous("toggle", targetSectionId);
    set({ playback: pb });
  },

  updatePad: async (patch) => {
    set((s) => ({
      playback: {
        ...s.playback,
        ...(patch.enabled !== undefined ? { pad_enabled: patch.enabled } : {}),
        ...(patch.model !== undefined ? { pad_model: patch.model } : {}),
        ...(patch.key !== undefined ? { pad_key: patch.key } : {}),
        ...(patch.volume !== undefined ? { pad_volume: patch.volume } : {}),
      },
    }));
    const isDiscrete = patch.enabled !== undefined || patch.model !== undefined || patch.key !== undefined;
    if (isDiscrete) {
      const merged = { ...pendingPadPatch, ...patch };
      pendingPadPatch = {};
      if (padTimer) {
        clearTimeout(padTimer);
        padTimer = null;
      }
      const pb = await api.livePadUpdate(merged);
      set({ playback: pb });
      return;
    }
    pendingPadPatch = { ...pendingPadPatch, ...patch };
    if (padTimer) return;
    padTimer = setTimeout(() => {
      const p = pendingPadPatch;
      pendingPadPatch = {};
      padTimer = null;
      void api.livePadUpdate(p).then((pb) => {
        if (!pendingPadPatch.volume) set({ playback: pb });
      });
    }, 120);
  },

  setPlayback: (pb) => set({ playback: pb }),
  clearError: () => set({ error: null }),
}));
