export type GridMode = "tempo_map" | "grid_fixo";
export type RoutingMode = "split_lr" | "asio_multichannel" | "stereo_mix";
export type ProcessingProfile = "rapido" | "cpu_otimizado" | "maxima_fidelidade";
export type SectionType =
  | "Intro"
  | "Verso"
  | "Pré-Refrão"
  | "Refrão"
  | "Ponte"
  | "Solo"
  | "Ministrando"
  | "Final";

export type RouteTarget = "L" | "R" | "LR" | "ASIO_1_2" | "ASIO_3" | "ASIO_4";

export interface TempoPoint {
  time_sec: number;
  bar: number;
  bpm: number;
}

export interface ChordEvent {
  time_sec: number;
  bar: number;
  chord: string;
}

export interface LyricLine {
  start_sec: number;
  end_sec: number;
  text: string;
  section_id?: string | null;
}

export interface MusicalAnalysis {
  bpm_mean: number;
  bpm_min: number;
  bpm_max: number;
  has_tempo_variation: boolean;
  time_signature: "4/4" | "3/4" | "6/8";
  beats: number[];
  downbeats: number[];
  tempo_points: TempoPoint[];
  duration_sec: number;
  count_in_sec: number;
  grid_mode: GridMode;
  musical_key: string;
  analysis_engine: string;
  semitone_shift?: number;
  bpm_scale?: number;
}

export interface SongSection {
  id: string;
  name: string;
  type: SectionType;
  start_sec: number;
  end_sec: number;
  start_bar: number;
  end_bar: number;
  color_hex: string;
  cue_text: string;
  loop_cue_text: string;
  custom_cue_wav?: string | null;
  cue_file?: string | null;
  loop_cue_file?: string | null;
}

export interface ChannelMixerState {
  id: string;
  name: string;
  category: "voz" | "banda" | "click" | "guia";
  color_hex: string;
  volume: number;
  pan: number;
  mute: boolean;
  solo: boolean;
  route_target: RouteTarget;
  asio_channels: number[];
  file_path?: string | null;
}

export interface ClickConfig {
  enabled: boolean;
  subdivision: 1 | 2 | 3 | 4;
  timbre:
    | "classic"
    | "gentle"
    | "woodblock"
    | "cowbell"
    | "digital"
    | "blip"
    | "percussive"
    | "saw"
    | "ableton";
  accent_gain: number;
  beat_gain: number;
  sub_gain: number;
  count_in_bars: number;
  accent_first_beat?: boolean;
}

export interface GuideVoiceConfig {
  enabled: boolean;
  voice_id: "multitracks_ptbr" | "piper_faber" | "pf_dora" | "pm_alex" | "pm_santa" | "custom";
  speed: number;
  lead_in_beats: number;
  announce_count_in: boolean;
}

export interface MasterEqConfig {
  low_db: number;
  mid_db: number;
  high_db: number;
  limiter_enabled: boolean;
}

export interface VSProject {
  id: string;
  name: string;
  source_filename: string;
  created_at: string;
  status:
    | "criado"
    | "na_fila"
    | "analisando"
    | "alinhando"
    | "separando"
    | "gerando_cues"
    | "pronto"
    | "erro"
    | "cancelado";
  progress_pct: number;
  current_stage: string;
  error_message?: string | null;
  analysis: MusicalAnalysis;
  sections: SongSection[];
  channels: ChannelMixerState[];
  click_config: ClickConfig;
  guide_config: GuideVoiceConfig;
  master_eq?: MasterEqConfig;
  auto_normalize?: boolean;
  routing_mode: RoutingMode;
  processing_profile: ProcessingProfile;
  lyrics_lines: LyricLine[];
  lyrics_text: string;
  chords?: ChordEvent[];
  band_notes: string;
  waveform_peaks: number[];
  reaper_project_path?: string | null;
}

export interface LivePlaybackState {
  is_playing: boolean;
  position_sec: number;
  current_bar: number;
  current_beat: number;
  current_section_id?: string | null;
  loop_section_id?: string | null;
  loop_enabled: boolean;
  queued_section_id?: string | null;
  loop_count: number;
  audio_device?: string | null;
  spontaneous_state: "off" | "counting_in" | "active" | "exiting";
  pad_enabled: boolean;
  pad_model: string;
  pad_key: string;
  pad_volume: number;
  auto_pad_on_end?: boolean;
  fade_out_active?: boolean;
}

export interface PadModelInfo {
  id: string;
  name: string;
  description: string;
}

export interface PadCatalog {
  models: PadModelInfo[];
  keys: string[];
}

export type MidiActionId =
  | "play_pause"
  | "stop"
  | "spontaneous"
  | "exit_loop"
  | "pad_toggle"
  | "next_song"
  | "section_1"
  | "section_2"
  | "section_3"
  | "section_4"
  | "section_5"
  | "section_6"
  | "cc_click_vol"
  | "cc_guide_vol"
  | "cc_pad_vol";

export interface MidiBinding {
  action: MidiActionId;
  type: "note" | "cc";
  channel: number;
  number: number;
}

export interface SetlistItem {
  project_id: string;
  name: string;
  musical_key: string;
  bpm: number;
  keep_pad_transition: boolean;
  pad_model: string;
}

export interface WorshipSetlist {
  id: string;
  name: string;
  items: SetlistItem[];
}

export interface MidiOutTrigger {
  type: "note" | "pc";
  number: number;
}

export interface MidiOutConfig {
  enabled: boolean;
  port_name?: string | null;
  channel: number;
  triggers: Record<string, MidiOutTrigger>;
}

export interface RemoteInfo {
  lan_ip: string;
  url: string;
  qr_svg: string;
}

export interface AudioDevice {
  id: number;
  name: string;
  channels: number;
  is_asio: boolean;
  default_sr: number;
}

export interface HealthStatus {
  status: string;
  ram_total_gb: number;
  ram_available_gb: number;
  ffmpeg_ok: boolean;
  reaper_found: boolean;
  reaper_path?: string | null;
  kokoro_ready: boolean;
  separator_models_count: number;
  player_only?: boolean;
}
