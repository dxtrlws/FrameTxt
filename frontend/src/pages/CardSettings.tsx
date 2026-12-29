// What the card editor's settings show: the text and its shadow, this episode's own style, versions, export and the
// other servers. CardEditor.tsx puts them in the panel on the right, or in the tabs along the bottom.

import { Check, ChevronLeft, ChevronRight, TriangleAlert } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { ApiError, cardImage, CHECK_HINT, checkFlags, flagText, REPLACED_BY, type CardCheck, type CardDetail, type CardOnServer, type CardStyle, type StyleOverrides } from "../api";
import type { CardDoc } from "../card/doc";
import { scrimOf, textLayer, ZONE_NAMES } from "../card/edit";
import { stillOf } from "../card/sources";
import { Select } from "../components/ui/select";
import { Slider } from "../components/ui/slider";
import { Link } from "../router";
import { server } from "../server";
import { formatDateTime } from "../time";
import { Button, cx, Key, Spinner, Toggle } from "../ui";

export const SCRIMS: { value: string; label: string }[] = [
  { value: "vignette", label: "Soft oval" },
  { value: "gradient", label: "Corner gradient" },
  { value: "soft", label: "Soft side" },
  { value: "none", label: "None" },
];

export function sourceLabel(source: string | undefined | null): string {
  return source === "vision_model" ? "AI" : source === "user" ? "Edited" : "Rules";
}

const field = "h-9 w-full rounded-lg border border-edge bg-transparent px-3 text-sm text-text disabled:opacity-50";

/** A name on the left, its control on the right. */
function Row({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex min-h-5 items-center gap-3">
      <span className="flex-1 text-[13px] leading-[18px] font-medium text-soft">{name}</span>
      {children}
    </div>
  );
}

// -- the text ---------------------------------------------------------------------------------

/** The five spots as little cards in a row. Never the top. */
const SPOTS = ["middle_left", "middle_right", "bottom_left", "bottom_center", "bottom_right"] as const;

