// A show's Title style: the window its page opens. Previews on the left, what's set on the right.
// Design: Paper, page "28 shadcn rebuild", frames 26 to 30.
import { ChevronRight, RotateCcw, Sparkle, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  aiCostText,
  api,
  ApiError,
  flagText,
  placementWhyNot,
  type LayoutCount,
  type PlacementSettings,
  type StylePreview,
  type TextPosition,
  type TitleStyle,
} from "../api";
import { artistName } from "../artist";
import { Autocomplete } from "../components/ui/autocomplete";
import { buttonVariants } from "../components/ui/button";
import { DialogContent, DialogRoot, DialogTitle } from "../components/ui/dialog";
import { Select, type Option } from "../components/ui/select";
import { Slider } from "../components/ui/slider";
import { confirm } from "../confirm";
import { Link } from "../router";
import { server } from "../server";
import { Banner, Button, cx, Spinner, Toggle } from "../ui";
import { Poster } from "./Library";
import { Choices, monoInput } from "./SettingsParts";

/** A separator the S/E line's picture can replace: " · ", " | ", " ▸ "… (as on the server). */
const SEPARATOR = /\s[·•▸▶›»>|/\-–—:]\s/;

export const PRESET_NAMES: Record<string, string> = {
  short: "S02 · E01",
  words: "SEASON TWO ▸ EPISODE ONE",
  episode: "EPISODE 1",
  season_episode: "SEASON 2 · EPISODE 1",
};

export const POSITION_NAMES: Record<TextPosition, string> = {
  auto: "Automatic",
  bottom_left: "Bottom left",
  bottom_center: "Bottom center",
  bottom_right: "Bottom right",
  middle_left: "Middle left",
  middle_right: "Middle right",
};
// Laid out like the card: the middle spots on the top row (Automatic between them), the bottom ones below.
export const GRID: TextPosition[] = ["middle_left", "auto", "middle_right", "bottom_left", "bottom_center", "bottom_right"];

export const SCRIM_NAMES: Record<string, string> = {
  soft: "Soft side",
  vignette: "Soft oval",
  gradient: "Corner gradient",
  auto: "Automatic",
  none: "No shadow",
};

export const WEIGHTS: [number, string][] = [
  [300, "Light"],
  [400, "Regular"],
  [500, "Medium"],
  [600, "Semibold"],
  [700, "Bold"],
  [800, "Extra bold"],
  [900, "Black"],
];
export const weightName = (w: number) => WEIGHTS.find(([v]) => v === w)?.[1] ?? String(w);
const weights = WEIGHTS.map(([value, label]) => ({ value, label }));

// -- the settings' parts ----------------------------------------------------------------------

const control = "w-[200px] max-w-[62%] shrink-0";

function Hint({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cx("text-[13px] leading-[19px] [overflow-wrap:anywhere]", className ?? "text-muted")}>{children}</p>;
}

/** One part of the style, closed at first, with what's set beside its name. */
function Part({ title, summary, children }: { title: string; summary: string; children: ReactNode }) {
  return (
    <details className="group border-t border-line">
      <summary className="flex min-h-12 cursor-pointer list-none items-center gap-2.5 py-2 select-none hover:[&_svg]:text-text [&::-webkit-details-marker]:hidden">
        <span className="flex-1 text-[15px] leading-5 font-semibold">{title}</span>
        <span className="max-w-[50%] truncate text-[13px] text-muted group-open:hidden" title={summary}>
          {summary}
        </span>
        <ChevronRight className="size-4 shrink-0 text-muted transition-transform group-open:rotate-90" aria-hidden />
      </summary>
      <div className="flex flex-col gap-2.5 pt-0.5 pb-5">{children}</div>
    </details>
  );
}

/** A name on the left, its control on the right. */
function Line({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex min-h-9 items-center justify-between gap-3">
      <span className="min-w-0 text-sm leading-5 text-soft">{name}</span>
      {children}
    </div>
  );
}

/** `label`: the setting's whole name, for one that's in two parts ("Title weight"). */
function Pick<T extends string | number>({ name, label = name, ...select }: { name: string; label?: string; value: T; options: Option<T>[]; onChange: (v: T) => void }) {
  return (
    <Line name={name}>
      <Select label={label} align="end" className={control} {...select} />
    </Line>
  );
}

