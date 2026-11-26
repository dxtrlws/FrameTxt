import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  aiCostText,
  api,
  ApiError,
  flagText,
  placementWhyNot,
  type ArtSample,
  type LayoutCount,
  type PlacementSettings,
  type StylePreview,
  type TextPosition,
  type TitleArt,
  type TitleStyle,
} from "../api";
import { Banner, Button, cx, Spinner } from "../ui";

export const field =
  "w-full rounded-lg border border-line bg-raised px-3 py-2 font-mono text-sm text-text outline-none placeholder:text-muted/60 focus:border-accent";

/** A separator the S/E line's picture can replace: " · ", " | ", " ▸ "… (as on the server). */
const SEPARATOR = /\s[·•▸▶›»>|/\-–—:]\s/;

export const PRESET_NAMES: Record<string, string> = {
  short: "S02 · E01",
  words: "SEASON TWO ▸ EPISODE ONE",
  episode: "EPISODE 1",
  season_episode: "SEASON 2 · EPISODE 1",
};

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-xs font-semibold text-muted">{label}</span>
      {children}
      {hint && <span className="text-[11px] text-muted/80">{hint}</span>}
    </label>
  );
}

/** One part of the hand-made style (title, shadow, S/E line, picture): closed by default, with a
 *  short summary of what's set so you can tell the parts apart without opening them. */
function Section({ title, summary, children }: { title: string; summary: string; children: ReactNode }) {
  return (
    <details className="group rounded-xl border border-line bg-raised/50">
      <summary className="flex cursor-pointer list-none items-center gap-3 px-4 py-3 select-none hover:bg-raised [&::-webkit-details-marker]:hidden">
        <span className="inline-block text-[10px] text-muted transition-transform group-open:rotate-90">▶</span>
        <span className="shrink-0 text-sm font-semibold whitespace-nowrap text-text">{title}</span>
        <span className="ml-auto min-w-0 truncate text-xs text-muted group-open:hidden" title={summary}>
          {summary}
        </span>
      </summary>
      <div className="flex flex-col gap-4 border-t border-line px-4 pt-4 pb-5">{children}</div>
    </details>
  );
}

const POSITIONS: [TextPosition, string][] = [
  ["auto", "Automatic"],
  ["bottom_left", "Bottom left"],
  ["bottom_center", "Bottom centre"],
  ["bottom_right", "Bottom right"],
  ["middle_left", "Middle left"],
  ["middle_right", "Middle right"],
];
export const POSITION_NAMES = Object.fromEntries(POSITIONS) as Record<TextPosition, string>;
// Laid out like the card: the middle spots on the top row (Automatic between them), the bottom ones below.
const GRID: TextPosition[] = ["middle_left", "auto", "middle_right", "bottom_left", "bottom_center", "bottom_right"];

/** With Automatic: who picks each card's still and spot. */
function PlacementPicker({ value, info, onChange }: {
  value: "default" | "rules" | "ai";
  info: PlacementSettings | null;
  onChange: (v: "default" | "rules" | "ai") => void;
}) {
  const whyNot = info ? placementWhyNot(info) : null;
  const def = info?.mode === "ai" ? "AI model" : "built-in rules";
  const options: { v: "default" | "rules" | "ai"; label: string; off?: boolean }[] = [
    { v: "default", label: `Use the default (${def})` },
    { v: "rules", label: "Built-in rules" },
    { v: "ai", label: info?.model ? `AI model (${info.model})` : "AI model", off: !!whyNot && value !== "ai" },
  ];
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-xs font-semibold text-muted">Who picks the spot</span>
      <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Who picks the spot">
        {options.map((o) => (
          <button
            key={o.v}
            type="button"
            role="radio"
            aria-checked={value === o.v}
            disabled={o.off}
            title={o.off ? whyNot ?? undefined : undefined}
            onClick={() => onChange(o.v)}
            className={cx(
              "rounded-lg border px-2.5 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-40",
              value === o.v ? "border-accent bg-accent/10 text-text" : "border-line text-muted hover:text-text",
            )}
          >
            {o.label}
          </button>
        ))}
      </div>
      {whyNot && value === "ai" && <span className="text-[11px] text-stale">{whyNot} Until then the rules pick, and the card says so.</span>}
    </div>
  );
}

