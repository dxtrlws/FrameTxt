// How dates and times are shown (Settings → Appearance → Dates and times). App sets the choices from
// /api/status on every render, before any page renders (like server.ts), so pages format while rendering.
import type { Status } from "./api";

export type DateStyle = "mdy" | "dmy" | "iso";
export type Clock = "12" | "24";
export type Display = { timezone: string; server_timezone: string; date: DateStyle; clock: Clock };

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

let current: Display = { timezone: "", server_timezone: "", date: "mdy", clock: "12" };

export function setDisplay(status: Status | null): void {
  if (status?.display) current = status.display;
}

export function display(): Display {
  return current;
}

/** The zone times are shown in: the one picked, else the server's, else this browser's. */
export function zone(d: Display = current): string | undefined {
  return d.timezone || d.server_timezone || undefined;
}

type Parts = { y: number; m: number; d: number; h: number; min: number; s: number };
const formatters = new Map<string, Intl.DateTimeFormat>();

function parts(date: Date, tz: string | undefined): Parts {
  const key = tz ?? "";
  let f = formatters.get(key);
  if (!f) {
    const opts: Intl.DateTimeFormatOptions = {
      year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric", hourCycle: "h23",
    };
    try {
      f = new Intl.DateTimeFormat("en-US", { ...opts, timeZone: tz });
    } catch {
      f = new Intl.DateTimeFormat("en-US", opts); // a zone this browser doesn't know: its own
    }
    formatters.set(key, f);
  }
  const out: Record<string, number> = {};
  for (const p of f.formatToParts(date)) if (p.type !== "literal") out[p.type] = Number(p.value);
  return { y: out.year, m: out.month, d: out.day, h: out.hour % 24, min: out.minute, s: out.second };
}

const pad = (n: number) => String(n).padStart(2, "0");

function day(p: Parts, style: DateStyle, withYear: boolean): string {
  if (style === "iso") return `${p.y}-${pad(p.m)}-${pad(p.d)}`;
  const year = withYear ? (style === "mdy" ? `, ${p.y}` : ` ${p.y}`) : "";
  return style === "mdy" ? `${MONTHS[p.m - 1]} ${p.d}${year}` : `${p.d} ${MONTHS[p.m - 1]}${year}`;
}

function clock(p: Parts, c: Clock, seconds = false): string {
  const sec = seconds ? `:${pad(p.s)}` : "";
  if (c === "24") return `${pad(p.h)}:${pad(p.min)}${sec}`;
  return `${p.h % 12 || 12}:${pad(p.min)}${sec} ${p.h < 12 ? "AM" : "PM"}`;
}

function toDate(value: string | Date | null | undefined): Date | null {
  if (!value) return null;
  const d = value instanceof Date ? value : new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
}

type Opts = { d?: Display; now?: Date };

/** "Dec 15, 2026" / "15 Dec 2026" / "2026-12-15". `short` drops this year's year (not for ISO). */
export function formatDate(value: string | Date | null | undefined, short = false, { d = current, now = new Date() }: Opts = {}): string {
  const date = toDate(value);
  if (!date) return "";
  const p = parts(date, zone(d));
  return day(p, d.date, !short || p.y !== parts(now, zone(d)).y);
}

/** "4:00 PM" / "16:00". */
export function formatTime(value: string | Date | null | undefined, { d = current, seconds = false }: { d?: Display; seconds?: boolean } = {}): string {
  const date = toDate(value);
  return date ? clock(parts(date, zone(d)), d.clock, seconds) : "";
}

/** "Dec 15, 4:00 PM" (the year only when it isn't this year); `full` always has it, and seconds; `seconds` adds just those. */
export function formatDateTime(
  value: string | Date | null | undefined,
  { d = current, now = new Date(), full = false, seconds = false }: Opts & { full?: boolean; seconds?: boolean } = {},
): string {
  const date = toDate(value);
  if (!date) return "";
  const p = parts(date, zone(d));
  const withYear = full || d.date === "iso" || p.y !== parts(now, zone(d)).y;
  return `${day(p, d.date, withYear)}${d.date === "iso" ? " " : ", "}${clock(p, d.clock, full || seconds)}`;
}

/** "Today", "Yesterday" or "Tomorrow", else null. */
function nearDay(p: Parts, now: Date, tz: string | undefined): string | null {
  const key = (q: Parts) => Date.UTC(q.y, q.m - 1, q.d);
  const diff = Math.round((key(parts(now, tz)) - key(p)) / 86_400_000);
  return diff === 0 ? "Today" : diff === 1 ? "Yesterday" : diff === -1 ? "Tomorrow" : null;
}

/** "Today, 4:00 PM", "Yesterday, 9:14 PM", "Tomorrow, 3:00 AM", else as formatDateTime. */
export function formatWhen(value: string | Date | null | undefined, { d = current, now = new Date() }: Opts = {}): string {
  const date = toDate(value);
  if (!date) return "";
  const p = parts(date, zone(d));
  const near = nearDay(p, now, zone(d));
  return near ? `${near}, ${clock(p, d.clock)}` : formatDateTime(date, { d, now });
}

/** "Today", "Yesterday", else as formatDate without this year's year. */
export function formatDay(value: string | Date | null | undefined, { d = current, now = new Date() }: Opts = {}): string {
  const date = toDate(value);
  if (!date) return "";
  return nearDay(parts(date, zone(d)), now, zone(d)) ?? formatDate(date, true, { d, now });
}

/** A time of day kept as "HH:MM" ("16:00"), shown as "4:00 PM" or "16:00". */
export function formatClock(hhmm: string, { d = current }: { d?: Display } = {}): string {
  const m = /^(\d{2}):(\d{2})$/.exec(hhmm);
  if (!m) return hhmm;
  return clock({ y: 0, m: 1, d: 1, h: Number(m[1]), min: Number(m[2]), s: 0 }, d.clock);
}

/** "UTC−05:00" for a zone right now. */
export function zoneOffset(tz: string | undefined, now = new Date()): string {
  if (!tz) return "";
  try {
    const name = new Intl.DateTimeFormat("en-US", { timeZone: tz, timeZoneName: "longOffset" })
      .formatToParts(now)
      .find((p) => p.type === "timeZoneName")?.value;
    return name === "GMT" ? "UTC+00:00" : (name?.replace("GMT", "UTC") ?? "");
  } catch {
    return "";
  }
}

/** Every zone this browser knows ("America/New_York"…), for the picker. */
export function allZones(): string[] {
  const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
  try {
    return intl.supportedValuesOf?.("timeZone") ?? [];
  } catch {
    return [];
  }
}

/** "America/New_York" → "New York"; "America/Argentina/Buenos_Aires" → "Buenos Aires (Argentina)". */
export function zoneName(tz: string): string {
  const bits = tz.split("/");
  const city = bits[bits.length - 1].replace(/_/g, " ");
  return bits.length > 2 ? `${city} (${bits[1].replace(/_/g, " ")})` : bits.length === 1 ? tz : city;
}
