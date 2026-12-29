// Compare versions (card editor, C): two versions of one card side by side or as a swipe, with a list
// of what's different between them, and "Use version N" to put one back on the card.
import { useEffect, useRef, useState } from "react";
import { api, ApiError, cardImage, flagText, type CardDetail } from "../api";
import { asking, Button, cx } from "../ui";
import { formatDateTime } from "../time";
import { textPx, type CardDoc, type ImageLayer, type ScrimLayer, type TextLayer } from "./doc";
import { ZONE_NAMES } from "./edit";

type Summary = CardDetail["versions"][number];
type Full = NonNullable<CardDetail["version"]> & { still: { source: string; width: number | null } | null };

const SOURCE: Record<string, string> = { rules: "Built-in rules", user: "Edited", vision_model: "AI placement" };
const STILL: Record<string, string> = { tmdb: "TMDB still", plex: "Plex picture", frame: "Video frame", upload: "Your picture" };
const SHADING: Record<string, string> = { soft: "Soft side", gradient: "Gradient", vignette: "Vignette", band: "Band", none: "None" };

const text = (doc: CardDoc, id: string) => doc.layers.find((l): l is TextLayer => l.type === "text" && l.id === id);
const scrim = (doc: CardDoc) => doc.layers.find((l): l is ScrimLayer => l.type === "scrim");
const stillId = (doc: CardDoc) => doc.layers.find((l): l is ImageLayer => l.type === "image")?.still_id ?? null;

type Row = { what: string; a: string; b: string; tone?: "warn" };

/** What's different between two versions (a: left, b: right), and the names of what's the same. */
export function differences(a: Full, b: Full): { rows: Row[]; same: string[] } {
  const rows: Row[] = [];
  const same: string[] = [];
  const add = (what: string, x: string, y: string, tone?: "warn") => (x === y ? same.push(what) : rows.push({ what, a: x, b: y, tone }));

  // Still: a different picture from the same place still counts as a change.
  const sa = stillId(a.layers) ?? a.still_id;
  const sb = stillId(b.layers) ?? b.still_id;
  const name = (f: Full) => (f.still ? STILL[f.still.source] ?? f.still.source : "A still since removed");
  if (sa === sb) same.push("Still");
  else {
    const [na, nb] = [name(a), name(b)];
    rows.push({ what: "Still", a: na, b: na === nb ? `Another ${nb.charAt(0).toLowerCase()}${nb.slice(1)}` : nb });
  }

  const ta = text(a.layers, "title");
  const tb = text(b.layers, "title");
  const za = ZONE_NAMES[a.layers.zone ?? ""] ?? "Placed by hand";
  const zb = ZONE_NAMES[b.layers.zone ?? ""] ?? "Placed by hand";
  const moved = !!ta && !!tb && (Math.abs(ta.x - tb.x) > 0.004 || Math.abs(ta.y - tb.y) > 0.004);
  if (za !== zb) rows.push({ what: "Spot", a: za, b: zb });
  else if (moved) rows.push({ what: "Spot", a: za, b: `${zb}, moved` });
  else same.push("Spot");

  if (ta && tb) {
    const pa = textPx(ta.size, 1080);
    const pb = textPx(tb.size, 1080);
    const pct = Math.round(((pb - pa) / pa) * 100);
    if (Math.abs(pct) < 2) same.push("Title size");
    else rows.push({ what: "Title size", a: `${pa}px`, b: `${pb}px · ${Math.abs(pct)}% ${pct > 0 ? "larger" : "smaller"}` });
    add("Colour", (ta.color ?? "#FFFFFF").toUpperCase(), (tb.color ?? "#FFFFFF").toUpperCase());
    add("Font", `${ta.font ?? "Default"}${ta.weight ? ` ${ta.weight}` : ""}`, `${tb.font ?? "Default"}${tb.weight ? ` ${tb.weight}` : ""}`);
    add("Letter shadow", ta.shadow ? "On" : "Off", tb.shadow ? "On" : "Off");
  }
  const la = text(a.layers, "label");
  const lb = text(b.layers, "label");
  add("Wording", `${ta?.text ?? ""} · ${la?.text ?? ""}`, `${tb?.text ?? ""} · ${lb?.text ?? ""}`);

  const shade = (s: ScrimLayer | undefined) =>
    !s || s.hidden || s.style === "none" ? "None" : `${SHADING[s.style ?? "soft"] ?? s.style}${s.opacity != null ? ` · ${Math.round(s.opacity * 100)}%` : ""}`;
  add("Shading", shade(scrim(a.layers)), shade(scrim(b.layers)));

  const fa = a.flags.map(flagText).join(", ") || "Nothing";
  const fb = b.flags.map(flagText).join(", ") || "Nothing";
  if (fa !== fb) rows.push({ what: "To check", a: fa, b: fb, tone: "warn" });
  return { rows, same };
}

