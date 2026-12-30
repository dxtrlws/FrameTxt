// Typed wrapper around the FrameTxt API (/api/*).

import type { Display } from "./time";
import type { CardDoc } from "./card/doc";

export class ApiError extends Error {
  status: number;
  kind?: string;
  /** Set on a 409 from saving a server's libraries: how many cards there it replaces, to agree to. */
  replaces?: number;
  /** Set on a 409 from making a server the main one: what would happen now, to agree to again. */
  plan?: MainPlan;
  constructor(status: number, message: string, kind?: string) {
    super(message);
    this.status = status;
    this.kind = kind;
  }
}

/** What making another server the main one would do with FrameTxt's cards: how many are kept (`there`: on it already and
 * stay sent) and deleted. `missing`: shows it doesn't have. `fewer`: shows it has fewer copies of than there are cards for.
 * `left`: cards in its libraries that are off, which FrameTxt forgets. */
export type MainPlan = {
  kept: number;
  there: number;
  to_send: number;
  deleted: number;
  left: number;
  missing: string[];
  fewer: string[];
  /** Which cards the numbers are about. */
  digest: string;
  /** Which server it's about: an id can be another one's once it's removed. */
  added_at: string;
};

/** Every request carries this header; FrameTxt refuses changes without it (another site can't add it). */
export const FRAMETXT_HEADER = { "X-FrameTxt": "1" };

/** Fired when the server says this browser isn't signed in (any request, any page). */
export const SIGNED_OUT_EVENT = "frametxt:signed-out";

function checkSignedIn(resp: Response, data: { kind?: string }) {
  if (resp.status === 401 && data.kind === "auth") window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
}

