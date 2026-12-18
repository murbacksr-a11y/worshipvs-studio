import type {
  AudioDevice,
  ChannelMixerState,
  ClickConfig,
  GridMode,
  GuideVoiceConfig,
  HealthStatus,
  LivePlaybackState,
  MasterEqConfig,
  MidiOutConfig,
  PadCatalog,
  ProcessingProfile,
  RemoteInfo,
  RoutingMode,
  SongSection,
  VSProject,
  WorshipSetlist,
} from "../types/worshipvs";

const API_BASE =
  (window as unknown as { worshipElectron?: { apiBaseUrl?: string } })
    ?.worshipElectron?.apiBaseUrl ?? "http://127.0.0.1:8765";

export const WS_URL = API_BASE.replace(/^http/, "ws") + "/ws";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(txt || `Erro HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => req<HealthStatus>("/api/health"),
  listProjects: () => req<VSProject[]>("/api/projects"),
  getProject: (id: string) => req<VSProject>(`/api/projects/${id}`),
  deleteProject: (id: string) =>
    req<{ ok: boolean }>(`/api/projects/${id}`, { method: "DELETE" }),

  importProject: async (params: {
    file: File;
    name?: string;
    gridMode: GridMode;
    routingMode: RoutingMode;
    processingProfile: ProcessingProfile;
    targetBpm?: number;
    clickTimbre?: ClickConfig["timbre"];
    countInBars?: number;
    accentFirstBeat?: boolean;
    guideVoiceId?: GuideVoiceConfig["voice_id"];
    autoNormalize?: boolean;
  }): Promise<VSProject> => {
    const fd = new FormData();
    fd.append("file", params.file);
    if (params.name) fd.append("name", params.name);
    fd.append("grid_mode", params.gridMode);
    fd.append("routing_mode", params.routingMode);
    fd.append("processing_profile", params.processingProfile);
    if (params.targetBpm) fd.append("target_bpm", String(params.targetBpm));
    if (params.clickTimbre) fd.append("click_timbre", params.clickTimbre);
    if (params.countInBars !== undefined) fd.append("count_in_bars", String(params.countInBars));
    if (params.accentFirstBeat !== undefined)
      fd.append("accent_first_beat", params.accentFirstBeat ? "true" : "false");
    if (params.guideVoiceId) fd.append("guide_voice_id", params.guideVoiceId);
    if (params.autoNormalize !== undefined)
      fd.append("auto_normalize", params.autoNormalize ? "true" : "false");
    return req<VSProject>("/api/projects/import", { method: "POST", body: fd });
  },

  cancelProject: (projectId: string) =>
    req<VSProject>(`/api/projects/${projectId}/cancel`, { method: "POST" }),

  updateMasterEq: (projectId: string, config: MasterEqConfig) =>
    req<VSProject>(`/api/projects/${projectId}/master-eq`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(config),
    }),

  updateMixer: (
    projectId: string,
    channels: ChannelMixerState[],
    routingMode?: RoutingMode
  ) =>
    req<VSProject>(`/api/projects/${projectId}/mixer`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ channels, routing_mode: routingMode }),
    }),

  updateSections: (projectId: string, sections: SongSection[]) =>
    req<VSProject>(`/api/projects/${projectId}/sections`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sections }),
    }),

  updateClick: (projectId: string, config: ClickConfig) =>
    req<VSProject>(`/api/projects/${projectId}/click`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(config),
    }),

  updateGuide: (projectId: string, config: GuideVoiceConfig) =>
    req<VSProject>(`/api/projects/${projectId}/guide`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(config),
    }),

  uploadCustomCue: async (projectId: string, secId: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<VSProject>(`/api/projects/${projectId}/sections/${secId}/custom-cue`, {
      method: "POST",
      body: fd,
    });
  },

  previewGuideVoice: async (text: string, voiceId: string, speed: number): Promise<Blob> => {
    const res = await fetch(`${API_BASE}/api/guide/preview`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, voice_id: voiceId, speed }),
    });
    if (!res.ok) throw new Error("Falha ao gerar pré-escuta da Voz Guia");
    return res.blob();
  },

  listAudioDevices: () => req<AudioDevice[]>("/api/audio-devices"),
  setAudioDevice: (deviceId: number | null) =>
    req<LivePlaybackState>("/api/live/device", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ device_id: deviceId }),
    }),

  liveLoad: (projectId: string, keepPad = false) =>
    req<LivePlaybackState>(`/api/live/load/${projectId}?keep_pad=${keepPad ? "true" : "false"}`, {
      method: "POST",
    }),
  livePlay: () => req<LivePlaybackState>("/api/live/play", { method: "POST" }),
  livePause: () => req<LivePlaybackState>("/api/live/pause", { method: "POST" }),
  liveStop: () => req<LivePlaybackState>("/api/live/stop", { method: "POST" }),
  liveFadeStop: (durationSec = 3.0, keepPad = false) =>
    req<LivePlaybackState>("/api/live/fade-stop", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ duration_sec: durationSec, keep_pad: keepPad }),
    }),
  liveAutoPad: (enabled: boolean) =>
    req<LivePlaybackState>("/api/live/auto-pad", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled }),
    }),
  liveSeek: (positionSec: number) =>
    req<LivePlaybackState>("/api/live/seek", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ position_sec: positionSec }),
    }),
  liveToggleLoop: (secId: string) =>
    req<LivePlaybackState>(`/api/live/loop/${secId}`, { method: "POST" }),
  liveJumpSection: (secId: string) =>
    req<LivePlaybackState>(`/api/live/jump/${secId}`, { method: "POST" }),
  liveExitLoop: () =>
    req<LivePlaybackState>("/api/live/exit-loop", { method: "POST" }),

  getPadCatalog: () => req<PadCatalog>("/api/pads/catalog"),
  livePadUpdate: (patch: {
    enabled?: boolean;
    model?: string;
    key?: string;
    volume?: number;
  }) =>
    req<LivePlaybackState>("/api/live/pad", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }),
  liveSpontaneous: (action: "toggle" | "enter" | "exit" = "toggle", targetSectionId?: string) =>
    req<LivePlaybackState>("/api/live/spontaneous", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, target_section_id: targetSectionId }),
    }),

  exportReaper: (projectId: string, openInReaper: boolean) =>
    req<{ ok: boolean; rpp_path: string; reaper_opened?: boolean; warning?: string | null }>(
      `/api/projects/${projectId}/export-reaper`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ open_in_reaper: openInReaper }),
      }
    ),

  exportAll: (
    projectId: string,
    opts: { target_dir?: string | null; include_backings?: boolean; include_zip?: boolean }
  ) =>
    req<{ ok: boolean; target_dir: string; files: string[] }>(
      `/api/projects/${projectId}/export-all`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(opts),
      }
    ),

  downloadExportFile: async (url: string, fallbackFilename: string): Promise<void> => {
    const res = await fetch(url);
    if (!res.ok) {
      let msg = `Erro HTTP ${res.status}`;
      try {
        const j = (await res.json()) as { detail?: string };
        if (j?.detail) msg = j.detail;
      } catch {
        const txt = await res.text();
        if (txt) msg = txt;
      }
      throw new Error(msg);
    }
    const cd = res.headers.get("Content-Disposition") || "";
    const utf8Match = cd.match(/filename\*=UTF-8''([^;]+)/i);
    const asciiMatch = cd.match(/filename="?([^";]+)"?/i);
    const finalName = utf8Match
      ? decodeURIComponent(utf8Match[1])
      : asciiMatch
      ? asciiMatch[1]
      : fallbackFilename;

    const blob = await res.blob();
    const objUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objUrl;
    a.download = finalName;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
  },

  getPortableZipUrl: (projectId: string) =>
    `${API_BASE}/api/projects/${projectId}/export-portable`,

  getExportMp3Url: (projectId: string, mode: "instruments" | "vocals" | "backings") =>
    `${API_BASE}/api/projects/${projectId}/export-mp3?mode=${mode}`,

  getSetlistPdfUrl: (setlistId: string) =>
    `${API_BASE}/api/setlists/${setlistId}/export-pdf`,

  transcribeLyrics: (projectId: string) =>
    req<VSProject>(`/api/projects/${projectId}/transcribe-lyrics`, { method: "POST" }),

  fetchLyricsOnline: (projectId: string, artist = "") =>
    req<VSProject>(`/api/projects/${projectId}/fetch-lyrics`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ artist }),
    }),

  alignBeat1: (projectId: string, beat1Sec: number) =>
    req<VSProject>(`/api/projects/${projectId}/align-beat1`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ beat1_sec: beat1Sec }),
    }),

  updateLyrics: (
    projectId: string,
    lyricsText: string,
    musicalKey?: string,
    bandNotes?: string
  ) =>
    req<VSProject>(`/api/projects/${projectId}/lyrics`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        lyrics_text: lyricsText,
        musical_key: musicalKey,
        band_notes: bandNotes,
      }),
    }),

  getExportPdfUrl: (projectId: string) =>
    `${API_BASE}/api/projects/${projectId}/export-pdf`,

  transposeProject: (projectId: string, semitones: number, targetBpm?: number) =>
    req<VSProject>(`/api/projects/${projectId}/transpose`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ semitones, target_bpm: targetBpm }),
    }),

  listSetlists: () => req<WorshipSetlist[]>("/api/setlists"),
  saveSetlist: (setlist: WorshipSetlist) =>
    req<WorshipSetlist>("/api/setlists", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(setlist),
    }),
  deleteSetlist: (id: string) =>
    req<{ ok: boolean }>(`/api/setlists/${id}`, { method: "DELETE" }),

  getMidiOutPorts: () => req<{ ports: string[] }>("/api/midi-out/ports"),
  getMidiOutConfig: () => req<MidiOutConfig>("/api/midi-out/config"),
  saveMidiOutConfig: (cfg: MidiOutConfig) =>
    req<MidiOutConfig>("/api/midi-out/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(cfg),
    }),
  testMidiOut: (type: "note" | "pc", number: number, channel: number) =>
    req<{ ok: boolean }>("/api/midi-out/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ type, number, channel }),
    }),

  getRemoteInfo: () => req<RemoteInfo>("/api/remote/info"),
};