/** Where the text goes: Automatic, or one of the spots drawn on a small card. */
export function PositionPicker({ value, onChange }: { value: TextPosition; onChange: (v: TextPosition) => void }) {
  const dot: Record<Exclude<TextPosition, "auto">, string> = {
    bottom_left: "bottom-1 left-1",
    bottom_center: "bottom-1 left-1/2 -translate-x-1/2",
    bottom_right: "bottom-1 right-1",
    middle_left: "top-1/2 left-1 -translate-y-1/4",
    middle_right: "top-1/2 right-1 -translate-y-1/4",
  };
  return (
    <div className="grid grid-cols-3 gap-2" role="radiogroup" aria-label="Where the text goes">
      {GRID.map((key) => [key, POSITION_NAMES[key]] as const).map(([key, name]) => (
        <button
          key={key}
          type="button"
          role="radio"
          aria-checked={value === key}
          onClick={() => onChange(key)}
          className={cx(
            "flex flex-col items-center gap-1.5 rounded-lg border px-2 py-2 text-xs",
            value === key ? "border-accent bg-accent/10 font-semibold text-text" : "border-line text-muted hover:bg-raised hover:text-text",
          )}
        >
          <span className="relative block aspect-video w-12 rounded-sm border border-line bg-ground">
            {key === "auto" ? (
              <span className="absolute inset-0 flex items-center justify-center text-[10px] text-muted">auto</span>
            ) : (
              <span className={cx("absolute h-1.5 w-4 rounded-[1px]", value === key ? "bg-accent" : "bg-muted", dot[key])} />
            )}
          </span>
          {name}
        </button>
      ))}
    </div>
  );
}

export const weightName = (w: number) => WEIGHTS.find(([v]) => v === w)?.[1] ?? String(w);
export const SCRIM_NAMES: Record<string, string> = {
  soft: "Soft side",
  vignette: "Soft oval",
  gradient: "Corner gradient",
  auto: "Automatic",
  none: "No shadow",
};

function Color({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <div className="flex gap-2">
      <input type="color" value={value} onChange={(e) => onChange(e.target.value.toUpperCase())} className="h-9 w-11 shrink-0 cursor-pointer rounded border border-line bg-raised" />
      <input className={field} value={value} onChange={(e) => onChange(e.target.value)} spellCheck={false} />
    </div>
  );
}

/** A font name: type any Google Fonts family, or pick from every font FrameTxt has. The list
 *  shows all of them when opened and narrows as you type. */
function FontPicker({ value, fonts, onChange }: { value: string; fonts: string[]; onChange: (v: string) => void }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const q = query.trim().toLowerCase();
  const shown = q ? fonts.filter((f) => f.toLowerCase().includes(q)) : fonts;
  const pick = (f: string) => {
    onChange(f);
    setOpen(false);
  };
  return (
    <div className="relative">
      <input
        className={cx(field, "pr-9")}
        value={value}
        spellCheck={false}
        onFocus={() => {
          setQuery("");
          setOpen(true);
        }}
        onBlur={() => setOpen(false)}
        onChange={(e) => {
          onChange(e.target.value);
          setQuery(e.target.value);
          setOpen(true);
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape" && open) {
            e.stopPropagation();
            setOpen(false);
          } else if (e.key === "Enter" && open && shown.length) {
            e.preventDefault();
            pick(shown.find((f) => f.toLowerCase() === q) ?? shown[0]);
          }
        }}
      />
      <button
        type="button"
        tabIndex={-1}
        aria-label="Show every font"
        className="absolute top-0 right-0 flex h-full w-9 items-center justify-center text-muted hover:text-text"
        onMouseDown={(e) => {
          e.preventDefault();
          setQuery("");
          setOpen((o) => !o);
        }}
      >
        ▾
      </button>
      {open && (
        <div className="absolute z-20 mt-1 max-h-64 w-full overflow-y-auto rounded-lg border border-line bg-surface py-1 shadow-xl">
          {shown.length ? (
            shown.map((f) => (
              <button
                key={f}
                type="button"
                onMouseDown={(e) => {
                  e.preventDefault();
                  pick(f);
                }}
                className={cx("block w-full px-3 py-1.5 text-left text-sm hover:bg-raised", f === value ? "text-accent" : "text-text")}
              >
                {f}
              </button>
            ))
          ) : (
            <p className="px-3 py-1.5 text-xs text-muted">Not one of yours. FrameTxt will look for it on Google Fonts.</p>
          )}
        </div>
      )}
    </div>
  );
}