async function send(method: string, url: string, body?: unknown): Promise<{ resp: Response; text: string }> {
  let resp: Response;
  try {
    resp = await fetch(url, {
      method,
      headers: body === undefined ? FRAMETXT_HEADER : { ...FRAMETXT_HEADER, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Can't reach FrameTxt. Is the container running?", "offline");
  }
  const text = await resp.text();
  if (!resp.ok) {
    const data = text ? JSON.parse(text) : {};
    checkSignedIn(resp, data);
    const d = data.detail;
    const detail = typeof d === "string" ? d : typeof d?.message === "string" ? d.message : `Request failed (${resp.status})`;
    const error = new ApiError(resp.status, detail, data.kind);
    if (typeof d?.replaces === "number") error.replaces = d.replaces;
    if (d?.plan) error.plan = d.plan as MainPlan;
    throw error;
  }
  return { resp, text };
}

async function request<T>(method: string, url: string, body?: unknown): Promise<T> {
  const { text } = await send(method, url, body);
  return (text ? JSON.parse(text) : {}) as T;
}

/** A POST that answers with a file to save, under the name the server gave it. */
async function postForFile(url: string, body: unknown): Promise<File> {
  const { resp, text } = await send("POST", url, body);
  const name = /filename="([^"]+)"/.exec(resp.headers.get("Content-Disposition") ?? "")?.[1];
  return new File([text], name ?? "frametxt", { type: resp.headers.get("Content-Type") ?? "" });
}

/** Send a file as the request body (no form encoding). */
async function upload<T>(url: string, file: File): Promise<T> {
  let resp: Response;
  try {
    resp = await fetch(url, { method: "POST", headers: { ...FRAMETXT_HEADER, "Content-Type": file.type || "application/octet-stream" }, body: file });
  } catch {
    throw new ApiError(0, "Can't reach FrameTxt. Is the container running?", "offline");
  }
  const text = await resp.text();
  const data = text ? JSON.parse(text) : {};
  checkSignedIn(resp, data);
  if (!resp.ok) throw new ApiError(resp.status, typeof data.detail === "string" ? data.detail : `Upload failed (${resp.status})`, data.kind);
  return data as T;
}

export const api = {
  upload,
  postForFile,
  get: <T>(url: string) => request<T>("GET", url),
  post: <T>(url: string, body?: unknown) => request<T>("POST", url, body ?? {}),
  put: <T>(url: string, body: unknown) => request<T>("PUT", url, body),
  del: <T>(url: string) => request<T>("DELETE", url),
};

// -- shapes returned by the backend ---------------------------------------------

export type AuthStatus = {
  setup_needed: boolean;
  signed_in: boolean;
  username: string | null;
  at_home: boolean;
  /** The sign-in provider, once the owner's account there is linked, and FrameTxt's address it works at. */
  provider: { name: string; address: string } | null;
};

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

export type Capabilities = {
  tmdb: boolean;
  ai_model: string | null;
  ai_model_problem: string | null;
  face_detection: boolean;
  media_folder: boolean;
  media_prefix: string | null;
  ffmpeg: boolean;
  fonts: number;
  placement: PlacementMode; // the default for every show
};

export type QueueSummary = { running: number; queued: number; failed: number; paused: boolean };

export type Status = {
  version: string;
  server: { kind: string; label: string; can_lock: boolean; name: string; base_url: string; version: string | null; last_sync_at: string | null } | null;
  /** The other servers that get every card too. */
  /** Something is left to do after another server was made the main one. */
  finish_switching: boolean;
  /** `held`: nothing is sent there until its library mapping is checked. */
  extras: { id: number; kind: string; label: string; name: string; held: boolean }[];
  libraries_total: number;
  libraries_enabled: number;
  setup_complete: boolean;
  sync: Job | null;
  queue: QueueSummary;
  review_count: number;
  /** Episodes of laid-out shows with no card yet (a sync didn't lay them out), and new shows never laid out. */
  new_episodes: { episodes: number; shows: number; new_shows: number };
  /** The newest Settings → Health and logs check (the dot in the sidebar); null until the first one. */
  health: { state: "ok" | "warning" | "problem"; issues: number; checked_at: string } | null;
  /** Artists' cards from AURA: null while Settings → AURA is off. */
  aura: { checked_at: string | null; ok: boolean; checking: boolean; progress: string | null } | null; // progress: a long look at the other servers' pictures
  /** Browsers that signed in from outside the home network, waiting for "Yes, it was me". */
  new_browsers: number;
  /** Approved cards not sent to Plex yet. */
  ready_to_send: number;
  capabilities: Capabilities;
  display: Display;
};

export type LibraryInfo = {
  id: number;
  title: string;
  enabled: boolean;
  auto_apply: boolean;
  spoiler_safe: boolean;
  show_count: number;
};

/** A library in a server's list. How many shows another server's has is known after its first sync. */
export type ServerLibrary = {
  id: number;
  title: string;
  enabled: boolean;
  show_count: number | null;
  /** Another server's: the main server's library it gets cards from (null: any of them). */
  source_id?: number | null;
  /** The library it got cards from is gone: it gets nothing until another is chosen. */
  source_lost?: boolean;
  /** The main library that clearly goes with it, by the shows they share. */
  suggested_id?: number | null;
  /** How many of its shows each main library has too, by that library's id. */
  matches?: Record<string, number>;
};

/** A server that was signed in to and isn't added yet. */
export type AddingServer = {
  adding: string;
  server: { kind: string; label: string; name: string; base_url: string; version: string | null };
  libraries: ServerLibrary[];
};

export type PlexServerResource = {
  name: string;
  machine_id: string;
  owned: boolean;
  version: string | null;
  connections: { uri: string; local: boolean; relay: boolean }[];
};

/** POST /api/servers/jellyfin/check: who answers at an address (no sign-in needed). */
export type JellyfinCheck = {
  base_url: string;
  name: string;
  version: string | null;
  quick_connect: boolean;
};

/** What a connect route gives back. */
/** state: "" (not sent) / sent / stale (replaced there) / taken_over (replaced again) / kept (their picture
 *  stays: "Keep theirs") / failed. */
export type CardOnServer = {
  server_id: number;
  name: string;
  kind: string;
  found: boolean;
  copies: number; // items there with this episode (a show in two libraries has two)
  covered_by: string | null; // not found itself, but another copy's card goes there (that library's)
  /** A card stayed there, but its library there doesn't get this one's cards any more. */
  off: boolean;
  /** Nothing is sent there until its library mapping is checked. */
  held: boolean;
  state: "" | "sent" | "stale" | "taken_over" | "kept" | "artist" | "failed"; // artist: the artist's card shows there
  artist_there: boolean | null; // whether it shows the artist's card (null: not looked at yet, or it couldn't be told)
  artist_copies: number; // how many of `copies` show the artist's card
  sent_version_id: number | null;
  sent_at: string | null;
  error: string | null;
};

export type MediaServerRow = {
  id: number;
  role: "main" | "extra";
  kind: string;
  label: string;
  name: string;
  /** What the server calls itself; `name` can be the owner's. */
  own_name: string;
  base_url: string;
  version: string | null;
  can_lock: boolean;
  last_sync_at: string | null;
  libraries: ServerLibrary[];
  /** The main server's: where it has the folder that's mounted at /media here. */
  media_path?: string | null;
  /** Another server's: nothing is sent there until its library mapping is checked. */
  held?: boolean;
  counts?: { episodes: number; sent: number; stale: number; taken_over: number; kept: number; artist: number; failed: number; failed_why: string | null; to_send: number };
  sync?: { at?: string; linked?: number; shows?: number; of_shows?: number; missing?: number; covered?: number; late?: number; error?: string };
};

/** What's left to do after another server was made the main one. `old`: the main server before. */
export type FinishSwitching = {
  old: string;
  items: { id: "media" | "webhook" | "mappings"; done: boolean }[];
  media_path: string | null;
  /** Servers whose library mapping has to be checked, of all the others. */
  to_check: string[];
  others: number;
};

/** A show with cards that wasn't found on another server (or only some of its episodes), and why. */
export type MissingShow = {
  show_id: number;
  title: string;
  year: number | null;
  library: string | null;
  reason: "no_match" | "title_shared" | "hand_gone" | "episodes";
  cards: number;
  by_hand: boolean;
  episodes?: string[];
};

export type ShowThere = { id: string; title: string; year: number | null; library: string; tmdb_id: number | null };

export type Connected = { libraries: LibraryInfo[] };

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
  card_id: number | null;
  version_id: number | null;
  layout_source: "vision_model" | "rules" | "user" | null;
  flags?: string[];
  has_original?: boolean;
  /** The artist's card from AURA the server shows; `artist_covers`: FrameTxt leaves the episode alone (false when you
   *  picked or worked on FrameTxt's card). */
  artist?: { creator: string; set_title: string } | null;
  artist_covers?: boolean;
  /** FrameTxt's card is in Review while the server shows the artist's: pick one, also when FrameTxt's was picked before. */
  artist_pick?: boolean;
  /** No card yet, and FrameTxt is giving the artist this many more days. */
  artist_days_left?: number | null;
  /** Only on the show page, and only when cards go to other servers too: */
  applied_version_id?: number | null;
  main?: OnMainServer | null; // what the main server has (null: no card yet, FrameTxt's or an artist's)
  others?: CardOnServer[]; // what each other server has, in `ShowDetailResponse.servers` order
};