function Spots({ zone, disabled, drawing, onZone }: { zone: string | undefined; disabled: boolean; drawing: boolean; onZone: (zone: string) => void }) {
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2 text-[13px] leading-[18px] whitespace-nowrap">
        <span className="flex-1 font-medium text-soft">Where the text goes</span>
        {drawing ? <Spinner className="size-3 text-muted" /> : <span className="font-semibold">{zone && ZONE_NAMES[zone]}</span>}
        <button type="button" onClick={() => onZone("auto")} disabled={disabled} title="Let FrameTxt pick the best spot" className="text-muted underline underline-offset-2 hover:text-text disabled:opacity-50">
          Best spot
        </button>
      </div>
      <div role="group" aria-label="Where the text goes" aria-busy={drawing} className="grid grid-cols-5 gap-2">
        {SPOTS.map((z) => {
          const on = zone === z;
          const side = z.endsWith("left") ? "items-start" : z.endsWith("right") ? "items-end" : "items-center";
          return (
            <button
              key={z}
              type="button"
              onClick={() => onZone(z)}
              disabled={disabled}
              aria-label={ZONE_NAMES[z]}
              aria-pressed={on}
              title={ZONE_NAMES[z]}
              className={cx("flex h-11 flex-col gap-[3px] rounded-md border p-1.5 disabled:opacity-50", side, z.startsWith("middle") ? "justify-center" : "justify-end", on ? "border-text bg-raised" : "border-edge hover:border-edge-strong")}
            >
              <span className="h-[3px] w-3 rounded-full bg-muted" />
              <span className={cx("h-1 w-5 rounded-full", on ? "bg-text" : "bg-muted")} />
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function TextSettings({
  doc,
  check,
  title,
  onTitle,
  disabled,
  drawing,
  onZone,
  onScrim,
  onStrength,
  onLetterShadow,
  faces,
  before,
}: {
  doc: CardDoc;
  check: CardCheck | null;
  title: string;
  onTitle: (text: string, now?: boolean) => void;
  disabled: boolean;
  /** The card is being redrawn. */
  drawing: boolean;
  onZone: (zone: string) => void;
  onScrim: (style: string) => void;
  /** Live while it's dragged, then once more when it's let go. */
  onStrength: (opacity: number, done: boolean) => void;
  onLetterShadow: (on: boolean) => void;
  /** Marking the faces, and the picture to compare with over the corner of the card: not in Real size. */
  faces: { shown: boolean; onShow: (on: boolean) => void } | null;
  before: { name: string; shown: boolean; onShow: (on: boolean) => void } | null;
}) {
  const scrim = scrimOf(doc);
  const oldArt = doc.layers.some((l) => l.type === "art" && !l.hidden);
  const strength = scrim?.opacity ?? 0.6;
  const contrast = check?.contrast;
  return (
    <>
      <label className="flex flex-col gap-2 text-[13px] leading-[18px] font-medium text-soft">
        Title
        <input value={title} disabled={disabled} maxLength={300} onChange={(e) => onTitle(e.target.value)} onKeyDown={(e) => e.key === "Enter" && onTitle(title, true)} className={cx(field, "font-normal")} />
      </label>
      <Spots zone={doc.zone} disabled={disabled} drawing={drawing} onZone={onZone} />
      <div className="flex flex-col gap-3">
        <Row name="Shadow">
          <Select
            label="Shadow"
            value={scrim?.style ?? "vignette"}
            options={scrim?.style && !SCRIMS.some((s) => s.value === scrim.style) ? [...SCRIMS, { value: scrim.style, label: scrim.style }] : SCRIMS}
            onChange={(s) => s !== scrim?.style && onScrim(s)}
            disabled={disabled}
            align="end"
            className="h-8 w-[150px]"
          />
        </Row>
        {scrim && scrim.style !== "none" && (
          <Row name="Strength">
            <Slider label="Shadow strength" min={0.15} max={0.9} step={0.01} value={strength} onChange={(v) => onStrength(v, false)} onDone={(v) => onStrength(v, true)} disabled={disabled} className="w-[110px]" />
            <span className="w-7 text-right font-mono text-xs text-muted">{Math.round(strength * 100)}%</span>
          </Row>
        )}
        {oldArt ? (
          <p className="text-xs leading-5 text-muted">This card has old title art. Moving the text keeps it. Any other change uses the typed title.</p>
        ) : (
          <Row name="Letter shadow">
            <Toggle label="Letter shadow" checked={!!textLayer(doc, "title")?.shadow} onChange={onLetterShadow} disabled={disabled} />
          </Row>
        )}
      </div>
      <div
        title="How well the title stands out from the picture behind it (4.5:1 or more reads well)"
        className={cx("flex items-center gap-2 rounded-lg px-3 py-[9px] text-[13px] leading-[18px] font-semibold", contrast == null ? "bg-raised text-muted" : check?.readable ? "bg-approved/12 text-approved" : "bg-stale/12 text-stale")}
      >
        {contrast != null && (check?.readable ? <Check className="size-[15px]" aria-hidden /> : <TriangleAlert className="size-[15px]" aria-hidden />)}
        <span className="flex-1">{contrast == null ? "Checking…" : check?.readable ? "Easy to read" : "Hard to read"}</span>
        {contrast != null && <span className="font-mono text-xs font-normal">{contrast.toFixed(1)}:1</span>}
      </div>
      <div className="flex flex-col gap-3">
        {faces && (
          <Row name="Show faces">
            <Toggle label="Show faces" checked={faces.shown} onChange={faces.onShow} />
          </Row>
        )}
        {before && (
          <Row name={before.name}>
            <Toggle label={before.name} checked={before.shown} onChange={before.onShow} />
          </Row>
        )}
      </div>
    </>
  );
}

// -- going deeper -----------------------------------------------------------------------------

export function OpenRow({ row, name, value, tone, onOpen }: { row: string; name: string; value?: ReactNode; tone?: string; onOpen: () => void }) {
  return (
    <button type="button" data-row={row} onClick={onOpen} className="flex min-h-11 w-full items-center gap-2 border-t border-line text-left hover:[&_svg]:text-text">
      <span className="flex-1 text-sm font-semibold">{name}</span>
      {value != null && <span className={cx("max-w-40 truncate text-[13px]", tone || "text-muted")}>{value}</span>}
      <ChevronRight className="size-4 text-muted" aria-hidden />
    </button>
  );
}

export function BackRow({ name, onBack }: { name: string; onBack: () => void }) {
  return (
    <button type="button" autoFocus onClick={onBack} aria-label={`Back from ${name}`} className="-ml-1.5 flex h-9 items-center gap-1.5 self-start rounded-lg pr-3 pl-1 text-[15px] font-semibold hover:bg-raised">
      <ChevronLeft className="size-4 text-muted" aria-hidden />
      {name}
    </button>
  );
}

/** This episode's title style: the show's style unless changed here. Changes stay on this episode
 * (kept when it's laid out again) until "Show style" drops them or "Use for whole show" moves them to the show. */
export function EpisodeStyle({
  style,
  overrides,
  label,
  onLabel,
  disabled,
  artShown,
  showId,
  onChange,
  onPromote,
}: {
  style: CardStyle | null;
  overrides: StyleOverrides;
  /** The season and episode line's words. */
  label: string;
  onLabel: (text: string, now?: boolean) => void;
  disabled: boolean;
  artShown: boolean;
  showId: number;
  onChange: (next: StyleOverrides) => void;
  onPromote: (key: keyof StyleOverrides) => void;
}) {
  const value = <K extends keyof StyleOverrides>(k: K) => (overrides[k] ?? style?.show[k]) as NonNullable<StyleOverrides[K]>;
  const set = (k: keyof StyleOverrides, v: string | number) => onChange({ ...overrides, [k]: v });
  const reset = (k: keyof StyleOverrides) => {
    const next = { ...overrides };
    delete next[k];
    onChange(next);
  };

  const row = (k: keyof StyleOverrides, name: string, control: ReactNode) => (
    <div className="flex flex-col gap-1.5">
      <Row name={name}>{control}</Row>
      {k in overrides && (
        <span className="-my-1 flex items-center text-xs whitespace-nowrap text-muted">
          <span className="flex-1">Only this episode</span>
          <button type="button" onClick={() => reset(k)} disabled={disabled} aria-label={`${name}: back to the show's style`} className="min-h-8 px-1.5 font-semibold text-text hover:underline disabled:opacity-50">
            Show style
          </button>
          <button type="button" onClick={() => onPromote(k)} disabled={disabled} aria-label={`${name}: use for whole show`} className="-mr-1.5 min-h-8 px-1.5 font-semibold text-text hover:underline disabled:opacity-50">
            Use for whole show
          </button>
        </span>
      )}
    </div>
  );
  const color = (k: "title_color" | "label_color", name: string) => (
    <input type="color" aria-label={name} value={value(k).toLowerCase()} disabled={disabled} onChange={(e) => set(k, e.target.value.toUpperCase())} className="h-8 w-[150px] cursor-pointer rounded-lg border border-edge bg-raised p-0.5" />
  );
  const size = (k: "title_scale" | "label_scale", name: string, fallback: number, range: { min: number; max: number; step: number }) => {
    const share = (value(k) ?? fallback) * 100;
    return (
      <>
        <Slider label={name} {...range} value={share} onChange={(v) => set(k, v / 100)} disabled={disabled} className="w-[100px]" />
        <span className="w-10 text-right font-mono text-xs text-muted" title="Of the card's height">
          {Math.round(share * 10) / 10}%
        </span>
      </>
    );
  };

  return (
    <div className="flex flex-col gap-4">
      {style && (
        <>
          {row("title_font", "Title font", <Select label="Title font" value={value("title_font")} options={style.fonts.map((f) => ({ value: f, label: f }))} onChange={(f) => f !== value("title_font") && set("title_font", f)} disabled={disabled} align="end" className="h-8 w-[150px]" />)}
          {row("title_color", "Title colour", color("title_color", "Title colour"))}
          {row("title_scale", "Title size", size("title_scale", "Title size", 0.12, { min: 8, max: 22, step: 0.5 }))}
        </>
      )}
      <label className="flex flex-col gap-2 border-t border-line pt-4 text-[13px] leading-[18px] font-medium text-soft">
        Season and episode
        <input value={label} disabled={disabled} maxLength={60} onChange={(e) => onLabel(e.target.value)} onKeyDown={(e) => e.key === "Enter" && onLabel(label, true)} className={cx(field, "font-mono font-normal")} />
      </label>
      {style && (
        <>
          {row("label_color", "Its colour", color("label_color", "Season and episode colour"))}
          {row("label_scale", "Its size", size("label_scale", "Season and episode size", 0.045, { min: 2.5, max: 8, step: 0.25 }))}
        </>
      )}
      <p className="text-xs leading-5 text-muted">
        {artShown && "Changing these replaces this card's old title art with the typed title. "}
        Everything else, and the style every new episode gets, is in{" "}
        <Link href={`/shows/${showId}`} className="text-text underline">
          Title style
        </Link>{" "}
        on the show page.
      </p>
    </div>
  );
}

export function Versions({ detail, doc, disabled, onUse, onCompare }: { detail: CardDetail; doc: CardDoc; disabled: boolean; onUse: (id: number) => void; onCompare: (left?: number) => void }) {
  const v = detail.version;
  const layers = useLayers(detail, doc);
  return (
    <div className="flex flex-col gap-4">
      {detail.versions.length > 1 && (
        <Button onClick={() => onCompare()} title="Compare two versions side by side (C)">
          Compare versions <Key>C</Key>
        </Button>
      )}
      <ul className="flex flex-col gap-3">
        {detail.versions.map((ver) => (
          <li key={ver.id} className="flex items-center gap-3">
            <img src={cardImage(detail.card.id, ver.id, 96)} alt="" className="aspect-video w-[72px] shrink-0 rounded-md bg-raised object-cover" />
            <span className="flex min-w-0 flex-1 flex-col">
              <span className="text-[13px] font-semibold">
                Version {ver.version_no} <span className="font-normal text-muted">· {sourceLabel(ver.layout_source)}</span>
              </span>
              <span className="truncate text-xs text-muted">{formatDateTime(ver.created_at)}</span>
              {ver.id === detail.card.applied_version_id && <span className="text-xs text-approved">Sent</span>}
            </span>
            {ver.id === detail.card.current_version_id ? (
              <span className="text-xs font-semibold text-muted">In use</span>
            ) : (
              <span className="-my-1 -mr-2 flex flex-col items-end text-xs font-semibold pointer-coarse:flex-row">
                <button type="button" onClick={() => onUse(ver.id)} disabled={disabled} aria-label={`Use version ${ver.version_no}`} className="min-h-6 px-2 hover:underline disabled:opacity-50 pointer-coarse:min-h-10">
                  Use
                </button>
                <button type="button" onClick={() => onCompare(ver.id)} aria-label={`Compare version ${ver.version_no}`} className="min-h-6 px-2 text-muted hover:text-text hover:underline pointer-coarse:min-h-10">
                  Compare
                </button>
              </span>
            )}
          </li>
        ))}
      </ul>
      {(v?.reason || !!v?.flags.length) && (
        <div className="flex flex-col gap-2 border-t border-line pt-4">
          <h3 className="text-[13px] font-semibold">Why it looks like this</h3>
          {v.reason && <p className="text-xs leading-5 text-soft">{v.reason}</p>}
          {v.flags.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {v.flags.map((f) => (
                <span key={f} className="rounded-full border border-stale/50 px-2 py-0.5 text-[11px] text-stale">
                  {flagText(f)}
                </span>
              ))}
            </div>
          )}
        </div>
      )}
      <div className="flex flex-col gap-2 border-t border-line pt-4">
        <h3 className="text-[13px] font-semibold">Layers, top to bottom</h3>
        <ul className="flex flex-col gap-1.5 text-xs">
          {layers.map((l) => (
            <li key={l.id} className={cx("flex justify-between gap-4", l.hidden && "opacity-60")}>
              <span className="shrink-0">{l.name}</span>
              <span className="truncate text-muted">{l.note}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function useLayers(detail: CardDetail, doc: CardDoc) {
  const v = detail.version;
  const stillId = stillOf(doc);
  return useMemo(() => {
    const art = doc.layers.find((l) => l.type === "art");
    const artOn = !!art && !art.hidden;
    return doc.layers
      .map((l) => {
        let name = l.id;
        let note = "";
        if (l.type === "image") {
          // The card's own still can have left the choices, for a copy without black bars.
          const from = detail.stills.find((s) => s.id === stillId)?.source ?? (stillId === v?.still_id ? v?.analysis?.still_source : undefined);
          name = "Still";
          note = !from ? "" : from === "frame" ? "from the video file" : from === "upload" ? "uploaded by you" : `from ${from === "tmdb" ? "TMDB" : server().label}`;
        } else if (l.type === "scrim") {
          name = "Shadow behind the text";
          note = l.style === "none" ? "off" : `${SCRIMS.find((s) => s.value === l.style)?.label ?? l.style}, ${Math.round((l.opacity ?? 0) * 100)}%`;
        } else if (l.type === "text" && l.id === "title") {
          name = "Title";
          note = l.hidden ? (artOn ? "kept behind the title art" : "hidden") : `${l.font} ${l.weight ?? ""}`;
        } else if (l.type === "text" && l.id === "label") {
          name = "Season and episode";
          note = l.hidden ? (artOn ? "drawn into the title art" : "hidden") : l.text;
        } else if (l.type === "art") {
          name = "Title art";
          note = l.hidden ? "not used (typed title shown)" : "drawn like the show's logo";
        }
        return { id: l.id, name, note, hidden: !!l.hidden };
      })
      .reverse();
  }, [doc, detail.stills, stillId, v]);
}

export function ExportCard({ cardId }: { cardId: number }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const psd = async () => {
    setBusy(true);
    setError(null);
    try {
      const { downloadPsd } = await import("../card/psd");
      await downloadPsd(cardId);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't make the PSD.");
    }
    setBusy(false);
  };
  return (
    <div className="flex flex-col gap-3">
      <Button onClick={psd} busy={busy} title="Photoshop file with one layer per part of the card">
        Layered PSD
      </Button>
      <a href={`/api/cards/${cardId}/export.zip`} title="card.jpg, one transparent PNG per layer, and the layer document" className="flex items-center justify-center rounded-lg bg-raised px-3.5 py-2 text-sm leading-5 font-semibold hover:bg-hover">
        ZIP of layers
      </a>
      <p className="text-xs text-muted">Exports the saved card.</p>
      {error && <p className="text-xs text-failed">{error}</p>}
    </div>
  );
}

// -- the other servers ------------------------------------------------------------------------

/** What another server has of this card. */
type OtherState = "missing" | "covered" | "unsent" | "sent" | "old" | "stale" | "taken_over" | "kept" | "artist" | "failed";
const SERVER_STATE: Record<OtherState, { text: string; tone: string }> = {
  missing: { text: "episode not found there", tone: "" },
  covered: { text: "gets another copy's card", tone: "" },
  unsent: { text: "not sent yet", tone: "" },
  sent: { text: "sent", tone: "text-approved" },
  old: { text: "an older version", tone: "" },
  stale: { text: "replaced there", tone: "text-stale" },
  taken_over: { text: "replaced again by another app", tone: "text-stale" },
  kept: { text: "keeping their picture", tone: "" },
  artist: { text: "artist's card", tone: "" },
  failed: { text: "couldn't be sent", tone: "text-failed" },
};

/** What another server has of this card, in words: with several copies there (TV and 4K), says how many. */
export function stateText(o: CardOnServer, version: number | null): string {
  const st = stateOf(o, version);
  if (st === "covered") return `gets the ${o.covered_by} card`;
  if (o.off) return "not updated there any more";
  if (o.held && (st === "unsent" || st === "old" || st === "failed")) return "waits until you check its library mapping";
  return o.copies > 1 ? `${SERVER_STATE[st].text} (${o.copies} copies)` : SERVER_STATE[st].text;
}

export function stateOf(o: CardOnServer, version: number | null): OtherState {
  if (!o.found) return o.covered_by ? "covered" : "missing";
  if (o.state === "") return "unsent";
  return o.state === "sent" && version != null && o.sent_version_id !== version ? "old" : o.state;
}

/** Why a card couldn't be sent there, or its original put back (it's off the main server, but still there). */
function problem(o: CardOnServer, card: CardDetail["card"]): string | null {
  const stuck = card.applied_version_id == null && card.restorable;
  return stateOf(o, card.current_version_id) === "failed" || stuck ? o.error : null;
}

/** One line about all of them: the first with a problem, or what they share. */
export function serversLine({ card }: CardDetail): { text: string; tone: string } {
  const { servers: others, current_version_id: version } = card;
  const stuck = others.find((o) => problem(o, card));
  if (stuck) return { text: `${stuck.name}: needs a look`, tone: "text-failed" };
  const odd = others.find((o) => !o.off && SERVER_STATE[stateOf(o, version)].tone && stateOf(o, version) !== "sent");
  if (odd) return { text: `${odd.name}: ${stateText(odd, version)}`, tone: SERVER_STATE[stateOf(odd, version)].tone };
  const says = new Set(others.map((o) => stateText(o, version)));
  if (says.size === 1) return { text: [...says][0], tone: "" };
  const waits = others.filter((o) => ["unsent", "old"].includes(stateOf(o, version)) && !o.off).length;
  return { text: waits ? `${waits} of ${others.length} not up to date` : `${others.length} servers`, tone: "" };
}

export function OtherServers({ detail, disabled, dirty, onKeep, onSendAgain, onUseOurs }: { detail: CardDetail; disabled: boolean; dirty: boolean; onKeep: (o: CardOnServer) => void; onSendAgain: (o: CardOnServer) => void; onUseOurs: (o: CardOnServer) => void }) {
  const { status, applied_version_id: sent, current_version_id: current, servers } = detail.card;
  const choice = !!detail.artist?.pick;
  const action = (name: string, title: string, run: () => void, off = false) => (
    <Button onClick={run} disabled={disabled || off} title={title} className="self-start px-3 py-1 text-[13px]">
      {name}
    </Button>
  );
  return (
    <ul className="flex flex-col">
      {servers.map((o) => {
        const st = stateOf(o, current);
        return (
          <li key={o.server_id} className="flex flex-col gap-2 border-t border-line py-3 first:border-t-0 first:pt-0">
            <span className="flex flex-col">
              <span className="text-sm font-semibold">{o.name}</span>
              <span className={cx("text-[13px]", SERVER_STATE[st].tone || "text-muted")}>{stateText(o, current)}</span>
            </span>
            {problem(o, detail.card) && <span className="text-xs leading-5 text-failed">{o.error}</span>}
            {(o.state === "stale" || o.state === "taken_over") && !o.off && sent != null && action("Keep theirs", `Keep the picture ${o.name} shows now and stop sending this card there`, () => onKeep(o), dirty)}
            {o.state === "artist" && !o.off && !o.held && status === "applied" && sent === current && action("Use FrameTxt's card", `Replace the artist's card on ${o.name}`, () => onUseOurs(o), dirty)}
            {o.state === "kept" && !o.off && !o.held && sent != null && !choice && action("Send ours again", `Put this card back on ${o.name}`, () => onSendAgain(o), dirty)}
          </li>
        );
      })}
    </ul>
  );
}

// -- worth knowing ----------------------------------------------------------------------------

/** What needs a look about this card, above its settings: empty when nothing does. */
export function cardNotes({ detail, check, dirty }: { detail: CardDetail; check: CardCheck | null; dirty: boolean }): ReactNode[] {
  const { status, plex_change: change } = detail.card;
  const choice = !!detail.artist?.pick;
  const flags = dirty ? [] : checkFlags(detail.version?.flags);
  const note = (key: string, title: string, body: ReactNode, tone: "stale" | "failed" | "plain" = "stale") => (
    <div key={key} role={tone === "failed" ? "alert" : undefined} className={cx("flex flex-col gap-1 rounded-lg border px-3 py-2.5", tone === "stale" ? "border-stale/40 bg-stale/10" : tone === "failed" ? "border-failed/40 bg-failed/10" : "border-edge")}>
      <span className={cx("text-[13px] font-semibold", tone === "stale" && "text-stale", tone === "failed" && "text-failed")}>{title}</span>
      <div className="text-xs leading-5 text-soft first-letter:uppercase">{body}</div>
    </div>
  );
  return [
    status === "failed" && detail.last_error && note("failed", "The last layout failed", detail.last_error, "failed"),
    change &&
        !choice &&
        (status === "stale" || status === "taken_over") &&
        note(
          "change",
          status === "taken_over" ? `Replaced on ${server().label} ${change.times} times` : `Changed in ${server().label} since it was sent`,
          <>
            {REPLACED_BY[change.source] ?? REPLACED_BY.unknown}
            {change.provider && change.source !== "another_app" ? ` (${change.provider})` : ""}.{" "}
            {status === "taken_over"
              ? "FrameTxt stopped sending it back to review so the two apps don't keep taking turns. Turn off episode thumbnails for this show in the other app, then send it again."
              : "Sending it again puts this card back. If another app keeps replacing it, turn that off in the other app first."}
          </>,
        ),
    flags.length > 0 &&
        note(
          "flags",
          ["approved", "applied"].includes(status) ? "Flagged when it was laid out" : choice ? "Worth a look before you use it" : "Worth a look before you approve",
          flags.map((f) => (
            <p key={f}>
              <span className="font-semibold">{flagText(f)}.</span> {CHECK_HINT[f]}
            </p>
          )),
        ),
    check && check.warnings.length > 0 && note("rules", "Outside the usual layout rules", `${check.warnings.join(" ")} You can still save it.`, "plain"),
  ].filter(Boolean);
}
