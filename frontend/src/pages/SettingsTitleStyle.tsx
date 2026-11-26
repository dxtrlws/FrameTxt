// Settings → Default title style: the title style a new show starts with (where the text goes,
// sizes, the shadow, the S/E line), with a sample card drawn by the browser renderer. The sample is
// laid out by the built-in rules on the server: no AI request.

import { useEffect, useRef, useState } from "react";
import { api, ApiError, flagText, type StyleDefaults, type StyleDefaultsInfo, type StyleDefaultsSample } from "../api";
import { CardStage, type StageSources } from "../card/CardStage";
import type { CardDoc } from "../card/doc";
import { loadDocFonts } from "../card/render";
import { fontBook, loadImage } from "../card/sources";
import { Button, cx, Spinner } from "../ui";
import { Card } from "./Settings";
import { Field, field, PositionPicker, PRESET_NAMES, SCRIM_NAMES, Select, WEIGHTS } from "./TitleStyle";

const pct = (v: number) => `${Math.round(v * 1000) / 10}%`;
const same = (a: StyleDefaults, b: StyleDefaults) => (Object.keys(a) as (keyof StyleDefaults)[]).every((k) => a[k] === b[k]);

export function DefaultTitleStyle() {
  const [info, setInfo] = useState<StyleDefaultsInfo | null>(null);
  const [values, setValues] = useState<StyleDefaults | null>(null);
  const [customFormat, setCustomFormat] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"" | "save" | "reset">("");
  const [savedNote, setSavedNote] = useState(false);

  const [title, setTitle] = useState("");
  const [picture, setPicture] = useState(0); // 0: the made-up picture; then your latest stills
  const [sample, setSample] = useState<{ doc: CardDoc; sources: StageSources; flags: string[] } | null>(null);
  const [drawing, setDrawing] = useState(false);
  const [sampleError, setSampleError] = useState<string | null>(null);
  const ask = useRef(0);

  const loaded = (r: StyleDefaultsInfo) => {
    setInfo(r);
    setValues(r.defaults);
    setCustomFormat(!Object.values(r.presets).includes(r.defaults.label_format));
  };

  useEffect(() => {
    api.get<StyleDefaultsInfo>("/api/settings/title-style").then(
      (r) => {
        loaded(r);
        setTitle(r.sample_title);
      },
      () => setError("Couldn't load the default title style."),
    );
  }, []);

  // Redraw the sample card a moment after the last change.
  const stillId = picture > 0 ? (info?.stills[picture - 1] ?? null) : null;
  useEffect(() => {
    if (!values) return;
    const n = ++ask.current;
    setDrawing(true);
    const t = window.setTimeout(async () => {
      try {
        const res = await api.post<StyleDefaultsSample>("/api/settings/title-style/sample", { defaults: values, title, still_id: stillId });
        const fonts = await fontBook(res.doc.layers.map((l) => (l.type === "text" ? l.font : undefined)));
        await loadDocFonts(res.doc, fonts);
        const background = await loadImage(res.background);
        if (n !== ask.current) return;
        setSample({ doc: res.doc, sources: { fonts, background, art: null, icon: null }, flags: res.flags });
        setSampleError(null);
      } catch (e) {
        if (n === ask.current) setSampleError(e instanceof ApiError ? e.message : "Couldn't draw the sample card.");
      } finally {
        if (n === ask.current) setDrawing(false);
      }
    }, 250);
    return () => window.clearTimeout(t);
  }, [values, title, stillId]);

  if (!info || !values) return <Card>{error ? <span className="text-xs text-failed">{error}</span> : <Spinner className="text-muted" />}</Card>;

  const set = <K extends keyof StyleDefaults>(k: K, v: StyleDefaults[K]) => {
    setSavedNote(false);
    setValues({ ...values, [k]: v });
  };
  const dirty = !same(values, info.defaults);
  const builtIn = same(values, info.builtin);
  const presets = info.presets;
  const matched = Object.keys(presets).find((k) => presets[k] === values.label_format);
  const presetKey = customFormat || !matched ? "custom" : matched;
  const pictures = 1 + info.stills.length;

  const save = async () => {
    setBusy("save");
    setError(null);
    try {
      loaded(await api.put<StyleDefaultsInfo>("/api/settings/title-style", { defaults: values }));
      setSavedNote(true);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save.");
    }
    setBusy("");
  };
  const reset = async () => {
    setBusy("reset");
    setError(null);
    try {
      loaded(await api.del<StyleDefaultsInfo>("/api/settings/title-style"));
      setSavedNote(true);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't reset.");
    }
    setBusy("");
  };

  return (
    <>
      <Card label="Sample card">
        <div className="relative">
          {sample ? (
            <CardStage doc={sample.doc} sources={sample.sources} editable={false} />
          ) : (
            <div className="flex aspect-video w-full items-center justify-center rounded-lg bg-raised text-sm text-muted">
              {sampleError ?? "Drawing the sample…"}
            </div>
          )}
          {drawing && sample && <Spinner className="absolute top-3 right-3 text-text" />}
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex min-w-[220px] flex-1 flex-col gap-1.5">
            <span className="text-xs font-semibold text-muted">Sample title</span>
            <input className={field} value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} spellCheck={false} />
          </label>
          <Button onClick={() => setPicture((picture + 1) % pictures)} disabled={pictures < 2} title={pictures < 2 ? "Lay out a card first to try your own stills" : undefined}>
            {picture === 0 ? "Try one of your stills" : picture + 1 < pictures ? "Another still" : "Back to the sample picture"}
          </Button>
        </div>
        <span className="text-[11px] text-muted/80">
          {picture === 0 ? "A made-up picture." : "One of your latest stills."} The title font and colour here are the built-in ones; each
          show's come from its poster. Drawing the sample is free: no AI request.
          {sample && sample.flags.length > 0 && <> {sample.flags.map(flagText).join(" · ")}.</>}
          {sampleError && sample && <span className="text-failed"> {sampleError}</span>}
        </span>
      </Card>

      <Card label="Where the text goes">
        <PositionPicker value={values.text_position} onChange={(v) => set("text_position", v)} />
        <span className="text-[11px] text-muted/80">
          {values.text_position === "auto"
            ? "The rules pick the clearest spot on each episode."
            : "Every episode puts the text here, unless a face is in the way and no other still has room."}
        </span>
      </Card>

      <Card label="Title">
        <Field label={`Text size ${pct(values.title_scale)} of the height`}>
          <input type="range" min={0.08} max={0.22} step={0.005} value={values.title_scale} onChange={(e) => set("title_scale", Number(e.target.value))} className="accent-[var(--color-accent)]" />
        </Field>
        <Field
          label={`Widest title ${Math.round(values.max_width * 100)}% of the width`}
          hint="Titles use 40% of the width. A long title may spread up to this wide before it gets smaller."
        >
          <input type="range" min={0.3} max={0.8} step={0.01} value={values.max_width} onChange={(e) => set("max_width", Number(e.target.value))} className="accent-[var(--color-accent)]" />
        </Field>
      </Card>

      <Card label="Shadow behind the text">
        <Field label="Type">
          <Select
            value={values.scrim_style}
            options={[
              ["soft", SCRIM_NAMES.soft],
              ["vignette", SCRIM_NAMES.vignette],
              ["gradient", SCRIM_NAMES.gradient],
              ["auto", "Automatic (oval, or a corner gradient on bright stills)"],
              ["none", "None"],
            ]}
            onChange={(v) => set("scrim_style", v)}
          />
        </Field>
        {values.scrim_style !== "none" && (
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-semibold text-muted">
              Strength {values.scrim_strength == null ? "· automatic" : `${Math.round(values.scrim_strength * 100)}%`}
            </span>
            <div className="flex items-center gap-3">
              <input
                type="range"
                min={0.1}
                max={0.9}
                step={0.01}
                value={values.scrim_strength ?? 0.6}
                onChange={(e) => set("scrim_strength", Number(e.target.value))}
                className={cx("flex-1 accent-[var(--color-accent)]", values.scrim_strength == null && "opacity-50")}
              />
              <label className="flex items-center gap-1.5 text-xs text-muted">
                <input
                  type="checkbox"
                  checked={values.scrim_strength == null}
                  onChange={(e) => set("scrim_strength", e.target.checked ? null : 0.6)}
                  className="accent-[var(--color-accent)]"
                />
                Automatic
              </label>
            </div>
            <span className="text-[11px] text-muted/80">Automatic uses just enough shadow to make the text easy to read.</span>
          </div>
        )}
      </Card>

      <Card label="Season and episode line">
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
            <input className={field} value={values.label_format} maxLength={60} onChange={(e) => set("label_format", e.target.value)} spellCheck={false} />
          </Field>
        )}
        <Field label={`Text size ${pct(values.label_scale)} of the height`}>
          <input type="range" min={0.025} max={0.08} step={0.0025} value={values.label_scale} onChange={(e) => set("label_scale", Number(e.target.value))} className="accent-[var(--color-accent)]" />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Weight">
            <Select value={values.label_weight} options={WEIGHTS} onChange={(v) => set("label_weight", v)} />
          </Field>
          <Field label="Bold">
            <Select
              value={values.label_bold}
              options={[
                ["none", "Nothing (same weight)"],
                ["season", "The season number"],
                ["episode", "The episode number"],
              ]}
              onChange={(v) => set("label_bold", v)}
            />
          </Field>
        </div>
      </Card>

      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" onClick={save} busy={busy === "save"} disabled={!dirty || !values.label_format.trim()}>
            Save defaults
          </Button>
          <Button variant="ghost" onClick={() => loaded(info)} disabled={!dirty || !!busy}>
            Undo changes
          </Button>
          <Button variant="ghost" onClick={reset} busy={busy === "reset"} disabled={builtIn && info.changed.length === 0}>
            Back to the built-in style
          </Button>
          {savedNote && !dirty && <span className="text-xs text-approved">✓ Saved</span>}
          {error && <span className="text-xs text-failed">{error}</span>}
        </div>
        <p className="text-xs text-muted">
          A show without a title style of its own uses these. Shows you've styled in Title style keep their own, and so do
          episodes you've changed by hand. Saving doesn't change any cards: a show picks the defaults up the next time its
          cards are laid out.
        </p>
      </div>
    </>
  );
}