/** What the main server has of a card: none (nothing to send yet) / unsent / old (an older version) / sent /
 *  stale / taken_over (something replaced it there) / failed (the last send didn't work) / busy. */
export type OnMainServer = {
  state: "none" | "unsent" | "old" | "sent" | "stale" | "taken_over" | "failed" | "busy" | "artist" | "no_artist" | "unchecked"; // artist: an artist's card is there; the last two: AURA has one, FrameTxt has none, and it isn't there / not known
  error: string | null;
};

/** Another server, on the show page: `show_found` is false when none of the show's episodes was found there. */
export type ShowServer = { server_id: number; name: string; kind: string; held: boolean; show_found: boolean };

/** A show's episodes by whose card they have (only with Settings → AURA on). */
export type Coverage = { artist: number; frametxt: number; missing: number };

/** GET/PUT /api/aura: Settings → AURA. */
export type AuraSettings = {
  on: boolean;
  url: string;
  has_key: boolean;
  mode: "wins" | "ask";
  wait_days: number;
  waits: number[];
  suggest_style: boolean;
  checking: boolean;
  progress: string | null;
  last: { at: string | null; ok_at: string | null; version: string | null; error: string | null; kind: string | null } | null;
  counts: Coverage | null;
};
export type AuraTest = { ok: boolean; error: string | null; kind: string | null; version: string | null };

/** The show page's part from AURA: null when it's off or AURA has nothing for the show. */
export type ShowAura = { off: boolean; creator: string; sets: number; suggest_style: boolean; put_back: number }; // put_back: episodes "Use AURA again" can put the artist's card back for

/** /api/shows/{id}/style/match: the artist's cards, and after asking the AI model (POST) the style that comes closest. */
export type StyleMatch = {
  creator: string;
  cards: { episode_id: number; season: number; number: number | null; title: string; thumb: string }[];
  model: string | null;
  problem: string | null;
  ai_requests: number;
  style?: TitleStyle;
  previews?: StylePreview["previews"];
  notes?: string[];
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
  /** Skipped: left out of layouts (the whole show, or these seasons). */
  skipped: boolean;
  skipped_seasons: number[];
  /** Episodes with no card yet, though the show has cards (Review's New episodes bar). */
  to_lay_out: number;
  /** When its newest episode arrived (the server's added date; null: not known). */
  newest_at: string | null;
  waiting_titles: number;
  kometa_overlays: number;
  status_counts: Record<string, number>;
  coverage: Coverage | null;
  strip_season: number | null;
  strip: EpisodeRow[];
};

