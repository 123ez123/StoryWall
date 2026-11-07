export type Card = {
  id: string;
  version_id: string;
  scene_key: string;
  index: number | null;
  script_no: string;
  title: string;
  logline: string;
  logline_source: "auto" | "manual" | string;
  emotion_key: string;
  emotion_name: string;
  emotion_color_light: string;
  emotion_color_dark: string;
  emotion_source: string;
  emotion_locked: boolean;
  emotion_ambiguous: boolean;
  emotion_candidates: { key: string; name: string; count: number }[];
  dramatic_function: string;
  importance: number;
  status: string;
  hidden: boolean;
  deleted_at: string | null;
  revision: number;
  characters: string[];
  layout: { x: number; y: number; w: number; h: number; group_id: string | null };
  transcripts: { id: string; text: string; manually_edited: boolean; historical: boolean; stitch_warning: boolean; clip_id: string | null; created_at: string }[];
  notes: { id: string; text: string; source: string; created_at: string }[];
  clips: { id: string; mode: string; state: string; job_status: string | null; duration_sec: number | null; created_at: string }[];
  resolve: Record<string, string | Record<string, unknown>>;
};

export type Version = {
  id: string;
  name: string;
  description: string;
  locked: boolean;
  order_revision: number;
  layout_revision: number;
};

export type Bundle = {
  project: { id: string; name: string; description: string; revision: number; updated_at: string };
  versions: Version[];
  characters: { id: string; name: string }[];
  groups: { id: string; version_id: string; name: string; x: number; y: number; w: number; h: number; revision: number }[];
  cards: Card[];
  jobs: { id: string; card_id: string; version_id: string; status: string; error_code: string; error_message: string; result_text: string | null; mode: string; clip_id: string }[];
  lexicon: {
    version: number;
    negations: string[];
    emotions: { key: string; name: string; priority: number; color_light: string; color_dark: string; keywords: string[] }[];
  };
  disk: { free_bytes: number; warn: boolean; block: boolean };
  model: { ready: boolean; reason: string; engine: string; attribution: string; commercial_use: string };
  labels: { functions: Record<string, string>; statuses: Record<string, string> };
};

export class ApiError extends Error {
  status: number;
  code: string;
  current?: Card;
  constructor(status: number, code: string, message: string, current?: Card) {
    super(message);
    this.status = status;
    this.code = code;
    this.current = current;
  }
}
