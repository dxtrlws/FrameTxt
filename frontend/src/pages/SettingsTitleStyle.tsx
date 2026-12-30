// Settings → Title style and fonts, as two tabs: the title style a new show starts with (where the text goes, sizes, the
// shadow, the S/E line), with a sample card drawn by the browser renderer, and the font library (Fonts.tsx, at
// /settings/title-style/fonts). The sample is laid out by the built-in rules on the server: no AI request.

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { aiCostText, api, ApiError, flagText, type Status, type StyleDefaults, type StyleDefaultsCards, type StyleDefaultsInfo, type StyleDefaultsSample, type StyleDefaultsSaved } from "../api";
import { CardStage, type StageSources } from "../card/CardStage";
import type { CardDoc } from "../card/doc";
import { loadDocFonts } from "../card/render";
import { fontBook, loadImage } from "../card/sources";
import { Select } from "../components/ui/select";
import { Slider } from "../components/ui/slider";
import { confirm } from "../confirm";
import { leaveTo, useAskBeforeLeaving, usePath } from "../router";
import { server } from "../server";
import { Banner, Button, cx, Dialog, Spinner, TabHeader, Toggle } from "../ui";
import { Fonts } from "./Fonts";
import { Block, Dot, input, monoInput, Section, Choices } from "./SettingsParts";
import { GRID, POSITION_NAMES, PRESET_NAMES, SCRIM_NAMES, WEIGHTS } from "./TitleStyle";

type Tab = "style" | "fonts";

export function TitleStyleAndFonts({ status }: { status: Status | null }) {
  const [corner, setCorner] = useState<HTMLElement | null>(null);
  const tab: Tab = usePath().split("/")[3] === "fonts" ? "fonts" : "style";
  return (
    <>
      <TabHeader<Tab>
        title="Title style and fonts"
        tab={tab}
        tabs={[
          { value: "style", label: "Default style" },
          { value: "fonts", label: "Fonts" },
        ]}
        onTab={(to) => void leaveTo(to === "fonts" ? "/settings/title-style/fonts" : "/settings/title-style")}
        setCorner={setCorner}
      >
        {tab === "fonts"
          ? "The title fonts FrameTxt can use. A show's font is chosen in its Title style, and is the same on every episode."
          : "What a new show's title style starts with, so there's less to change per show."}
      </TabHeader>
      {tab === "fonts" ? <Fonts corner={corner} /> : <DefaultStyle faces={status?.capabilities.face_detection ?? null} />}
    </>
  );
}

/** A setting's name with its control on the right. */
function Line({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Block className="flex items-center justify-between gap-4">
      <span className="text-sm text-soft">{label}</span>
      {children}
    </Block>
  );
}

/** A setting's name and what it's at, with a slider under it. */
function Slide({ label, shown, hint, ...slider }: { label: string; shown: string; hint?: string; name: string; value: number; min: number; max: number; step: number; onChange: (v: number) => void }) {
  const { name, ...rest } = slider;
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-baseline justify-between gap-4">
        <span className="text-sm text-soft">{label}</span>
        <span className="font-mono text-xs">{shown}</span>
      </div>
      <Slider label={name} className="w-full" {...rest} />
      {hint && <span className="text-xs leading-[18px] text-muted">{hint}</span>}
    </div>
  );
}

const API = "/api/settings/title-style";
const plural = (n: number, one: string) => `${n.toLocaleString()} ${one}${n === 1 ? "" : "s"}`;
const pct = (v: number) => `${Math.round(v * 1000) / 10}%`;
const same = (a: StyleDefaults, b: StyleDefaults) => (Object.keys(a) as (keyof StyleDefaults)[]).every((k) => a[k] === b[k]);