export type ShowsResponse = {
  shows: ShowRow[];
  /** Settings → AURA is on. */
  aura: boolean;
  libraries: { id: number; title: string }[];
  totals: { shows: number; episodes: number; waiting_titles: number };
  /** New this week: episodes a sync first found in the last `days` days, newest first (up to 30). */
  new_episodes: { days: number; total: number; shows: number; episodes: NewEpisode[] };
};

/** GET /api/new-episodes: Review's New episodes bar. */
export type NewEpisodesSummary = {
  episodes: number;
  shows: { id: number; title: string; episodes: number }[];
  new_shows: { id: number; title: string; episodes: number }[];
  ai_requests: number;
};

export type NewEpisode = EpisodeRow & { show_id: number; show_title: string; first_seen_at: string };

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
    skipped: boolean;
  };
  seasons: { season: number; episodes: EpisodeRow[]; skipped: boolean }[];
  placement: ShowPlacement;
  fresh_stills: FreshStills | null;
  aura: ShowAura | null;
  restorable: number; // cards Restore originals has something to put back for, on any server
  servers: ShowServer[]; // the other servers that get every card (empty with the main server alone)
};

/** Who picks each card's still and spot ("AI placement"; the built-in rules are the default). */
export type PlacementMode = "rules" | "ai";
export type ShowPlacement = {
  mode: "default" | PlacementMode; // the show's own choice
  default: PlacementMode; // Settings → AI models
  fixed: boolean; // the show names one spot, so the AI isn't asked
  ai: boolean; // laying out this show's cards sends AI requests
  model: string | null;
  usable: boolean;
  why_not: "no_model" | "cannot_read_images" | null;
};
export type PlacementSettings = {
  mode: PlacementMode;
  model: string | null;
  usable: boolean;
  why_not: "no_model" | "cannot_read_images" | null;
  shows: { default: number; rules: number; ai: number };
  shows_using_ai: number;
};
/** by_hand: cards someone changed by hand, which this layout would replace. */
export type LayoutCount = { episodes: number; ai_requests: number; model: string | null; skipped: number; by_hand: number };

/** "2 cards you changed by hand will be replaced.", or null when there are none. */
export function byHandText(n: number): string | null {
  return n > 0 ? `${n.toLocaleString()} ${n === 1 ? "card" : "cards"} you changed by hand will be replaced.` : null;
}

/** Said before sending `n` cards that carry Kometa's label, or null when none do. */
export function kometaText(n: number): string | null {
  if (n <= 0) return null;
  return `${n.toLocaleString()} of them ${n === 1 ? "carries" : "carry"} Kometa's "Overlay" label. Kometa may replace ${n === 1 ? "it" : "them"} on its next run.`;
}

/** The show's last Fresh TMDB stills: how its cards came out. `made`: a first card; `failed`: TMDB didn't answer, say (`why`). */
export type FreshStills = {
  id: number;
  left: number;
  changed: number;
  made: number;
  same: number;
  failed: number;
  cancelled: number;
  skipped: Partial<Record<"by_hand" | "artist" | "artist_time" | "skipped" | "title" | "busy", number>>;
  needs_still: number;
  /** TMDB doesn't have the show, so nothing was looked at. */
  unknown_show: boolean;
  /** What failed can be tried again in Activity. */
  retry: boolean;
  why: string | null;
};

const SKIPPED_WHY: [keyof FreshStills["skipped"], string][] = [
  ["by_hand", "changed by hand"],
  ["artist", "with an artist's card"],
  ["artist_time", "waiting for an artist's card"],
  ["skipped", "in a skipped show or season"],
  ["title", "waiting for a real title"],
  ["busy", "busy with something else"],
];

/** "5 cards changed, 3 stayed the same, 2 skipped (2 changed by hand). 1 needs a still picked." Only "no cards changed" is
 *  said of what didn't happen, and not next to new cards. */
export function freshStillsText(f: FreshStills): string {
  const why = SKIPPED_WHY.filter(([k]) => f.skipped[k]).map(([k, text]) => `${f.skipped[k]} ${text}`);
  const skipped = SKIPPED_WHY.reduce((n, [k]) => n + (f.skipped[k] ?? 0), 0);
  const parts = [
    f.changed || !f.made ? `${f.changed || "No"} ${f.changed === 1 ? "card" : "cards"} changed` : null,
    f.made ? `${f.made} new ${f.made === 1 ? "card" : "cards"}` : null,
    f.same ? `${f.same} stayed the same` : null,
    skipped ? `${skipped} skipped (${why.join(", ")})` : null,
    f.cancelled ? `${f.cancelled} cancelled` : null,
  ].filter(Boolean);
  return [
    `${parts.join(", ")}.`,
    f.unknown_show ? "TMDB doesn't know this show." : null,
    f.needs_still ? `${f.needs_still} ${f.needs_still === 1 ? "needs" : "need"} a still picked.` : null,
    f.failed ? `${f.failed} couldn't be done${f.why ? `: ${f.why.replace(/\.$/, "")}` : ""}. ${f.retry ? "You can try again in Activity." : "Press Fresh TMDB stills to try again."}` : null,
  ].filter(Boolean).join(" ");
}

