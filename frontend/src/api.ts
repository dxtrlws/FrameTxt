// Typed wrapper around the FrameTxt API (/api/*).

export class ApiError extends Error {
  status: number;
  kind?: string;
  constructor(status: number, message: string, kind?: string) {
    super(message);
    this.status = status;
    this.kind = kind;
  }
}

async function request<T>(method: string, url: string, body?: unknown): Promise<T> {
  let resp: Response;
  try {
    resp = await fetch(url, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Can't reach FrameTxt. Is the container running?", "offline");
  }
  const text = await resp.text();
  const data = text ? JSON.parse(text) : {};
  if (!resp.ok) {
    const detail = typeof data.detail === "string" ? data.detail : `Request failed (${resp.status})`;
    throw new ApiError(resp.status, detail, data.kind);
  }
  return data as T;
}

export const api = {
  get: <T>(url: string) => request<T>("GET", url),
  post: <T>(url: string, body?: unknown) => request<T>("POST", url, body ?? {}),
  put: <T>(url: string, body: unknown) => request<T>("PUT", url, body),
};

// -- shapes returned by the backend ---------------------------------------------

export type Job = {
  id: number;
  status: "queued" | "running" | "succeeded" | "failed";
  progress: number;
  message: string | null;
  error: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
};

export type Status = {
  version: string;
  server: { name: string; base_url: string; version: string | null; last_sync_at: string | null } | null;
  libraries_total: number;
  libraries_enabled: number;
  setup_complete: boolean;
  sync: Job | null;
};

export type LibraryInfo = {
  id: number;
  title: string;
  enabled: boolean;
  auto_apply: boolean;
  spoiler_safe: boolean;
  show_count: number;
};

export type PlexServerResource = {
  name: string;
  machine_id: string;
  owned: boolean;
  version: string | null;
  connections: { uri: string; local: boolean; relay: boolean }[];
};

export type EpisodeRow = {
  id: number;
  season: number;
  number: number | null;
  title: string;
  air_date: string | null;
  thumb: string | null;
  waiting_title: boolean;
  kometa_overlay: boolean;
  status: string;
};

export type ShowRow = {
  id: number;
  title: string;
  year: number | null;
  poster: string | null;
  library_id: number;
  library_title: string | null;
  episode_count: number;
  season_count: number;
  specials: number;
  waiting_titles: number;
  kometa_overlays: number;
  status_counts: Record<string, number>;
  strip_season: number | null;
  strip: EpisodeRow[];
};

export type ShowsResponse = {
  shows: ShowRow[];
  libraries: { id: number; title: string }[];
  totals: { shows: number; episodes: number; waiting_titles: number };
};

export type ShowDetailResponse = {
  show: {
    id: number;
    title: string;
    year: number | null;
    poster: string | null;
    genres: string[];
    tmdb_id: number | null;
    tvdb_id: number | null;
    library_title: string;
  };
  seasons: { season: number; episodes: EpisodeRow[] }[];
};

export type EventRow = {
  id: number;
  ts: string;
  entity_type: string;
  entity_id: number | null;
  action: string;
  details: Record<string, unknown>;
};

// -- helpers -----------------------------------------------------------------------

/** Plex artwork through FrameTxt's proxy (the Plex token never reaches the browser). */
export function plexImage(path: string | null, w: number, h: number): string | undefined {
  if (!path) return undefined;
  const dpr = Math.min(2, Math.max(1, Math.round(window.devicePixelRatio || 1)));
  const q = new URLSearchParams({ path, w: String(w * dpr), h: String(h * dpr) });
  return `/api/plex/image?${q}`;
}

export function epLabel(season: number, number: number | null): string {
  const s = season === 0 ? "SP" : `S${String(season).padStart(2, "0")}`;
  return number == null ? s : `${s} · E${String(number).padStart(2, "0")}`;
}

export function timeAgo(iso: string | null): string {
  if (!iso) return "never";
  const secs = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (secs < 45) return "just now";
  const mins = Math.round(secs / 60);
  if (mins < 60) return `${mins} min ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `${hrs} h ago`;
  const days = Math.round(hrs / 24);
  return days === 1 ? "yesterday" : `${days} days ago`;
}

export const fmt = (n: number) => n.toLocaleString();