function DefaultStyle({ faces }: { faces: boolean | null }) {
  const id = useId();
  const [info, setInfo] = useState<StyleDefaultsInfo | null>(null);
  const [values, setValues] = useState<StyleDefaults | null>(null);
  const [customFormat, setCustomFormat] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"" | "save" | "reset">("");
  const [savedNote, setSavedNote] = useState("");
  const [asking, setAsking] = useState<{ next: StyleDefaults | null; cards: StyleDefaultsCards } | null>(null);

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

  const dirty = !!info && !!values && !same(values, info.defaults);
  useAskBeforeLeaving(dirty ? () => confirm({ title: "Leave without saving?", text: "You have changes that aren't saved.", action: "Leave without saving", danger: true }) : null);

  if (!info || !values) return error ? <Banner tone="error" title={error} /> : <Spinner className="text-muted" />;

  const set = <K extends keyof StyleDefaults>(k: K, v: StyleDefaults[K]) => {
    setSavedNote("");
    setValues({ ...values, [k]: v });
  };
  const builtIn = same(values, info.builtin);
  const presets = info.presets;
  const matched = Object.keys(presets).find((k) => presets[k] === values.label_format);
  const presetKey = customFormat || !matched ? "custom" : matched;
  const pictures = 1 + info.stills.length;

  /** Saves the defaults (null: back to the built-in ones), after asking when cards already made follow them. */
  const save = async (next: StyleDefaults | null, redo?: boolean) => {
    setBusy(next ? "save" : "reset");
    setError(null);
    try {
      if (redo === undefined) {
        const cards = await api.post<StyleDefaultsCards>(`${API}/cards`, { defaults: next ?? {} });
        if (cards.cards > 0) {
          setAsking({ next, cards });
          setBusy("");
          return;
        }
      }
      const r = next
        ? await api.put<StyleDefaultsSaved>(API, { defaults: next, redo: !!redo })
        : await api.del<StyleDefaultsSaved>(`${API}?redo=${!!redo}`);
      loaded(r);
      setSavedNote(r.queued > 0 ? `✓ Saved. Laying out ${plural(r.queued, "card")} again.` : "✓ Saved");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save.");
    }
    setAsking(null);
    setBusy("");
  };

  const selects = "w-[180px] max-w-[60%]";
  return (
    // Beside each other when there's room, with the sample staying in view; otherwise the sample, the settings, and Save under them.
    <div className="flex flex-col gap-4 @3xl:grid @3xl:grid-cols-[minmax(0,452fr)_minmax(0,388fr)] @3xl:items-start @3xl:gap-6">
      <div className="contents @3xl:sticky @3xl:top-8 @3xl:flex @3xl:flex-col @3xl:gap-5">
        <div className="flex flex-col gap-3">
          <div className="relative overflow-hidden rounded-xl">
            {sample ? (
              <CardStage doc={sample.doc} sources={sample.sources} editable={false} />
            ) : (
              <div className="flex aspect-video w-full items-center justify-center bg-raised p-4 text-center text-sm text-muted">{sampleError ?? "Drawing the sample…"}</div>
            )}
            {drawing && sample && <Spinner className="absolute top-3 right-3 text-text" />}
          </div>
          <div className="flex flex-wrap gap-2">
            <input aria-label="Sample title" className={cx(input, "flex-1 basis-40")} value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} spellCheck={false} />
            <Button type="button" onClick={() => setPicture((picture + 1) % pictures)} disabled={pictures < 2} title={pictures < 2 ? "Lay out a card first to try your own stills" : undefined}>
              {picture === 0 ? "Try one of your stills" : picture + 1 < pictures ? "Another still" : "Back to the sample picture"}
            </Button>
          </div>
          <p className="text-[13px] leading-[19px] text-muted">
            {picture === 0 ? "A made-up picture." : "One of your latest stills."} The title font and color come from each show's poster; the ones here are only a sample. Drawing it is
            free: no AI request.
            {sample && sample.flags.length > 0 && <> {sample.flags.map(flagText).join(" · ")}.</>}
            {sampleError && sample && <span className="text-failed"> {sampleError}</span>}
          </p>
        </div>
        <div className="order-last flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="primary" onClick={() => save(values)} busy={busy === "save"} disabled={!dirty || !!busy || !values.label_format.trim()}>
              Save defaults
            </Button>
            <Button type="button" variant="ghost" onClick={() => loaded(info)} disabled={!dirty || !!busy}>
              Undo
            </Button>
            <Button type="button" variant="ghost" onClick={() => save(null)} busy={busy === "reset"} disabled={!!busy || (builtIn && info.changed.length === 0)}>
              Back to built-in
            </Button>
          </div>
          <div role="status" className="text-[13px] empty:hidden">
            {savedNote && !dirty && <span className="text-approved">{savedNote}</span>}
          </div>
          {error && (
            <p role="alert" className="text-[13px] text-failed">
              {error}
            </p>
          )}
          <p className="text-[13px] leading-[19px] text-muted">
            A show without a title style of its own uses these. Shows you've styled in Title style keep their own, and so do episodes you've changed by hand. When you save,
            FrameTxt asks before it lays out the cards you already have again.
          </p>
        </div>
      </div>

      <div className="flex min-w-0 flex-col gap-4">
        <Section title="Where the text goes">
          <Block className="flex flex-col gap-3 pb-4">
            <Choices label="Where the text goes" className="grid grid-cols-3 gap-2">
              {GRID.map((at) => (
                <button
                  key={at}
                  type="button"
                  role="radio"
                  aria-checked={values.text_position === at}
                  onClick={() => set("text_position", at)}
                  className={cx(
                    "min-h-9 rounded-lg border px-1.5 py-1.5 text-[13px] leading-[18px] font-medium",
                    values.text_position === at ? "border-text bg-raised text-text" : "border-edge text-soft hover:bg-raised/50 hover:text-text",
                  )}
                >
                  {POSITION_NAMES[at]}
                </button>
              ))}
            </Choices>
            <p className="text-[13px] leading-[19px] text-muted">
              {values.text_position === "auto"
                ? "The rules pick the clearest spot on each episode."
                : "Every episode puts the text here, unless a face is in the way and no other still has room."}
            </p>
            {faces !== null && (
              <p className={cx("flex items-start gap-2 text-[13px] leading-[19px]", faces ? "text-muted" : "text-stale")}>
                <Dot tone={faces ? "bg-approved" : "bg-stale"} className="mt-[6px]" />
                {faces ? "Face detection is on: never over a face." : "Face detection is off: the model file is missing from the image."}
              </p>
            )}
          </Block>
        </Section>

        <Section title="Title">
          <Block className="flex flex-col gap-4 pb-4">
            <Slide label="Text size" name="Title text size" shown={pct(values.title_scale)} min={0.08} max={0.22} step={0.005} value={values.title_scale} onChange={(v) => set("title_scale", v)} />
            <Slide
              label="Widest title"
              name="Widest title"
              shown={`${Math.round(values.max_width * 100)}%`}
              hint="Titles use 40% of the width. A long title may spread up to this wide before it gets smaller."
              min={0.3}
              max={0.8}
              step={0.01}
              value={values.max_width}
              onChange={(v) => set("max_width", v)}
            />
          </Block>
        </Section>

        <Section title="Shadow behind the text">
          <Line label="Type">
            <Select
              label="Shadow type"
              value={values.scrim_style}
              options={[
                { value: "soft", label: SCRIM_NAMES.soft },
                { value: "vignette", label: SCRIM_NAMES.vignette },
                { value: "gradient", label: SCRIM_NAMES.gradient },
                { value: "auto", label: SCRIM_NAMES.auto, note: "Oval, or a corner on bright stills" },
                { value: "none", label: "None" },
              ]}
              onChange={(v) => set("scrim_style", v)}
              align="end"
              className={selects}
            />
          </Line>
          {values.scrim_style !== "none" && (
            <>
              <Line label="Automatic strength">
                <Toggle label="Automatic strength" checked={values.scrim_strength == null} onChange={(on) => set("scrim_strength", on ? null : 0.6)} />
              </Line>
              {values.scrim_strength == null ? (
                <p className="-mt-1 px-4 pb-3.5 text-xs leading-[18px] text-muted @lg:px-5">Just enough shadow to make the text easy to read.</p>
              ) : (
                <Block className="pb-4">
                  <Slide
                    label="Strength"
                    name="Shadow strength"
                    shown={`${Math.round(values.scrim_strength * 100)}%`}
                    min={0.1}
                    max={0.9}
                    step={0.01}
                    value={values.scrim_strength}
                    onChange={(v) => set("scrim_strength", v)}
                  />
                </Block>
              )}
            </>
          )}
        </Section>

        <Section title="Season and episode line">
          <Line label="Format">
            <Select
              label="Format"
              value={presetKey}
              options={[...Object.keys(presets).map((k) => ({ value: k, label: PRESET_NAMES[k] ?? presets[k] })), { value: "custom", label: "Custom…" }]}
              onChange={(k) => {
                setCustomFormat(k === "custom");
                if (k !== "custom") set("label_format", presets[k]);
              }}
              align="end"
              className={selects}
            />
          </Line>
          {presetKey === "custom" && (
            <Block className="flex flex-col gap-2 pb-4">
              <label htmlFor={`${id}-format`} className="text-sm text-soft">
                Your format
              </label>
              <input id={`${id}-format`} className={monoInput} value={values.label_format} maxLength={60} onChange={(e) => set("label_format", e.target.value)} spellCheck={false} />
              <span className="text-xs leading-[18px] text-muted">
                Type the line, with {"{season} {season2} {season_word} {episode} {episode2} {episode_word}"} where the numbers go, e.g. Season {"{season}"} | Ep. {"{episode}"}
              </span>
            </Block>
          )}
          <Line label="Weight">
            <Select label="Weight" value={values.label_weight} options={WEIGHTS.map(([value, label]) => ({ value, label }))} onChange={(v) => set("label_weight", v)} align="end" className={selects} />
          </Line>
          <Line label="Bold">
            <Select
              label="Bold"
              value={values.label_bold}
              options={[
                { value: "none", label: "Nothing" },
                { value: "season", label: "The season number" },
                { value: "episode", label: "The episode number" },
              ]}
              onChange={(v) => set("label_bold", v)}
              align="end"
              className={selects}
            />
          </Line>
          <Block className="pb-4">
            <Slide label="Text size" name="Season and episode text size" shown={pct(values.label_scale)} min={0.025} max={0.08} step={0.0025} value={values.label_scale} onChange={(v) => set("label_scale", v)} />
          </Block>
        </Section>
      </div>
      {asking && <RedoDialog cards={asking.cards} busy={!!busy} onSave={(redo) => save(asking.next, redo)} onClose={() => setAsking(null)} />}
    </div>
  );
}