/** What happens next with the cards it made, or null when it made none. */
export function freshStillsNext(f: FreshStills, server: string): string | null {
  if (f.changed + f.made === 0) return null;
  if (!f.changed) return f.made === 1 ? "The new card waits in Review." : "The new cards wait in Review.";
  if (f.changed + f.made === 1) return `The changed card waits in Review. If the old one is on ${server}, it stays there until you send the new one.`;
  return `${f.made ? "The changed and new cards" : "The changed cards"} wait in Review. Old ones on ${server} stay there until you send the new ones.`;
}

/** Why the AI model can't be used for placement, in plain words. */
export function placementWhyNot(p: { model: string | null; why_not: string | null }): string | null {
  if (p.why_not === "cannot_read_images") return `${p.model ?? "The default AI model"} can't read images. Pick a model that can.`;
  if (p.why_not === "no_model") return "Add an AI model that can read images first.";
  return null;
}

/** The cost line for a button that lays out cards: null when no AI requests are sent. `upTo`: some may not need one. */
export function aiCostText(n: number, model: string | null, upTo = false): string | null {
  if (n <= 0) return null;
  return `With AI placement on, that's ${upTo ? "up to " : ""}${n.toLocaleString()} ${n === 1 ? "request" : "requests"} to your AI model${model ? ` (${model})` : ""}. Each one costs tokens.`;
}

/** What laying out one episode of the show by hand sends to the AI model. Asked again each time: AI placement can be turned on
 * in another tab. And not from a layout count, which leaves out what only a layout by hand does (a skipped show, say). */
export async function oneCardCost(showId: number): Promise<string | null> {
  const { placement } = await api.get<ShowDetailResponse>(`/api/shows/${showId}`);
  return placement.ai ? aiCostText(1, placement.model) : null;
}

export type EventRow = {
  id: number;
  ts: string;
  entity_type: string;
  entity_id: number | null;
  action: string;
  details: Record<string, unknown>;
  show?: { id: number; title: string } | null;
  episode?: { id: number; title: string; season: number; number: number | null } | null;
  card_id?: number | null;
};

export type AIModel = {
  id: number;
  name: string;
  provider: "openai_compatible" | "anthropic" | "google";
  model: string;
  base_url: string | null;
  api_key: string | null;
  supports_vision: boolean;
  is_default: boolean;
  used_for_layout: boolean;
};

export type StillSettings = {
  /** What a layout tries first: TMDB stills, Plex's thumbnails or frames from the video file. */
  prefer: "tmdb" | "plex" | "frame";
  use_plex: boolean;
  tmdb_configured: boolean;
  media_mounted: boolean;
  media_root: string;
};

export type ModelTest = {
  ok: boolean;
  /** The model FrameTxt asked for, and the one the server says answered. */
  asked?: string;
  model?: string | null;
  reads_images: boolean;
  valid_json: boolean;
  seconds: number | null;
  error: string | null;
  kind: string | null;
  reply: string | null;
};

export type MediaSettings = {
  media_root: string;
  mounted: boolean;
  plex_prefix: string | null;
  frames: boolean;
  /** "Video frames" is picked under TMDB and stills → Try first. */
  frames_first: boolean;
  ffmpeg: boolean;
  sample: { plex_path: string | null; container_path: string | null; found: boolean };
  /** Per library: of a few episodes picked at random, how many video files FrameTxt can reach. */
  libraries: { id: number; title: string; checked: number; found: number; missing_example: string | null }[];
};

export type Box = { x: number; y: number; w: number; h: number; score?: number };
export type ZoneScore = { zone: string; eligible: boolean; face_overlap: number; busy: number; salient: number; brightness: number; score: number };

/** What replaced a card on Plex (from the check after each sync). */
export type PlexChange = { source: "another_app" | "kometa" | "media_folder" | "plex_agent" | "unknown"; provider: string; times: number };

export const REPLACED_BY: Record<string, string> = {
  another_app: "another app uploaded its own picture (Kometa, Title Card Maker or similar)",
  kometa: "Kometa put its own picture back (its Overlay label came back)",
  media_folder: "Plex switched to a picture in the media folder",
  plex_agent: "Plex switched to its metadata agent's picture",
  unknown: "something else changed it",
};