function Slide({ name, label = name, shown, ...slider }: { name: string; label?: string; shown: string; value: number; min: number; max: number; step: number; onChange: (v: number) => void }) {
  return (
    <Line name={name}>
      <span className={cx(control, "flex items-center gap-3")}>
        <Slider label={label} className="w-auto min-w-0 flex-1" {...slider} />
        <span className="w-10 text-right font-mono text-xs">{shown}</span>
      </span>
    </Line>
  );
}

function Color({ name, label = name, value, onChange }: { name: string; label?: string; value: string; onChange: (v: string) => void }) {
  return (
    <Line name={name}>
      <span className={cx(control, "flex gap-2")}>
        <input type="color" aria-label={`${label}: pick`} value={value.toLowerCase()} onChange={(e) => onChange(e.target.value.toUpperCase())} className="h-9 w-9 shrink-0 cursor-pointer rounded-lg border border-edge bg-transparent p-0.5" />
        <input aria-label={label} className={monoInput} value={value} onChange={(e) => onChange(e.target.value)} spellCheck={false} />
      </span>
    </Line>
  );
}

function Font({ label, value, fonts, onChange }: { label: string; value: string; fonts: string[]; onChange: (v: string) => void }) {
  return (
    <Line name="Font">
      <Autocomplete label={label} value={value} options={fonts} onChange={onChange} none={fonts.length ? "Not one of yours. FrameTxt will look for it on Google Fonts." : "Your fonts haven't loaded. You can still type a name."} className={control} />
    </Line>
  );
}

/** With Automatic: who picks each card's still and spot. */
function WhoPicks({ value, info, onChange }: { value: "default" | "rules" | "ai"; info: PlacementSettings | null; onChange: (v: "default" | "rules" | "ai") => void }) {
  const whyNot = info ? placementWhyNot(info) : null;
  return (
    <>
      <Pick
        name="Who picks the spot"
        value={value}
        options={[
          { value: "default", label: `Default (${info?.mode === "ai" ? "AI model" : "built-in rules"})` },
          { value: "rules", label: "Built-in rules" },
          // Can't be picked without a model that can do it, unless it already is.
          ...(whyNot && value !== "ai" ? [] : [{ value: "ai" as const, label: "AI model", note: info?.model }]),
        ]}
        onChange={onChange}
      />
      {whyNot && <Hint className={value === "ai" ? "text-stale" : undefined}>{value === "ai" ? `${whyNot} Until then the rules pick, and the card says so.` : `An AI model can't pick yet. ${whyNot}`}</Hint>}
    </>
  );
}

const pct = (v: number) => `${Math.round(v * 1000) / 10}%`;

/**
 * Per-show title style: let your AI model design lettering that matches the show's logo,
 * or set it by hand. Previews are free (rules placement, no AI calls); nothing changes on
 * your cards until you choose "Use for all episodes".
 */