/** Asks whether the cards already made follow the new defaults too, and says what that does. */
function RedoDialog({ cards, busy, onSave, onClose }: { cards: StyleDefaultsCards; busy: boolean; onSave: (redo: boolean) => void; onClose: () => void }) {
  const rest = cards.cards - cards.send;
  const cost = aiCostText(cards.ai_requests, cards.model);
  return (
    <Dialog
      title={`Redo ${plural(cards.cards, "card")} too?`}
      onClose={onClose}
      busy={busy}
      buttons={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button onClick={() => onSave(false)} disabled={busy}>
            Only save
          </Button>
          <Button variant="primary" onClick={() => onSave(true)} busy={busy}>
            Save and redo
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3 text-[15px] leading-[22px] text-muted">
        <p>
          {cards.cards === 1 ? "This card follows" : "These cards follow"} the default style, so {cards.cards === 1 ? "it's" : "they're"} laid out again.
        </p>
        {cards.send > 0 && (
          <p className="text-text">
            {plural(cards.send, "card")} already sent to {server().label} {cards.send === 1 ? "is" : "are"} sent again straight away, without review.
          </p>
        )}
        {rest > 0 && <p>{cards.send > 0 ? `The other ${rest.toLocaleString()}` : rest === 1 ? "It" : "They"} will wait in Review.</p>}
        {cards.waiting > 0 && <p>{plural(cards.waiting, "card")} already in the queue will get the new style either way.</p>}
        <p>Cards you changed by hand and shows with their own title style stay as they are.</p>
        {cost && <p className="text-text">{cost}</p>}
      </div>
    </Dialog>
  );
}