export type CardDetail = {
  card: {
    id: number;
    status: string;
    current_version_id: number | null;
    applied_version_id: number | null;
    applied_at: string | null;
    plex_change: PlexChange | null;
    /** The other servers that get every card, and what each has of this one. */
    servers: CardOnServer[];
    /** Restore has something to put back, on any server. */
    restorable: boolean;
  };
  episode: {
    id: number;
    title: string;
    season: number;
    number: number | null;
    thumb: string | null;
    show_id: number;
    show_title: string;
    kometa_overlay: boolean;
    thumb_locked: boolean;
    has_original: boolean;
  };
  version: {
    id: number;
    version_no: number;
    layout_source: "vision_model" | "rules" | "user";
    model_used: string | null;
    reason: string | null;
    flags: string[];
    still_id: number | null;
    layers: CardDoc;
    analysis: {
      zones: Record<string, ZoneScore>;
      faces: Box[];
      text_box: Box | null;
      contrast: number;
      still_source: string;
    };
    created_at: string;
  } | null;
  versions: { id: number; version_no: number; created_at: string; layout_source: string }[];
  stills: { id: number; source: string; width: number; height: number; quality: number; chosen: boolean }[];
  last_error: string | null;
  /** The artist's card from AURA the server shows for this episode, and what happened between the two (newest first). */
  artist: {
    creator: string;
    set_title: string;
    at: string | null;
    covers: boolean;
    /** The card waits for a pick between the two. */
    pick: boolean;
    history: {
      id: number; action: string; ts: string; creator?: string; at?: string | null; since?: string; days?: number; filled_days?: number | null; replaced?: boolean;
    }[];
  } | null;
  /** The show's title style and what this episode changes on top of it. */
  style: CardStyle | null;
};

/** Title style settings one episode can change by hand (keys of the show's title style). */
export type StyleOverrides = Partial<{
  title_font: string;
  title_weight: number;
  title_case: string;
  title_color: string;
  title_tracking: number;
  title_scale: number;
  /** S/E line text size, as a share of the card height. */
  label_scale?: number;
  label_font: string;
  label_weight: number;
  label_case: string;
  label_color: string;
  label_tracking: number;
  label_position: string;
  label_bold: string;
  effect: string;
  effect_color: string;
}>;

export type CardStyle = {
  show: Required<StyleOverrides> & { label_format: string; source: string };
  overrides: StyleOverrides;
  fonts: string[];
};

/** POST /api/cards/{id}/check and the "check" part of a draft. */
export type CardCheck = {
  /** Rules this hand edit doesn't follow. Shown only; a hand edit always saves. */
  warnings: string[];
  contrast: number | null;
  readable: boolean;
  zone: string | null;
  block: Box | null;
  faces: Box[];
  art_missing: boolean;
  covers_face: boolean;
};

export type CardDraft = { doc: CardDoc; still_id: number; flags: string[]; check: CardCheck; style_overrides: StyleOverrides };

export type ReviewItem = {
  card_id: number;
  version_id: number;
  status: string;
  episode: { id: number; title: string; season: number; number: number | null; thumb: string | null };
  show: { id: number; title: string; year?: number | null; poster?: string | null };
  flags: string[];
  layout_source: string | null;
  /** This episode has its own title style changes. */
  custom_style: boolean;
  /** Who made the artist's card that's on the server now. */
  artist: string | null;
  /** Pick between that one and FrameTxt's. */
  artist_pick: boolean;
};

export type QueueJob = {
  id: number;
  type: "layout" | "apply" | "restore";
  status: string;
  message: string | null;
  error: string | null;
  attempts: number;
  started_at: string | null;
  finished_at: string | null;
  card_id: number | null;
  version_id: number | null;
  episode: { id: number; title: string; season: number; number: number | null; thumb: string | null } | null;
  show: { id: number; title: string } | null;
  needs_fix: boolean;
  /** It's part of Fresh TMDB stills: laying the card out again isn't the same. */
  fresh: boolean;
};

export type QueueResponse = { summary: QueueSummary; running: QueueJob[]; failed: QueueJob[]; waiting: QueueJob[] };

// -- helpers -----------------------------------------------------------------------

/** A card's rendered thumbnail (the version id makes the URL change when it's redone). */
export function cardImage(cardId: number, versionId: number | null, w: number): string {
  const dpr = Math.min(2, Math.max(1, Math.round(window.devicePixelRatio || 1)));
  return `/api/cards/${cardId}/render?${new URLSearchParams({ ...(versionId ? { v: String(versionId) } : {}), w: String(Math.min(1920, w * dpr)) })}`;
}

