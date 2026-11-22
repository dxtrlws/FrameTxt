import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, flagText, type ArtSample, type StylePreview, type TitleArt, type TitleStyle } from "../api";
import { Banner, Button, cx, Spinner } from "../ui";

const field =
  "w-full rounded-lg border border-line bg-raised px-3 py-2 font-mono text-sm text-text outline-none placeholder:text-muted/60 focus:border-accent";

const PRESET_NAMES: Record<string, string> = {
  short: "S02 · E01",
  words: "SEASON TWO ▸ EPISODE ONE",
  episode: "EPISODE 1",
  season_episode: "SEASON 2 · EPISODE 1",
};

function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-xs font-semibold text-muted">{label}</span>
      {children}
      {hint && <span className="text-[11px] text-muted/80">{hint}</span>}
    </label>
  );
}

function Color({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <div className="flex gap-2">
      <input type="color" value={value} onChange={(e) => onChange(e.target.value.toUpperCase())} className="h-9 w-11 shrink-0 cursor-pointer rounded border border-line bg-raised" />
      <input className={field} value={value} onChange={(e) => onChange(e.target.value)} spellCheck={false} />
    </div>
  );
}

function Select<T extends string | number>({ value, options, onChange }: { value: T; options: [T, string][]; onChange: (v: T) => void }) {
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

const WEIGHTS: [number, string][] = [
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
  const [dirty, setDirty] = useState(false);
  const [attempt, setAttempt] = useState<{ model: string; error: string } | null>(null);
  const [art, setArt] = useState<TitleArt | null>(null);
  const [useArt, setUseArt] = useState(false);
  const [artSample, setArtSample] = useState<ArtSample | null>(null);
  // Hand edits refresh the preview on their own, shortly after the last change.
  const [editTick, setEditTick] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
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
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showId]);

  const set = <K extends keyof TitleStyle>(k: K, v: TitleStyle[K]) => {
    setDirty(true);
    setStyle((s) => (s ? { ...s, [k]: v, source: "user" } : s));
    setEditTick((t) => t + 1);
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

  const apply = async () => {
    if (!style) return;
    setBusy("apply");
    try {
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

  const presetKey = Object.keys(presets).find((k) => presets[k] === style?.label_format) ?? "custom";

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

              <details className="group flex flex-col gap-4" open={dirty && style.source === "user"}>
                <summary className="cursor-pointer text-sm text-muted select-none hover:text-text">Adjust by hand</summary>
                <div className="mt-4 flex flex-col gap-4">
              <p className="text-xs font-semibold tracking-wider text-muted uppercase">Title</p>
              <Field label="Font" hint="Any Google Fonts family, e.g. Permanent Marker. It's downloaded when you preview.">
                <input className={field} list="ft-fonts" value={style.title_font} onChange={(e) => set("title_font", e.target.value)} spellCheck={false} />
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
              <Field label={`Size ${Math.round(style.title_scale * 100)}% of the height`}>
                <input type="range" min={0.1} max={0.17} step={0.005} value={style.title_scale} onChange={(e) => set("title_scale", Number(e.target.value))} className="accent-[var(--color-accent)]" />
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

              <p className="mt-2 text-xs font-semibold tracking-wider text-muted uppercase">Season and episode line</p>
              <Field label="Format">
                <Select
                  value={presetKey}
                  options={[...Object.keys(presets).map((k) => [k, PRESET_NAMES[k] ?? presets[k]] as [string, string]), ["custom", "Custom…"]]}
                  onChange={(k) => k !== "custom" && set("label_format", presets[k])}
                />
              </Field>
              {presetKey === "custom" && (
                <Field label="Custom format" hint="{season} {season2} {season_word} {episode} {episode2} {episode_word}">
                  <input className={field} value={style.label_format} onChange={(e) => set("label_format", e.target.value)} spellCheck={false} />
                </Field>
              )}
              <Field label="Font">
                <input className={field} list="ft-fonts" value={style.label_font} onChange={(e) => set("label_font", e.target.value)} spellCheck={false} />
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
              <datalist id="ft-fonts">
                {fonts.map((f) => (
                  <option key={f} value={f} />
                ))}
              </datalist>
                </div>
              </details>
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