export function TitleStyleDialog({ showId, showTitle, poster, aiModel, artist, onClose, onApplied }: {
  showId: number;
  showTitle: string;
  poster: string | null;
  aiModel: string | null;
  /** Settings → AURA, Suggest the artist's style: whose cards this show's style could be matched to. */
  artist?: string | null;
  onClose: () => void;
  onApplied: (message: string) => void;
}) {
  const [style, setStyle] = useState<TitleStyle | null>(null);
  const [saved, setSaved] = useState<TitleStyle | null>(null);
  const [fonts, setFonts] = useState<string[]>([]);
  const [presets, setPresets] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<StylePreview | null>(null);
  const [busy, setBusy] = useState<"" | "preview" | "design" | "apply" | "reset">("");
  const [error, setError] = useState<{ text: string; /** The previews couldn't be drawn: over once they can. */ preview?: boolean } | null>(null);
  const [attempt, setAttempt] = useState<{ model: string; error: string } | null>(null);
  // Hand edits refresh the preview on their own, shortly after the last change.
  const [editTick, setEditTick] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [customFormat, setCustomFormat] = useState(false);
  const [placementInfo, setPlacementInfo] = useState<PlacementSettings | null>(null);
  const styleRef = useRef<TitleStyle | null>(null);
  const previewSeq = useRef(0);
  const editTimer = useRef(0);
  styleRef.current = style;

  useEffect(() => {
    api.get<{ style: TitleStyle; presets: Record<string, string>; last_attempt: { model: string; error: string } | null }>(`/api/shows/${showId}/style`).then(
      (r) => {
        setStyle(r.style);
        setSaved(r.style);
        setPresets(r.presets);
        setAttempt(r.last_attempt);
        void runPreview(false); // show the current style straight away (free)
      },
      () => setError({ text: "Couldn't load this show's style." }),
    );
    api.get<{ fonts: string[] }>("/api/fonts").then((r) => setFonts(r.fonts), () => undefined);
    api.get<PlacementSettings>("/api/settings/placement").then(setPlacementInfo, () => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showId]);

  const set = <K extends keyof TitleStyle>(k: K, v: TitleStyle[K]) => setMany({ [k]: v } as Partial<TitleStyle>);
  const setMany = (edits: Partial<TitleStyle>) => {
    setStyle((s) => (s ? { ...s, ...edits, source: "user" } : s));
    setEditTick((t) => t + 1);
  };

  const iconInput = useRef<HTMLInputElement>(null);
  const [iconBusy, setIconBusy] = useState(false);
  const uploadIcon = async (file: File) => {
    setIconBusy(true);
    try {
      setMany(await api.upload<Partial<TitleStyle>>(`/api/shows/${showId}/style/label-icon`, file));
      setError(null);
    } catch (e) {
      setError({ text: e instanceof ApiError ? e.message : "That picture couldn't be added." });
    }
    setIconBusy(false);
  };

  useEffect(() => {
    if (!editTick) return;
    editTimer.current = window.setTimeout(() => {
      editTimer.current = 0;
      if (styleRef.current) void refreshPreview(styleRef.current);
    }, 700);
    return () => window.clearTimeout(editTimer.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editTick]);

  /** Re-render the previews with hand edits, without blocking the window. Only the newest
   * request counts, and the fields keep what you typed (the answer doesn't overwrite them). */
  const refreshPreview = async (edits: TitleStyle) => {
    window.clearTimeout(editTimer.current);
    const seq = ++previewSeq.current;
    setRefreshing(true);
    try {
      const r = await api.post<StylePreview>(`/api/shows/${showId}/style/preview`, { style: edits });
      if (seq !== previewSeq.current) return;
      setPreview(r);
      // Only its own: what went wrong with saving or reading the poster stays.
      setError((now) => (now?.preview ? null : now));
    } catch (e) {
      const text = e instanceof ApiError ? e.message : "Preview failed.";
      if (seq === previewSeq.current) setError((now) => (now && !now.preview ? now : { text, preview: true }));
    }
    if (seq === previewSeq.current) setRefreshing(false);
  };

  /** Shows the saved style, or has the AI model read the poster first (one request, two when the first answer can't be used) and shows what it made of it. */
  const runPreview = async (design: boolean) => {
    // An edit still on its way would count as newer than the answer, and throw it away.
    window.clearTimeout(editTimer.current);
    const seq = ++previewSeq.current;
    setRefreshing(false);
    setBusy(design ? "design" : "preview");
    setError(null);
    try {
      const r = await api.post<StylePreview>(`/api/shows/${showId}/style/preview`, design ? { design: true } : {});
      if (seq === previewSeq.current) {
        setPreview(r);
        if (design) {
          setStyle(r.style);
          setCustomFormat(false);
          setAttempt(null);
        }
      }
    } catch (e) {
      if (seq === previewSeq.current) {
        setError({ text: e instanceof ApiError ? e.message : "Preview failed.", preview: !design });
        if (design && styleRef.current?.source === "user") void refreshPreview(styleRef.current); // the edit that was on its way
      }
    }
    setBusy((b) => (b === (design ? "design" : "preview") ? "" : b));
  };

  const aiFor = (s: TitleStyle | null, info: PlacementSettings | null) => {
    const who = s?.placement ?? "default";
    return (s?.text_position ?? "auto") === "auto" && (who === "default" ? info?.mode === "ai" : who === "ai");
  };
  const picker = style?.placement ?? "default";
  const usesAi = aiFor(style, placementInfo);

  const apply = async () => {
    if (!style) return;
    setBusy("apply");
    setError(null);
    try {
      // Who picks the spots by default may have changed since the window opened, and says whether this sends AI requests.
      const theDefault = (style.text_position ?? "auto") === "auto" && (style.placement ?? "default") === "default";
      const info = theDefault ? await api.get<PlacementSettings>("/api/settings/placement") : placementInfo;
      if (aiFor(style, info)) {
        // Say what it costs before sending AI requests (one per card).
        const n = await api.get<LayoutCount>(`/api/shows/${showId}/layout/count?force=true`);
        const cost = aiCostText(n.episodes, n.model ?? info?.model ?? null);
        if (cost && !(await confirm({ title: "Use for all episodes?", text: `${n.episodes} ${n.episodes === 1 ? "episode" : "episodes"} of ${showTitle} ${n.episodes === 1 ? "is" : "are"} laid out again.`, cost, action: `Lay out ${n.episodes} again` }))) {
          setBusy("");
          return;
        }
      }
      const r = await api.put<{ queued: { queued: number } | number | null; notes: string[] }>(`/api/shows/${showId}/style`, {
        style,
        apply: true,
      });
      const n = typeof r.queued === "number" ? r.queued : r.queued?.queued ?? 0;
      onApplied(`Title style saved. ${n} episodes queued to be laid out again.`);
      onClose();
    } catch (e) {
      setError({ text: e instanceof ApiError ? e.message : "Couldn't save the style." });
      setBusy("");
    }
  };

  const reset = async () => {
    setBusy("reset");
    setError(null);
    try {
      const r = await api.del<{ style: TitleStyle }>(`/api/shows/${showId}/style`);
      setStyle(r.style);
      setSaved(r.style);
      setCustomFormat(false);
      setAttempt(null);
      await runPreview(false);
    } catch (e) {
      setError({ text: e instanceof ApiError ? e.message : "Couldn't reset the style." });
      setBusy("");
    }
  };

  const matched = Object.keys(presets).find((k) => presets[k] === style?.label_format);
  const presetKey = customFormat || !matched ? "custom" : matched;
  const position = style?.text_position ?? "auto";
  const working = busy === "design" || busy === "apply" || busy === "reset";
  const drawing = refreshing || busy === "preview" || busy === "design";

  return (
    // Not while it's being used for the episodes: that may be asking something in a window of its own. And a stray click or
    // Escape doesn't lose what the AI model is reading.
    <DialogRoot open onOpenChange={(open) => !open && busy !== "apply" && busy !== "design" && onClose()}>
      <DialogContent
        aria-modal="true"
        className="h-[846px] w-[1180px] gap-0 overflow-hidden bg-surface p-0 compact:fixed compact:inset-0 compact:h-auto compact:max-h-none compact:w-auto compact:rounded-none compact:border-0"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="@container flex min-h-0 flex-1 flex-col">
          <div className="flex min-h-16 shrink-0 items-center gap-4 border-line pt-[env(safe-area-inset-top)] pr-3 pl-4 @4xl:border-b @4xl:pl-6">
            <DialogTitle className="flex flex-1 items-baseline gap-3">
              <span className="whitespace-nowrap">Title style</span>
              <span className="min-w-0 truncate font-mono text-[13px] font-normal tracking-normal text-muted">{showTitle}</span>
            </DialogTitle>
            <button type="button" onClick={onClose} disabled={busy === "apply"} aria-label="Close" className="flex size-11 shrink-0 items-center justify-center rounded-lg text-muted hover:text-text disabled:opacity-50">
              <X className="size-5" aria-hidden />
            </button>
          </div>

          {error && (
            <div className="px-4 pb-4 @4xl:px-6 @4xl:pt-4">
              <Banner tone="error" title={error.text} />
            </div>
          )}

          {!style ? (
            <div className="flex flex-1 items-center justify-center gap-2 text-sm text-muted">
              {!error && (
                <>
                  <Spinner /> Loading…
                </>
              )}
            </div>
          ) : (
            // Beside each other when there's room. Above each other, the previews stay in view unless that leaves too little for the settings.
            <div className="flex min-h-0 flex-1 flex-col @4xl:flex-row @max-4xl:overflow-y-auto">
              <Previews preview={preview} drawing={drawing} says={busy === "design" ? "Reading the poster…" : preview ? "Updating…" : "Drawing the previews…"} />

              <div inert={working} aria-busy={working} className={cx("min-h-60 flex-1 overflow-y-auto border-line @4xl:min-h-0 px-4 pt-5 @4xl:w-[422px] @4xl:flex-none @4xl:border-l @4xl:px-6 short:@max-4xl:flex-none short:@max-4xl:overflow-visible", working && "opacity-60")}>
                <div className="flex gap-3.5 pb-5">
                  <Poster path={poster} title={showTitle} w={60} h={88} className="rounded-md" />
                  <div className="flex min-w-0 flex-1 flex-col gap-1">
                    <h3 className="text-[15px] leading-5 font-semibold">Matched to the poster</h3>
                    <Hint>{posterText(style, attempt, !!aiModel)}</Hint>
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 pt-1.5">
                      {aiModel ? (
                        <>
                          <Button type="button" onClick={() => runPreview(true)} busy={busy === "design"} disabled={!!busy || iconBusy}>
                            {busy !== "design" && <Sparkle className="size-4" aria-hidden />}
                            {style.source === "ai" ? "Read it again" : "Read the poster"}
                          </Button>
                          <span className="text-[13px] text-muted">1 or 2 AI requests</span>
                        </>
                      ) : (
                        <Link href="/settings/ai" className={buttonVariants()}>
                          <Sparkle className="size-4" aria-hidden /> Add an AI model
                        </Link>
                      )}
                    </div>
                  </div>
                </div>

                {artist != null && (
                  <Link href={`/shows/${showId}/match`} className="flex min-h-16 items-center gap-3 border-t border-line py-2.5 hover:[&_svg]:text-text">
                    <span className="size-2 shrink-0 rounded-full bg-artist" />
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="text-[15px] leading-5 font-semibold">Match the artist's cards</span>
                      <span className="text-[13px] leading-[19px] text-muted [overflow-wrap:anywhere]">Find a title style close to {artistName(artist)}'s.</span>
                    </span>
                    <ChevronRight className="size-4 shrink-0 text-muted" aria-hidden />
                  </Link>
                )}

                <Part title="Where the text goes" summary={`${POSITION_NAMES[position]}${usesAi ? " · AI model" : ""}`}>
                  <Choices label="Where the text goes" className="grid grid-cols-3 gap-2">
                    {GRID.map((at) => (
                      <button
                        key={at}
                        type="button"
                        role="radio"
                        aria-checked={position === at}
                        onClick={() => set("text_position", at)}
                        className={cx(
                          "min-h-9 rounded-lg border px-1 py-1.5 text-[13px] leading-[18px] font-medium",
                          position === at ? "border-text bg-raised text-text" : "border-edge text-soft hover:bg-raised/50 hover:text-text",
                        )}
                      >
                        {POSITION_NAMES[at]}
                      </button>
                    ))}
                  </Choices>
                  {position === "auto" && <WhoPicks value={picker} info={placementInfo} onChange={(v) => set("placement", v)} />}
                  <Hint>
                    {position !== "auto"
                      ? `Every episode puts the text here. If a face is in the way on an episode's still, a new still is pulled from TMDB or ${server().label}; if none has room, the rules pick another spot and the card says so.`
                      : usesAi
                        ? "For each episode, the AI model picks the best still and spot among the ones the rules allow: one request per card, only when cards are laid out. Previews here show the rules' pick and are free."
                        : "The rules pick the clearest spot on each episode."}
                  </Hint>
                </Part>

                <Part title="Title" summary={`${style.title_font} · ${weightName(style.title_weight)}`}>
                  <Font label="Title font" value={style.title_font} fonts={fonts} onChange={(v) => set("title_font", v)} />
                  <Hint>Pick one, or type the name of any Google font. It's downloaded for the preview.</Hint>
                  <Pick name="Weight" label="Title weight" value={style.title_weight} options={weights} onChange={(v) => set("title_weight", v)} />
                  <Pick
                    name="Case"
                    label="Title case"
                    value={style.title_case}
                    options={[
                      { value: "upper", label: "UPPERCASE" },
                      { value: "title", label: "Title Case" },
                      { value: "as_is", label: "As written" },
                    ]}
                    onChange={(v) => set("title_case", v)}
                  />
                  <Color name="Color" label="Title color" value={style.title_color} onChange={(v) => set("title_color", v)} />
                  <Slide name="Text size" label="Title text size" shown={pct(style.title_scale)} min={0.08} max={0.22} step={0.005} value={style.title_scale} onChange={(v) => set("title_scale", v)} />
                  <Slide name="Letter spacing" shown={style.title_tracking.toFixed(2)} min={-0.02} max={0.3} step={0.01} value={style.title_tracking} onChange={(v) => set("title_tracking", v)} />
                  <Slide name="Widest title" shown={`${Math.round((style.max_width ?? 0.5) * 100)}%`} min={0.3} max={0.8} step={0.01} value={style.max_width ?? 0.5} onChange={(v) => set("max_width", v)} />
                  <Hint>Titles use 40% of the width. A long title may spread up to this wide before it gets smaller.</Hint>
                  <Pick
                    name="Effect"
                    value={style.effect}
                    options={[
                      { value: "auto", label: "Automatic", note: "Soft shadow when needed" },
                      { value: "shadow", label: "Drop shadow" },
                      { value: "glow", label: "Glow" },
                      { value: "outline", label: "Outline" },
                      { value: "none", label: "None" },
                    ]}
                    onChange={(v) => set("effect", v)}
                  />
                  {(style.effect === "glow" || style.effect === "outline" || style.effect === "shadow") && <Color name="Effect color" value={style.effect_color} onChange={(v) => set("effect_color", v)} />}
                </Part>

                <Part
                  title="Shadow behind the text"
                  summary={
                    style.scrim_style === "none"
                      ? SCRIM_NAMES.none
                      : `${SCRIM_NAMES[style.scrim_style ?? "soft"] ?? SCRIM_NAMES.soft}${style.scrim_strength == null ? "" : ` · ${Math.round(style.scrim_strength * 100)}%`}`
                  }
                >
                  <Pick
                    name="Type"
                    label="Shadow type"
                    value={style.scrim_style ?? "soft"}
                    options={[
                      { value: "soft", label: SCRIM_NAMES.soft },
                      { value: "vignette", label: SCRIM_NAMES.vignette },
                      { value: "gradient", label: SCRIM_NAMES.gradient },
                      { value: "auto", label: SCRIM_NAMES.auto, note: "Oval, or a corner on bright stills" },
                      { value: "none", label: "None" },
                    ]}
                    onChange={(v) => set("scrim_style", v)}
                  />
                  {style.scrim_style !== "none" && (
                    <>
                      <Line name="Automatic strength">
                        <Toggle label="Automatic strength" checked={style.scrim_strength == null} onChange={(on) => set("scrim_strength", on ? null : 0.6)} />
                      </Line>
                      {style.scrim_strength == null ? (
                        <Hint>Just enough shadow to make the text easy to read.</Hint>
                      ) : (
                        <Slide name="Strength" label="Shadow strength" shown={`${Math.round(style.scrim_strength * 100)}%`} min={0.1} max={0.9} step={0.01} value={style.scrim_strength} onChange={(v) => set("scrim_strength", v)} />
                      )}
                    </>
                  )}
                </Part>

                <Part title="Season and episode line" summary={presetKey === "custom" ? style.label_format : (PRESET_NAMES[presetKey] ?? style.label_format)}>
                  <Pick
                    name="Format"
                    value={presetKey}
                    options={[...Object.keys(presets).map((k) => ({ value: k, label: PRESET_NAMES[k] ?? presets[k] })), { value: "custom", label: "Custom…" }]}
                    onChange={(k) => {
                      setCustomFormat(k === "custom");
                      if (k !== "custom") set("label_format", presets[k]);
                    }}
                  />
                  {presetKey === "custom" && (
                    <>
                      <input aria-label="Your format" className={cx(monoInput, "shrink-0")} value={style.label_format} onChange={(e) => set("label_format", e.target.value)} spellCheck={false} />
                      <Hint>
                        Type the line, with {"{season} {season2} {season_word} {episode} {episode2} {episode_word}"} where the numbers go, e.g. Season {"{season}"} | Ep. {"{episode}"}
                      </Hint>
                    </>
                  )}
                  <Font label="Season and episode font" value={style.label_font} fonts={fonts} onChange={(v) => set("label_font", v)} />
                  <Pick name="Weight" label="Season and episode weight" value={style.label_weight} options={weights} onChange={(v) => set("label_weight", v)} />
                  <Pick
                    name="Bold"
                    value={style.label_bold ?? "none"}
                    options={[
                      { value: "none", label: "Nothing" },
                      { value: "season", label: "The season number" },
                      { value: "episode", label: "The episode number" },
                    ]}
                    onChange={(v) => set("label_bold", v)}
                  />
                  {(style.label_bold ?? "none") !== "none" && style.label_weight >= 800 && <Hint>The line is already heavy, so the rest of it is drawn lighter to make the number stand out.</Hint>}
                  <Color name="Color" label="Season and episode color" value={style.label_color} onChange={(v) => set("label_color", v)} />
                  <Slide name="Text size" label="Season and episode text size" shown={pct(style.label_scale ?? 0.045)} min={0.025} max={0.08} step={0.0025} value={style.label_scale ?? 0.045} onChange={(v) => set("label_scale", v)} />
                  <Pick
                    name="Position"
                    value={style.label_position}
                    options={[
                      { value: "above", label: "Above the title" },
                      { value: "below", label: "Below the title" },
                    ]}
                    onChange={(v) => set("label_position", v)}
                  />
                </Part>

                <Part title="Picture between the numbers" summary={style.label_icon ? "Added" : "None"}>
                  <Line name="Picture">
                    <span className="flex flex-wrap items-center justify-end gap-2">
                      {style.label_icon ? (
                        <>
                          <img src={`/api/label-icons/${style.label_icon}`} alt="" className="h-9 max-w-24 rounded-lg border border-edge bg-raised object-contain p-1.5" />
                          <Button type="button" variant="ghost" onClick={() => set("label_icon", null)}>
                            Remove
                          </Button>
                        </>
                      ) : null}
                      <Button type="button" onClick={() => iconInput.current?.click()} busy={iconBusy}>
                        {style.label_icon ? "Change" : "Add a picture"}
                      </Button>
                    </span>
                    <input
                      ref={iconInput}
                      type="file"
                      aria-label="Picture between the numbers"
                      accept="image/png,image/webp,image/gif,image/jpeg,.png,.webp"
                      className="hidden"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        e.target.value = "";
                        if (file) void uploadIcon(file);
                      }}
                    />
                  </Line>
                  {style.label_icon ? (
                    <>
                      <Pick
                        name="Picture color"
                        value={style.label_icon_tint === false ? "own" : "text"}
                        options={[
                          { value: "text", label: "Same as the text" },
                          { value: "own", label: "Its own colors" },
                        ]}
                        onChange={(v) => set("label_icon_tint", v === "text")}
                      />
                      <Slide name="Picture size" shown={`${Math.round((style.label_icon_size ?? 1) * 100)}%`} min={0.5} max={2} step={0.05} value={style.label_icon_size ?? 1} onChange={(v) => set("label_icon_size", v)} />
                    </>
                  ) : null}
                  {style.label_icon && !SEPARATOR.test(style.label_format) ? (
                    <Hint className="text-stale">Your format has no separator (·, |, ▸…), so the picture isn't shown. Put one where it should go.</Hint>
                  ) : (
                    <Hint>Drawn where the separator (·, |, ▸…) is, about as tall as the capitals. A PNG with a transparent background works best.</Hint>
                  )}
                </Part>
                <p className="border-t border-line py-4 text-[13px] leading-[19px] text-muted @4xl:hidden">Previews are free. Your cards don't change until you use the style.</p>
              </div>
            </div>
          )}

          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-line px-4 pt-3 pb-[max(12px,env(safe-area-inset-bottom))] @4xl:px-6 @4xl:py-4">
            <Button type="button" variant="ghost" onClick={reset} busy={busy === "reset"} disabled={!style || !!busy || iconBusy || saved?.source === "auto"} title="Go back to the style picked from the poster" className="-ml-3.5">
              {busy !== "reset" && <RotateCcw className="size-4 @max-lg:hidden" aria-hidden />} Reset to automatic
            </Button>
            <div className="ml-auto flex items-center gap-2">
              <span className="pr-2 text-[13px] text-muted @max-4xl:hidden">Previews are free. Your cards don't change until you use the style.</span>
              <Button type="button" variant="ghost" onClick={onClose} disabled={busy === "apply"} className="compact:hidden @max-lg:hidden">
                Cancel
              </Button>
              <Button type="button" variant="primary" onClick={apply} busy={busy === "apply"} disabled={!!busy || iconBusy || !style} className="pointer-coarse:py-[11px]">
                Use for all episodes
              </Button>
            </div>
          </div>
        </div>
      </DialogContent>
    </DialogRoot>
  );
}