export const FLAG_TEXT: Record<string, string> = {
  no_face_detection: "Face detection is off",
  ai_model_cannot_read_images: "AI model can't read images, used rules",
  faces_everywhere: "Faces in every spot",
  ai_choice_overridden: "AI picked a spot with a face",
  ai_no_model: "No AI model for placement, used rules",
  ai_nothing_to_pick: "No spot passed the rules for the AI, used rules",
  title_shrunk: "Title made smaller to fit",
  title_three_lines: "Title needed three lines",
  title_too_long: "Title too long",
  scrim_strengthened: "Stronger shadow for contrast",
  low_contrast: "Low contrast",
  covers_face: "Text may touch a face",
  // Title art was taken out on Nov 26, 2026; older versions can still carry these.
  title_art_failed: "Title art failed, typed title used",
  title_art_missing: "No title art yet",
  title_art_unchecked: "Title art spelling not checked",
  plex_still_fallback: "Not on TMDB: Plex thumbnail used",
  frame_still_fallback: "Not on TMDB: frame from the video used",
  position_new_still: "New still pulled to fit the text position",
  position_moved: "A face was in the show's text spot, so the text moved",
  position_needs_still: "A face is in that spot: a new still will be pulled",
  position_other_still: "Another still of this episode has room there",
  pick_a_still: "Pick a still",
};

/** Flags worth a look before approving, with what to look at. Every other flag is a note on how the card was
 *  made (e.g. "Face detection is off") and is shown only in the editor's Versions. */
export const CHECK_HINT: Record<string, string> = {
  low_contrast: "The text may be hard to read on this still. Try another still or a stronger shadow.",
  covers_face: "The text may touch a face. Drag it clear, or pick another spot or still.",
  faces_everywhere: "Every spot had a face, so the text is close to one. Another still may work better.",
  position_moved: "A face was in the show's text position on every still, so the text went somewhere else.",
  pick_a_still: "No TMDB still has room for the text where this show puts it, without covering a face. Pick another still, grab a frame from the video, upload your own, or move the text.",
  title_shrunk: "The title is smaller here than on the other episodes, to fit.",
  title_three_lines: "The title needed three lines. Check it still reads well.",
  title_too_long: "The title is very long. Check it all fits.",
  title_art_unchecked: "The title art's spelling wasn't checked. Make sure it's right.",
  frame_still_fallback: "TMDB has no still for this episode, so a frame from the video was used. Check it's a good picture.",
};

export function checkFlags(flags: string[] | null | undefined): string[] {
  return (flags ?? []).filter((f) => f in CHECK_HINT);
}

export type ReadyShow = {
  show: { id: number; title: string; year: number | null; poster: string | null };
  count: number;
  kometa: number;
  seasons: number[];
  cards: { card_id: number; version_id: number; season: number; number: number | null; title: string }[];
};
export type ReadyResponse = { shows: ReadyShow[]; count: number };

export function flagText(flag: string): string {
  if (flag.startsWith("ai_failed")) return "AI model failed, used rules";
  return FLAG_TEXT[flag] ?? flag.replace(/_/g, " ");
}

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

// -- title styles -------------------------------------------------------------------

export type TextPosition = "auto" | "bottom_left" | "bottom_center" | "bottom_right" | "middle_left" | "middle_right";

export type TitleStyle = {
  title_font: string;
  title_weight: number;
  title_case: "upper" | "title" | "as_is";
  title_color: string;
  title_tracking: number;
  title_scale: number;
  /** S/E line text size, as a share of the card height. */
  label_scale?: number;
  label_format: string;
  label_font: string;
  label_weight: number;
  label_case: "upper" | "title" | "as_is";
  label_color: string;
  label_tracking: number;
  label_position: "above" | "below";
  label_bold: "none" | "season" | "episode";
  /** A picture drawn in place of the S/E line's separator (asset id), its width/height, size in capitals, and
   *  whether it takes the line's colour. */
  label_icon?: number | null;
  label_icon_aspect?: number;
  label_icon_size?: number;
  label_icon_tint?: boolean;
  /** The widest a long title may go (share of the card's width) before it gets smaller. */
  max_width?: number;
  /** The shadow behind the text, and its strength (null: just enough to read the text). */
  scrim_style?: "soft" | "vignette" | "gradient" | "auto" | "none";
  scrim_strength?: number | null;
  /** Where the text goes on every episode: "auto" lets the rules pick per episode. */
  text_position?: TextPosition;
  placement?: "default" | PlacementMode; // with Automatic: who picks each card's still and spot
  effect: "auto" | "shadow" | "glow" | "outline" | "none";
  effect_color: string;
  source: "auto" | "ai" | "user";
  reason: string | null;
  /** The AI model that read the poster (when source is "ai"). */
  model?: string | null;
};