export function Select<T extends string | number>({ value, options, onChange }: { value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <select className={field} value={String(value)} onChange={(e) => onChange(options.find(([v]) => String(v) === e.target.value)![0])}>
      {options.map(([v, text]) => (
        <option key={String(v)} value={String(v)}>
          {text}
        </option>
      ))}
    </select>
  );
}

export const WEIGHTS: [number, string][] = [
  [300, "Light"],
  [400, "Regular"],
  [500, "Medium"],
  [600, "Semibold"],
  [700, "Bold"],
  [800, "Extra bold"],
  [900, "Black"],
];
const CASES: [TitleStyle["title_case"], string][] = [
  ["upper", "UPPERCASE"],
  ["title", "Title Case"],
  ["as_is", "As written"],
];

/**
 * Per-show title style: let your AI model design lettering that matches the show's logo,
 * or set it by hand. Previews are free (rules placement, no AI calls); nothing changes on
 * your cards until you choose "Use for all episodes".
 */
export function TitleStyleDialog({ showId, showTitle, aiModel, onClose, onApplied }: {
  showId: number;
  showTitle: string;
  aiModel: string | null;
  onClose: () => void;
  onApplied: (message: string) => void;
}) {
  const [style, setStyle] = useState<TitleStyle | null>(null);
  const [saved, setSaved] = useState<TitleStyle | null>(null);
  const [fonts, setFonts] = useState<string[]>([]);
  const [presets, setPresets] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<StylePreview | null>(null);
  const [busy, setBusy] = useState<"" | "preview" | "design" | "apply" | "reset" | "art" | "draw">("");
  const [error, setError] = useState<string | null>(null);
  const [, setDirty] = useState(false);
  const [attempt, setAttempt] = useState<{ model: string; error: string } | null>(null);
  const [art, setArt] = useState<TitleArt | null>(null);
  const [useArt, setUseArt] = useState(false);
  const [artSample, setArtSample] = useState<ArtSample | null>(null);
  // Hand edits refresh the preview on their own, shortly after the last change.
  const [editTick, setEditTick] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [customFormat, setCustomFormat] = useState(false);
  const [placementInfo, setPlacementInfo] = useState<PlacementSettings | null>(null);
  const styleRef = useRef<TitleStyle | null>(null);
  const previewSeq = useRef(0);
  styleRef.current = style;

  useEffect(() => {
    api.get<{ style: TitleStyle; presets: Record<string, string>; last_attempt: { model: string; error: string } | null; art: TitleArt }>(`/api/shows/${showId}/style`).then(
      (r) => {
        setArt(r.art);
        setUseArt(r.art.on);
        setStyle(r.style);
        setSaved(r.style);
        setPresets(r.presets);
        setAttempt(r.last_attempt);
        runPreview(false, null); // show the current style straight away (free)
      },
      () => setError("Couldn't load this show's style."),
    );
    api.get<{ fonts: string[] }>("/api/fonts").then((r) => setFonts(r.fonts), () => undefined);
    api.get<PlacementSettings>("/api/settings/placement").then(setPlacementInfo, () => undefined);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showId]);

  const set = <K extends keyof TitleStyle>(k: K, v: TitleStyle[K]) => setMany({ [k]: v } as Partial<TitleStyle>);
  const setMany = (edits: Partial<TitleStyle>) => {
    setDirty(true);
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
      setError(e instanceof ApiError ? e.message : "That picture couldn't be added.");
    }
    setIconBusy(false);
  };

  useEffect(() => {
    if (!editTick) return;
    const timer = window.setTimeout(() => {
      if (styleRef.current) void refreshPreview(styleRef.current);
    }, 700);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editTick]);

  /** Re-render the previews with hand edits, without blocking the window. Only the newest
   * request counts, and the fields keep what you typed (the answer doesn't overwrite them). */
  const refreshPreview = async (edits: TitleStyle) => {
    const seq = ++previewSeq.current;
    setRefreshing(true);
    try {
      const r = await api.post<StylePreview>(`/api/shows/${showId}/style/preview`, { style: edits });
      if (seq !== previewSeq.current) return;
      setPreview(r);
      setError(null);
    } catch (e) {
      if (seq === previewSeq.current) setError(e instanceof ApiError ? e.message : "Preview failed.");
    }
    if (seq === previewSeq.current) setRefreshing(false);
  };

  const runPreview = async (design: boolean, edits: TitleStyle | null) => {
    const seq = ++previewSeq.current;
    setBusy(design ? "design" : "preview");
    setError(null);
    try {
      const r = await api.post<StylePreview>(`/api/shows/${showId}/style/preview`, design ? { design: true } : edits ? { style: edits } : {});
      if (seq === previewSeq.current) {
        setPreview(r);
        setStyle(r.style);
        setRefreshing(false);
      }
      if (design) {
        setDirty(true);
        setAttempt(null);
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Preview failed.");
    }
    setBusy("");
  };

  const drawSample = async () => {
    setBusy("art");
    setError(null);
    try {
      const r = await api.post<ArtSample>(`/api/shows/${showId}/style/art/sample`, {});
      setArtSample(r);
      setArt(r.art);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't draw the title art.");
    }
    setBusy("");
  };

  const drawMissing = async (all = false) => {
    setBusy("draw");
    try {
      if (savedUsesAi) {
        // These cards are laid out again too, and the show uses AI placement: say what that costs first.
        const n = await api.post<{ episodes: number }>(`/api/shows/${showId}/style/art/draw`, { all, count_only: true });
        const cost = aiCostText(n.episodes, placementInfo?.model ?? null);
        if (cost && !window.confirm(`Drawing title art lays out ${n.episodes} ${n.episodes === 1 ? "episode" : "episodes"} again. ${cost} Continue?`)) {
          setBusy("");
          return;
        }
      }
      const r = await api.post<{ queued: number }>(`/api/shows/${showId}/style/art/draw`, { all });
      onApplied(all ? `${r.queued} episodes queued to be redrawn from the sample.` : `${r.queued} episodes queued to get title art.`);
      onClose();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't queue the title art.");
      setBusy("");
    }
  };

  const artChanged = useArt !== (art?.on ?? false) || (useArt && !!art?.pending);
  const artReady = !useArt || !!art?.pending || !!art?.sample_url;

  const aiFor = (s: TitleStyle | null) => {
    const who = s?.placement ?? "default";
    return (s?.text_position ?? "auto") === "auto" && (who === "default" ? placementInfo?.mode === "ai" : who === "ai");
  };
  const picker = style?.placement ?? "default";
  const usesAi = aiFor(style);
  const savedUsesAi = aiFor(saved); // drawing title art lays out with the saved style

  const apply = async () => {
    if (!style) return;
    setBusy("apply");
    try {
      if (usesAi) {
        // Say what it costs before sending AI requests (one per card).
        const n = await api.get<LayoutCount>(`/api/shows/${showId}/layout/count?force=true`);
        const cost = aiCostText(n.episodes, n.model ?? placementInfo?.model ?? null);
        if (cost && !window.confirm(`Use for all episodes lays out ${n.episodes} ${n.episodes === 1 ? "episode" : "episodes"} of ${showTitle} again. ${cost} Continue?`)) {
          setBusy("");
          return;
        }
      }
      const r = await api.put<{ queued: { queued: number } | number | null; notes: string[] }>(`/api/shows/${showId}/style`, {
        style,
        apply: true,
        art: artChanged ? useArt : undefined,
      });
      const n = typeof r.queued === "number" ? r.queued : r.queued?.queued ?? 0;
      onApplied(
        useArt && artChanged
          ? `Title style saved. ${n} episodes queued; each gets title art drawn by ${art?.image_model}.`
          : `Title style saved. ${n} episodes queued to be laid out again.`,
      );
      onClose();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save the style.");
      setBusy("");
    }
  };

  const reset = async () => {
    setBusy("reset");
    try {
      const r = await api.del<{ style: TitleStyle }>(`/api/shows/${showId}/style`);
      setStyle(r.style);
      setSaved(r.style);
      setPreview(null);
    } catch {
      setError("Couldn't reset the style.");
    }
    setBusy("");
  };

  const matched = Object.keys(presets).find((k) => presets[k] === style?.label_format);
  const presetKey = customFormat || !matched ? "custom" : matched;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-8" onClick={onClose}>
      <div
        role="dialog"
        aria-modal
        className="flex max-h-full w-[1180px] max-w-full flex-col gap-5 overflow-auto rounded-2xl border border-line bg-surface p-7"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-6">
          <div className="flex flex-col gap-1">
            <h2 className="font-display text-2xl font-extrabold tracking-[-0.02em]">Title style · {showTitle}</h2>
            <p className="text-sm text-muted">
              Episode titles copy the lettering on the show's poster. Previews are free; your cards only change when you choose “Use for all episodes”.
            </p>
          </div>
          <button onClick={onClose} className="text-muted hover:text-text" aria-label="Close">
            ✕
          </button>
        </div>

        {error && <Banner tone="error" title={error} />}

        {!style ? (
          <div className="flex items-center gap-2 text-sm text-muted">
            <Spinner /> Loading…
          </div>
        ) : (
          <div className="grid grid-cols-[340px_1fr] gap-7">
            <div className="flex flex-col gap-4">
              <div className="flex flex-col gap-2 rounded-xl border border-line bg-raised/50 p-4">
                <p className="text-sm font-semibold">Matched to the poster</p>
                <p className="text-xs text-muted">
                  {!aiModel
                    ? "Add an AI model that can read images in Settings, and FrameTxt will copy the title lettering from each show's poster."
                    : style.source === "ai"
                      ? `${style.model ?? aiModel} copied the title lettering from the poster.`
                      : style.source === "user"
                        ? "You've adjusted this style by hand."
                        : attempt
                          ? `${attempt.model} couldn't read the poster: ${attempt.error}`
                          : "Cards use the poster colour and a font for the genre. Read the poster to copy its title lettering."}
                </p>
                {style.source === "ai" && style.reason && <p className="text-xs text-accent">“{style.reason}”</p>}
                <Button onClick={() => runPreview(true, null)} busy={busy === "design"} disabled={!!busy || !aiModel}>
                  {style.source === "ai" ? "Read the poster again" : "Read the poster now"}
                </Button>
              </div>

              <div className="flex flex-col gap-3 rounded-xl border border-line bg-raised/50 p-4">
                <p className="text-sm font-semibold">Title lettering</p>
                <div className="grid grid-cols-2 gap-1 rounded-lg border border-line p-1 text-xs">
                  {([
                    [false, "Typed in a font"],
                    [true, "Drawn like the logo"],
                  ] as const).map(([v, text]) => (
                    <button
                      key={text}
                      onClick={() => setUseArt(v)}
                      disabled={v && !art?.image_model}
                      className={cx(
                        "rounded-md px-2 py-1.5 disabled:opacity-40",
                        useArt === v ? "bg-accent font-semibold text-on-accent" : "text-muted hover:text-text",
                      )}
                    >
                      {text}
                    </button>
                  ))}
                </div>
                {!art?.image_model ? (
                  <p className="text-xs text-muted">Add an image model in Settings to draw each title in the style of the show's logo.</p>
                ) : useArt ? (
                  <>
                    <p className="text-xs text-muted">
                      {art.image_model} draws each episode title, and its season and episode line, to match the logo on the show poster. Each episode costs one image
                      request (two if the spelling needs a second try).
                    </p>
                    {art.local && art.description && (
                      <p className="text-xs text-muted">
                        Logo described as: <span className="text-text">“{art.description}”</span>
                      </p>
                    )}
                    {(art.pending?.url || art.sample_url) && (
                      <div className="rounded-lg bg-[repeating-conic-gradient(#2a2a2a_0_25%,#1c1c1c_0_50%)] bg-[length:16px_16px] p-3">
                        <img src={art.pending?.url ?? art.sample_url ?? ""} alt="Title art sample" className="mx-auto max-h-28 object-contain" />
                      </div>
                    )}
                    {artSample && artSample.flags.length > 0 && (
                      <p className="text-xs text-stale">{artSample.flags.map(flagText).join(" · ")}</p>
                    )}
                    <Button onClick={drawSample} busy={busy === "art"} disabled={!!busy}>
                      {art.pending || art.sample_url ? "Draw a new sample" : "Draw a sample"}
                    </Button>
                    {art.on && art.missing > 0 && !art.pending && (
                      <Button onClick={() => drawMissing()} busy={busy === "draw"} disabled={!!busy}>
                        Draw title art for {art.missing} episodes
                      </Button>
                    )}
                    {art.on && art.sample_url && !art.pending && (
                      <Button
                        variant="ghost"
                        onClick={() => drawMissing(true)}
                        busy={busy === "draw"}
                        disabled={!!busy}
                        title="Draw every episode again from the approved sample (one image request each)"
                      >
                        Redraw every episode from this sample
                      </Button>
                    )}
                  </>
                ) : (
                  <p className="text-xs text-muted">Titles are typed in the font below. Switch to “Drawn like the logo” to try title art.</p>
                )}
              </div>

              <div className="flex flex-col gap-2">
                <p className="text-xs font-semibold tracking-wider text-muted uppercase">Adjust by hand</p>
              <Section title="Where the text goes" summary={`${POSITION_NAMES[style.text_position ?? "auto"]}${usesAi ? " · AI model" : ""}`}>
                <PositionPicker value={style.text_position ?? "auto"} onChange={(v) => set("text_position", v)} />
                {(style.text_position ?? "auto") === "auto" && (
                  <PlacementPicker
                    value={picker}
                    info={placementInfo}
                    onChange={(v) => set("placement", v)}
                  />
                )}
                <span className="text-[11px] text-muted/80">
                  {(style.text_position ?? "auto") !== "auto"
                    ? "Every episode puts the text here. If a face is in the way on an episode's still, a new still is pulled from TMDB or Plex; if none has room, the rules pick another spot and the card says so."
                    : usesAi
                      ? "For each episode, the AI model picks the best still and spot among the ones the rules allow: one request per card, only when cards are laid out. Previews here show the rules' pick and are free."
                      : "The rules pick the clearest spot on each episode."}
                </span>
              </Section>
              <Section
                title="Title"
                summary={`${style.title_font} · ${weightName(style.title_weight)} · ${style.title_color} · ${Math.round(style.title_scale * 100)}%`}
              >
              <Field label="Font" hint="Pick one, or type any Google Fonts family (e.g. Permanent Marker); it's downloaded when you preview.">
                <FontPicker value={style.title_font} fonts={fonts} onChange={(v) => set("title_font", v)} />
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="Weight">
                  <Select value={style.title_weight} options={WEIGHTS} onChange={(v) => set("title_weight", v)} />
                </Field>
                <Field label="Case">
                  <Select value={style.title_case} options={CASES} onChange={(v) => set("title_case", v)} />
                </Field>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <Field label="Colour">
                  <Color value={style.title_color} onChange={(v) => set("title_color", v)} />
                </Field>
                <Field label={`Letter spacing ${style.title_tracking.toFixed(2)}`}>
                  <input type="range" min={-0.02} max={0.3} step={0.01} value={style.title_tracking} onChange={(e) => set("title_tracking", Number(e.target.value))} className="accent-[var(--color-accent)]" />
                </Field>
              </div>
              <Field label={`Text size ${Math.round(style.title_scale * 1000) / 10}% of the height`}>
                <input type="range" min={0.08} max={0.22} step={0.005} value={style.title_scale} onChange={(e) => set("title_scale", Number(e.target.value))} className="accent-[var(--color-accent)]" />
              </Field>
              <Field
                label={`Widest title ${Math.round((style.max_width ?? 0.5) * 100)}% of the width`}
                hint="Titles use 40% of the width. A long title may spread up to this wide before it gets smaller."
              >
                <input
                  type="range"
                  min={0.3}
                  max={0.8}
                  step={0.01}
                  value={style.max_width ?? 0.5}
                  onChange={(e) => set("max_width", Number(e.target.value))}
                  className="accent-[var(--color-accent)]"
                />
              </Field>
              <Field label="Effect">
                <Select
                  value={style.effect}
                  options={[
                    ["auto", "Automatic (soft shadow when needed)"],
                    ["shadow", "Drop shadow"],
                    ["glow", "Glow"],
                    ["outline", "Outline"],
                    ["none", "None"],
                  ]}
                  onChange={(v) => set("effect", v)}
                />
              </Field>
              {(style.effect === "glow" || style.effect === "outline" || style.effect === "shadow") && (
                <Field label="Effect colour">
                  <Color value={style.effect_color} onChange={(v) => set("effect_color", v)} />
                </Field>
              )}

              </Section>
              <Section
                title="Shadow behind the text"
                summary={
                  style.scrim_style === "none"
                    ? SCRIM_NAMES.none
                    : `${SCRIM_NAMES[style.scrim_style ?? "soft"] ?? "Soft side"} · ${style.scrim_strength == null ? "automatic" : `${Math.round(style.scrim_strength * 100)}%`}`
                }
              >
              <Field label="Type">
                <Select
                  value={style.scrim_style ?? "soft"}
                  options={[
                    ["soft", "Soft side"],
                    ["vignette", "Soft oval"],
                    ["gradient", "Corner gradient"],
                    ["auto", "Automatic (oval, or a corner gradient on bright stills)"],
                    ["none", "None"],
                  ]}
                  onChange={(v) => set("scrim_style", v)}
                />
              </Field>
              {style.scrim_style !== "none" && (
                <div className="flex flex-col gap-1.5">
                  <span className="text-xs font-semibold text-muted">
                    Strength {style.scrim_strength == null ? "· automatic" : `${Math.round(style.scrim_strength * 100)}%`}
                  </span>
                  <div className="flex items-center gap-3">
                    <input
                      type="range"
                      min={0.1}
                      max={0.9}
                      step={0.01}
                      value={style.scrim_strength ?? 0.6}
                      onChange={(e) => set("scrim_strength", Number(e.target.value))}
                      className={cx("flex-1 accent-[var(--color-accent)]", style.scrim_strength == null && "opacity-50")}
                    />
                    <label className="flex items-center gap-1.5 text-xs text-muted">
                      <input
                        type="checkbox"
                        checked={style.scrim_strength == null}
                        onChange={(e) => set("scrim_strength", e.target.checked ? null : 0.6)}
                        className="accent-[var(--color-accent)]"
                      />
                      Automatic
                    </label>
                  </div>
                  <span className="text-[11px] text-muted/80">Automatic uses just enough shadow to make the text easy to read.</span>
                </div>
              )}

              </Section>
              <Section
                title="Season and episode line"
                summary={`${presetKey === "custom" ? style.label_format : PRESET_NAMES[presetKey] ?? style.label_format} · ${style.label_font} · ${Math.round((style.label_scale ?? 0.045) * 1000) / 10}%`}
              >
              <Field label="Format">
                <Select
                  value={presetKey}
                  options={[...Object.keys(presets).map((k) => [k, PRESET_NAMES[k] ?? presets[k]] as [string, string]), ["custom", "Custom…"]]}
                  onChange={(k) => {
                    setCustomFormat(k === "custom");
                    if (k !== "custom") set("label_format", presets[k]);
                  }}
                />
              </Field>
              {presetKey === "custom" && (
                <Field label="Your format" hint="Type the line, with {season} {season2} {season_word} {episode} {episode2} {episode_word} where the numbers go, e.g. Season {season} | Ep. {episode}">
                  <input className={field} value={style.label_format} onChange={(e) => set("label_format", e.target.value)} spellCheck={false} />
                </Field>
              )}
              <Field label="Font">
                <FontPicker value={style.label_font} fonts={fonts} onChange={(v) => set("label_font", v)} />
              </Field>
              <Field label={`Text size ${Math.round((style.label_scale ?? 0.045) * 1000) / 10}% of the height`}>
                <input
                  type="range"
                  min={0.025}
                  max={0.08}
                  step={0.0025}
                  value={style.label_scale ?? 0.045}
                  onChange={(e) => set("label_scale", Number(e.target.value))}
                  className="accent-[var(--color-accent)]"
                />
              </Field>
              <Field label="Weight">
                <Select value={style.label_weight} options={WEIGHTS} onChange={(v) => set("label_weight", v)} />
              </Field>
              <Field
                label="Bold"
                hint={style.label_bold !== "none" && style.label_weight >= 800 ? "The line is already heavy, so the rest of it is drawn lighter to make the number stand out." : undefined}
              >
                <Select
                  value={style.label_bold ?? "none"}
                  options={[
                    ["none", "Nothing (same weight)"],
                    ["season", "The season number"],
                    ["episode", "The episode number"],
                  ]}
                  onChange={(v) => set("label_bold", v)}
                />
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="Colour">
                  <Color value={style.label_color} onChange={(v) => set("label_color", v)} />
                </Field>
                <Field label="Position">
                  <Select
                    value={style.label_position}
                    options={[
                      ["above", "Above the title"],
                      ["below", "Below the title"],
                    ]}
                    onChange={(v) => set("label_position", v)}
                  />
                </Field>
              </div>
              </Section>
              <Section title="Picture between the numbers" summary={style.label_icon ? "Added" : "None"}>
              <Field
                label="Picture"
                hint={
                  style.label_icon && !SEPARATOR.test(style.label_format)
                    ? "Your format has no separator (·, |, ▸…), so the picture isn't shown. Put one where it should go."
                    : "Drawn where the separator (·, |, ▸…) is, about as tall as the capitals. A PNG with a transparent background works best."
                }
              >
                <div className="flex items-center gap-2">
                  {style.label_icon ? (
                    <img src={`/api/label-icons/${style.label_icon}`} alt="" className="h-9 max-w-24 rounded-md border border-line bg-raised object-contain p-1.5" />
                  ) : null}
                  <Button onClick={() => iconInput.current?.click()} busy={iconBusy}>
                    {style.label_icon ? "Change" : "Add a picture"}
                  </Button>
                  {style.label_icon ? <Button onClick={() => set("label_icon", null)}>Remove</Button> : null}
                  <input
                    ref={iconInput}
                    type="file"
                    accept="image/png,image/webp,image/gif,image/jpeg,.png,.webp"
                    className="hidden"
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      e.target.value = "";
                      if (file) void uploadIcon(file);
                    }}
                  />
                </div>
              </Field>
              {style.label_icon ? (
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Picture colour">
                    <Select
                      value={style.label_icon_tint === false ? "own" : "text"}
                      options={[
                        ["text", "Same as the text"],
                        ["own", "Its own colours"],
                      ]}
                      onChange={(v) => set("label_icon_tint", v === "text")}
                    />
                  </Field>
                  <Field label={`Picture size ${Math.round((style.label_icon_size ?? 1) * 100)}%`}>
                    <input
                      type="range"
                      min={0.5}
                      max={2}
                      step={0.05}
                      value={style.label_icon_size ?? 1}
                      onChange={(e) => set("label_icon_size", Number(e.target.value))}
                      className="accent-[var(--color-accent)]"
                    />
                  </Field>
                </div>
              ) : null}
              </Section>
              </div>
            </div>

            <div className="flex flex-col gap-4">
              <div className="flex items-center justify-between gap-3">
                <p className="text-sm text-muted">
                  {busy === "design"
                    ? "Reading the poster…"
                    : "How it looks on a few episodes. It updates as you adjust the style (free, nothing changes on your cards yet)."}
                </p>
                {refreshing && (
                  <span className="flex shrink-0 items-center gap-2 text-xs text-muted">
                    <Spinner /> Updating…
                  </span>
                )}
              </div>
              {preview?.notes.map((n) => <Banner key={n} tone="info" title={n} />)}
              {busy === "art" && (
                <div className="flex aspect-video items-center justify-center gap-2 rounded-lg bg-raised text-sm text-muted">
                  <Spinner /> Drawing the title art… this can take a minute.
                </div>
              )}
              {useArt && artSample?.preview && busy !== "art" && (
                <figure className="flex flex-col gap-1.5">
                  <img src={artSample.preview.url} alt="" className="aspect-video w-full rounded-lg bg-raised object-cover" />
                  <figcaption className="flex justify-between text-xs text-muted">
                    <span>
                      Title art sample · S{String(artSample.preview.season).padStart(2, "0")}E{String(artSample.preview.number ?? 0).padStart(2, "0")} ·{" "}
                      {artSample.preview.title}
                    </span>
                    <span>{artSample.checked ? "Spelling checked" : "Spelling not checked (no AI model)"}</span>
                  </figcaption>
                </figure>
              )}
              <div className="grid grid-cols-2 gap-4">
                {(busy === "preview" || busy === "design") && !preview?.previews.length && (
                  <div className="col-span-2 flex aspect-video items-center justify-center gap-2 rounded-lg bg-raised text-sm text-muted">
                    <Spinner /> {busy === "design" ? "Reading the poster…" : "Rendering…"}
                  </div>
                )}
                {preview?.previews.map((p, i) => (
                  <figure key={p.url} className={cx("flex flex-col gap-1.5", i === 0 && "col-span-2", (busy || refreshing) && "opacity-60")}>
                    <img src={p.url} alt="" className="aspect-video w-full rounded-lg bg-raised object-cover" />
                    <figcaption className="flex justify-between text-xs text-muted">
                      <span>
                        S{String(p.season).padStart(2, "0")}E{String(p.number ?? 0).padStart(2, "0")} · {p.title}
                      </span>
                      <span>{p.flags.map(flagText).filter(Boolean).join(" · ")}</span>
                    </figcaption>
                  </figure>
                ))}
              </div>
            </div>
          </div>
        )}

        <div className="flex items-center justify-between gap-3 border-t border-line pt-5">
          <Button onClick={reset} busy={busy === "reset"} disabled={!!busy || saved?.source === "auto"} title="Go back to the style picked from the poster">
            Reset to automatic
          </Button>
          <div className="flex gap-2.5">
            <Button onClick={onClose}>Cancel</Button>
            <Button
              variant="primary"
              onClick={apply}
              busy={busy === "apply"}
              disabled={!!busy || !style || !artReady}
              title={!artReady ? "Draw a sample first" : undefined}
            >
              {useArt && artChanged ? "Use for all episodes (draws title art)" : "Use for all episodes"}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