/** Where the lettering came from, and what the AI model said about it. */
function posterText(style: TitleStyle, attempt: { model: string; error: string } | null, ai: boolean): string {
  if (style.source === "ai") return `${style.model ?? "The AI model"} copied the lettering${style.reason ? `: “${style.reason}”` : "."}`;
  if (style.source === "user") return `You've adjusted this style by hand.${ai ? "" : " An AI model that reads images can copy the poster's lettering."}`;
  if (ai && attempt) return `${attempt.model} couldn't read the poster: ${attempt.error}`;
  return `Cards use the poster's color and a font for the genre. ${ai ? "Read the poster to copy its lettering." : "An AI model that reads images can copy its lettering."}`;
}

/** A few episodes in the style: one large and two under it, or a strip to swipe through when there's less room. */
function Previews({ preview, drawing, says }: { preview: StylePreview | null; drawing: boolean; says: string }) {
  const cards = preview?.previews ?? [];
  return (
    <div className="relative flex shrink-0 flex-col gap-3 border-b border-line pb-4 @4xl:min-w-0 @4xl:flex-1 @4xl:overflow-y-auto @4xl:border-b-0 @4xl:px-6 @4xl:py-5">
      {preview && preview.notes.length > 0 && (
        <div className="flex flex-col gap-2 px-4 @4xl:px-0">
          {preview.notes.map((n) => (
            <Banner key={n} tone="info" title={n} />
          ))}
        </div>
      )}
      <div className="relative">
        {cards.length > 0 ? (
          <div className="flex snap-x scroll-px-4 gap-4 overflow-x-auto px-4 @4xl:grid @4xl:grid-cols-2 @4xl:gap-4 @4xl:overflow-visible @4xl:px-0">
            {cards.map((p, i) => (
              <figure key={p.episode_id} className={cx("flex w-[min(82%,340px)] shrink-0 snap-start flex-col gap-2 @4xl:w-auto", i === 0 && "@4xl:col-span-2")}>
                <img src={p.url} alt="" className={cx("aspect-video w-full rounded-[10px] bg-raised object-cover transition-opacity", drawing && "opacity-60")} />
                <figcaption className="flex flex-wrap justify-between gap-x-3 text-[13px] leading-[19px] text-muted">
                  <span className="min-w-0 text-soft">
                    S{String(p.season).padStart(2, "0")}E{String(p.number ?? 0).padStart(2, "0")} · {p.title}
                  </span>
                  <span>{p.flags.map(flagText).filter(Boolean).join(" · ")}</span>
                </figcaption>
              </figure>
            ))}
          </div>
        ) : (
          drawing && <div className="mx-4 aspect-video max-w-[340px] rounded-[10px] bg-raised @4xl:mx-0 @4xl:max-w-none" />
        )}
        <div role="status" className="absolute top-3 right-7 @4xl:right-3">
          {drawing && (
            <span className="flex items-center gap-2 rounded-lg bg-label/80 px-2.5 py-1.5 text-[13px] font-medium text-on-label">
              <Spinner className="size-3.5" /> {says}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