export type StylePreview = {
  style: TitleStyle;
  previews: { episode_id: number; season: number; number: number | null; title: string; url: string; flags: string[] }[];
  notes: string[];
};

/** Settings → Title style and fonts: what a show with no title style of its own starts with. */
export type StyleDefaults = {
  text_position: TextPosition;
  title_scale: number;
  max_width: number;
  scrim_style: "soft" | "vignette" | "gradient" | "auto" | "none";
  scrim_strength: number | null;
  label_format: string;
  label_scale: number;
  label_weight: number;
  label_bold: "none" | "season" | "episode";
};

export type StyleDefaultsInfo = {
  defaults: StyleDefaults;
  builtin: StyleDefaults;
  changed: (keyof StyleDefaults)[];
  presets: Record<string, string>;
  /** Stills of your latest cards, for the sample card (newest first). */
  stills: number[];
  sample_title: string;
};

/** What saving the defaults did to the cards that follow them. */
export type StyleDefaultsSaved = StyleDefaultsInfo & { queued: number; send: number };

/** What saving them would lay out again, before it does. */
export type StyleDefaultsCards = { cards: number; waiting: number; send: number; ai_requests: number; model: string | null };

export type StyleDefaultsSample = { doc: CardDoc; flags: string[]; background: string };

// -- Settings → About and What's new -----------------------------------------------

export type UpdateState = {
  current: string;
  on: boolean;
  locked_off: boolean;
  checked_at: string | null;
  next_at: string | null;
  latest: string | null;
  url: string | null;
  published_at: string | null;
  /** The New / Fixed / Changed points of the latest release on GitHub (for a version not installed yet). */
  notes: ChangelogSection[];
  /** Every release on GitHub. */
  releases_url: string;
  error: string | null;
  newer: boolean;
};

export type AboutTask = {
  key: "sync" | "check" | "auto_layout" | "backup" | "webhook" | "updates";
  name: string;
  /** "hours:6", "after_sync" or "webhook" */
  every: string;
  on: boolean;
  last_at: string | null;
  detail: string | null;
  next_at: string | null;
  state: "ok" | "failed" | "running" | "warning" | "listening" | "off";
  note: string | null;
};

export type AboutConfig = {
  database: { path: string; bytes: number; revision: string | null; newest: string | null; up_to_date: boolean };
  log: { path: string; level: string; files: number };
  backups: { path: string; count: number; keep: { update: number; daily: number; manual: number } };
  assets: { path: string; writable: boolean };
  media: { path: string; found: boolean; writable: boolean };
  fonts: { path: string; families: number };
  port: number;
  sign_in: { skip_at_home: boolean };
  workers: number;
  sync_hours: number;
  sync: { mode: "hours" | "daily" | "off"; hours: number; at: string; from_env: boolean };
  timezone: { name: string; offset: string };
  platform: { docker: boolean; system: string; python: string; sqlite: string; user: string | null; arch: string };
  version: string;
};

export type AboutInfo = { version: string; update: UpdateState; config: AboutConfig; tasks: AboutTask[] };

export type ChangelogSection = { title: string; items: string[] };

export type ChangelogEntry = { version: string; date: string | null; sections: ChangelogSection[] };

export type WhatsNew = { version: string; since: string | null; show: boolean; entries: ChangelogEntry[] };

/** Settings → Media servers → Kometa and labels (GET/PUT /api/kometa). */
export type KometaSettings = {
  on: boolean;
  mode: "on_top" | "skip";
  add: string[];
  remove: string[];
  undo_on_restore: boolean;
  /** A Plex server gets cards (the main one or an extra). */
  available: boolean;
  main_is_plex: boolean;
  max_labels: number;
  stats: {
    found_overlay: number;
    sent: number;
    overlays_on_top: number;
    waiting: number;
    labelled: number;
    with_overlay: number;
  };
};

/** Kometa only works with Plex: its settings show when a Plex server gets cards. */
export const hasPlex = (status: Status | null) =>
  !!status && (status.server?.kind === "plex" || status.extras.some((e) => e.kind === "plex"));

export type SignedInWith = "password" | "provider";

/** A browser that's signed in to FrameTxt (`/api/auth/account`). */
export type SignedInBrowser = {
  id: number;
  browser: string;
  device: "phone" | "tablet" | "computer";
  ip: string | null;
  home: boolean;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  persistent: boolean;
  signed_in_with: SignedInWith;
  /** The sign-in provider's name when this browser came in through it. */
  provider: string | null;
  current: boolean;
  /** Signed in from outside the home network and not yet confirmed with "Yes, it was me". */
  new: boolean;
};