function listOf(names: string[]): string {
  const low = names.map((n, i) => (i === 0 ? n : n.toLowerCase()));
  return low.length <= 1 ? low.join("") : `${low.slice(0, -1).join(", ")} and ${low[low.length - 1]}`;
}

export function CompareVersions({
  cardId,
  versions,
  currentId,
  appliedId,
  startId,
  subtitle,
  busy,
  onUse,
  onClose,
}: {
  cardId: number;
  versions: Summary[];
  currentId: number | null;
  appliedId: number | null;
  /** The version to put on the left (the right starts as the one in use). */
  startId?: number;
  subtitle: string;
  busy: boolean;
  onUse: (versionId: number) => void;
  onClose: () => void;
}) {
  const inUse = currentId ?? versions[0]?.id;
  const fallbackLeft = versions.find((v) => v.id !== inUse)?.id ?? inUse;
  const [left, setLeft] = useState<number>(startId && startId !== inUse ? startId : fallbackLeft);
  const [right, setRight] = useState<number>(inUse);
  const [mode, setMode] = useState<"side" | "swipe">("side");
  const [split, setSplit] = useState(50);
  const [full, setFull] = useState<Record<number, Full>>({});
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    for (const id of [left, right]) {
      if (full[id]) continue;
      api
        .get<Full>(`/api/cards/${cardId}/versions/${id}`)
        .then((v) => setFull((f) => ({ ...f, [id]: v })))
        .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load that version."));
    }
  }, [cardId, left, right, full]);

  const byId = (id: number) => versions.find((v) => v.id === id);
  // [ and ]: the left version, one older or newer, skipping the one on the right.
  const stepLeft = (by: number) => {
    const others = versions.filter((v) => v.id !== right);
    const i = others.findIndex((v) => v.id === left);
    const next = others[i - by]; // the list is newest first
    if (next) setLeft(next.id);
  };

  const keys = useRef<(e: KeyboardEvent) => void>(() => undefined);
  keys.current = (e: KeyboardEvent) => {
    if (e.metaKey || e.ctrlKey || e.altKey || asking()) return;
    if ((e.target as HTMLElement | null)?.tagName === "SELECT") {
      if (e.key !== "Escape") return;
    }
    if (e.key === "Escape") onClose();
    else if (e.key === "[") stepLeft(-1);
    else if (e.key === "]") stepLeft(1);
    else if (e.key === "ArrowLeft" && mode === "swipe") setSplit((s) => Math.max(0, s - 5));
    else if (e.key === "ArrowRight" && mode === "swipe") setSplit((s) => Math.min(100, s + 5));
    else if (e.key.toLowerCase() === "w") setMode((m) => (m === "side" ? "swipe" : "side"));
    else if (e.key === "Tab" || e.key === "Enter" || e.key === " ") return;
    else {
      e.stopImmediatePropagation(); // the editor's keys wait until this closes
      return;
    }
    e.preventDefault();
    e.stopImmediatePropagation();
  };
  useEffect(() => {
    const h = (e: KeyboardEvent) => keys.current(e);
    window.addEventListener("keydown", h, true);
    return () => window.removeEventListener("keydown", h, true);
  }, []);

  const box = useRef<HTMLDivElement>(null);
  const drag = (clientX: number) => {
    const r = box.current?.getBoundingClientRect();
    if (r) setSplit(Math.min(100, Math.max(0, ((clientX - r.left) / r.width) * 100)));
  };

  const a = full[left];
  const b = full[right];
  const diff = a && b && left !== right ? differences(a, b) : null;
  const leftNo = byId(left)?.version_no;

  const picker = (value: number, onChange: (id: number) => void, other: number, label: string) => (
    <select
      value={value}
      onChange={(e) => onChange(Number(e.target.value))}
      aria-label={label}
      className="min-w-0 cursor-pointer truncate rounded-lg border border-line bg-surface px-2.5 py-1.5 text-[13px] font-semibold text-text outline-none focus:ring-1 focus:ring-text"
    >
      {versions.map((v) => (
        <option key={v.id} value={v.id} disabled={v.id === other}>
          Version {v.version_no} · {SOURCE[v.layout_source] ?? v.layout_source}
        </option>
      ))}
    </select>
  );
  const badges = (id: number) => (
    <span className="flex shrink-0 gap-1.5">
      {id === appliedId && <span className="rounded-full bg-approved/15 px-2.5 py-0.5 text-xs font-bold text-approved">Sent to Plex</span>}
      {id === inUse && <span className="rounded-full bg-text/10 px-2.5 py-0.5 text-xs font-bold text-text">In use</span>}
    </span>
  );
  const when = (id: number) => <span className="text-xs text-subtle">{byId(id) ? formatDateTime(byId(id)!.created_at) : ""}</span>;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-3 md:p-8" onClick={onClose}>
      <div
        role="dialog"
        aria-modal
        aria-label="Compare versions"
        className="flex max-h-full w-[1240px] max-w-full flex-col gap-5 overflow-auto rounded-2xl border border-line bg-ground p-4 md:p-7"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-col gap-0.5">
            <h2 className="font-display text-[22px] leading-7 font-extrabold tracking-[-0.02em]">Compare versions</h2>
            <p className="text-[13px] text-muted">{subtitle}</p>
          </div>
          <div className="flex items-center gap-2.5">
            <div className="flex gap-1 rounded-full bg-surface p-1" role="radiogroup" aria-label="How to compare">
              {(["side", "swipe"] as const).map((m) => (
                <button
                  key={m}
                  role="radio"
                  aria-checked={mode === m}
                  onClick={() => setMode(m)}
                  className={cx("rounded-full px-3.5 py-1.5 text-[13px] font-semibold", mode === m ? "bg-raised text-text ring-1 ring-text" : "text-muted hover:text-text")}
                >
                  {m === "side" ? "Side by side" : "Swipe"}
                </button>
              ))}
            </div>
            <button onClick={onClose} className="flex items-center gap-2 rounded-lg border border-line px-3.5 py-1.5 text-[13px] text-soft hover:text-text">
              Close <kbd className="font-mono text-[11px] text-subtle">Esc</kbd>
            </button>
          </div>
        </div>

        {error && <p className="text-sm text-failed">{error}</p>}

        {mode === "side" ? (
          <div className="flex flex-col gap-5 md:flex-row">
            {[
              { id: left, set: setLeft, other: right, label: "Left version" },
              { id: right, set: setRight, other: left, label: "Right version" },
            ].map((side) => (
              <div key={side.label} className="flex min-w-0 flex-1 flex-col gap-2.5">
                <div className="flex items-center justify-between gap-2">
                  {picker(side.id, side.set, side.other, side.label)}
                  {badges(side.id)}
                </div>
                <img src={cardImage(cardId, side.id, 620)} alt={`Version ${byId(side.id)?.version_no}`} className="aspect-video w-full rounded-[10px] bg-raised object-cover" />
                {when(side.id)}
              </div>
            ))}
          </div>
        ) : (
          <div className="flex flex-col gap-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="flex items-center gap-2">{picker(left, setLeft, right, "Left version")}{badges(left)}</span>
              <span className="flex items-center gap-2">{badges(right)}{picker(right, setRight, left, "Right version")}</span>
            </div>
            <div
              ref={box}
              className="relative mx-auto aspect-video w-full max-w-[calc(58vh/var(--view-zoom)*16/9)] cursor-ew-resize touch-none overflow-hidden rounded-[10px] bg-raised select-none"
              onPointerDown={(e) => {
                e.currentTarget.setPointerCapture(e.pointerId);
                drag(e.clientX);
              }}
              onPointerMove={(e) => e.buttons && drag(e.clientX)}
            >
              <img src={cardImage(cardId, right, 1240)} alt="" draggable={false} className="absolute inset-0 h-full w-full object-cover" />
              <img
                src={cardImage(cardId, left, 1240)}
                alt=""
                draggable={false}
                className="absolute inset-0 h-full w-full object-cover"
                style={{ clipPath: `inset(0 ${100 - split}% 0 0)` }}
              />
              <div
                role="slider"
                tabIndex={0}
                aria-label="Swipe between the two versions"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={Math.round(split)}
                className="absolute inset-y-0 w-[3px] -translate-x-1/2 bg-white shadow-[0_0_0_1px_rgba(0,0,0,0.6)]"
                style={{ left: `${split}%` }}
              >
                <span className="absolute top-1/2 left-1/2 flex h-8 w-8 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full bg-white text-sm font-bold text-ground shadow">
                  ⇔
                </span>
              </div>
            </div>
            <span className="text-xs text-subtle">Drag the line, or ← → to move it. Left of the line is version {leftNo}.</span>
          </div>
        )}

        <div className="flex flex-col gap-5 md:flex-row md:items-start">
          <div className="flex min-w-0 flex-1 flex-col gap-2.5 rounded-xl bg-surface px-4 py-4 md:px-5">
            <span className="label-caps">What changed</span>
            {!diff ? (
              <span className="text-[13px] text-muted">{left === right ? "Pick two different versions." : "Loading…"}</span>
            ) : diff.rows.length === 0 ? (
              <span className="text-[13px] text-soft">Nothing: these two look the same.</span>
            ) : (
              <div className="grid grid-cols-[minmax(84px,120px)_1fr_1fr] gap-x-4 gap-y-2 text-[13px] leading-[18px]">
                {diff.rows.map((r) => (
                  <div key={r.what} className="contents">
                    <span className="text-muted">{r.what}</span>
                    <span className={cx("break-words", r.tone === "warn" && r.a !== "Nothing" ? "text-stale" : "text-soft")}>{r.a}</span>
                    <span className={cx("break-words font-semibold", r.tone === "warn" && r.b !== "Nothing" ? "text-stale" : "text-text")}>{r.b}</span>
                  </div>
                ))}
              </div>
            )}
            {diff && diff.rows.length > 0 && diff.same.length > 0 && (
              <span className="text-xs text-subtle">{listOf(diff.same)} {diff.same.length === 1 ? "is" : "are"} the same.</span>
            )}
          </div>
          <div className="flex flex-col gap-2 md:w-[260px]">
            {left === inUse ? (
              <span className="text-[13px] text-soft">Version {leftNo} is the one in use.</span>
            ) : (
              <>
                <Button variant="primary" onClick={() => onUse(left)} busy={busy} disabled={busy} className="justify-center">
                  Use version {leftNo}
                </Button>
                <span className="text-xs leading-[17px] text-subtle">
                  Puts version {leftNo} back on the card for review. Version {byId(inUse)?.version_no} stays in the list.
                </span>
              </>
            )}
            <span className="mt-1.5 hidden text-xs text-subtle md:block">
              <kbd className="font-mono text-soft">[</kbd> <kbd className="font-mono text-soft">]</kbd> change the left version ·{" "}
              <kbd className="font-mono text-soft">W</kbd> swipe
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
