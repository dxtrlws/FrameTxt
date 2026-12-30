// The card editor: the season's cards on the left, the card with its stills under it, and its settings on the right
// (CardShell.tsx has the frame, CardStills.tsx and CardSettings.tsx what's in it). ← → move, A approves and goes on.
// The Review page uses the same workspace with the cards waiting as its strip.

import { Check, ChevronLeft, ChevronRight, Columns2, Ellipsis, Keyboard, LayoutGrid, Redo2, RotateCcw, Ruler, Send, Undo2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
import {
  aiCostText,
  api,
  ApiError,
  epLabel,
  oneCardCost,
  placementWhyNot,
  plexImage,
  type CardCheck,
  type CardDetail,
  type CardOnServer,
  type CardDraft,
  type LayoutCount,
  type PlacementSettings,
  type ShowDetailResponse,
  type StyleOverrides,
} from "../api";
import { confirm } from "../confirm";
import { CardStage, type StageSources } from "../card/CardStage";
import { CompareVersions } from "../card/CompareVersions";
import { FramePicker } from "../card/FramePicker";
import { RealSize } from "../card/RealSize";
import type { CardDoc, ScrimLayer, TextLayer } from "../card/doc";
import { clone, keepByHand, keepSince, sameDoc, scrimOf, showsArt, textLayer } from "../card/edit";
import { loadDocFonts, textBlock, type Rect } from "../card/render";
import { fontBook, loadArt, loadIcon, loadImage, stillCanvasUrl, stillOf } from "../card/sources";
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "../components/ui/menu";
import { Segmented } from "../components/ui/segmented";
import { Link, navigate, useAskBeforeLeaving } from "../router";
import { Banner, Button, cx, Spinner, windowOpen } from "../ui";
import { server, sendNote } from "../server";
import { showsArtist } from "../artist";
import { MOD, ShortcutsDialog } from "../Shortcuts";
import { CardShell, CardStrip, useWideEditor, type SeasonChoice, type StripItem } from "./CardShell";
import { BackRow, cardNotes, EpisodeStyle, ExportCard, OpenRow, OtherServers, SCRIMS, serversLine, sourceLabel, stateOf, stateText, TextSettings, Versions } from "./CardSettings";
import { Stills } from "./CardStills";
import { PickCard } from "./PickCard";
import { ArtistCardPage } from "./ArtistCard";

const GENTLE_SHADOW = { dx: 0.0, dy: 0.002, blur: 0.004, opacity: 0.4 };

const STATUS_TEXT: Record<string, string> = {
  needs_review: "Ready to review",
  approved: "Approved",
  get applied() { return `On ${server().label}`; },
  queued: "Queued",
  generating: "Laying out",
  failed: "Failed",
  get stale() { return `Changed in ${server().label}`; },
  taken_over: "Replaced by another app",
  get applying() { return `Sending to ${server().label}`; },
  restoring: "Restoring the original",
  artist: "Artist card",
};

/** Whether a key is for what has the keyboard: a field, or a list whose letters pick from it. */
function isTyping(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null;
  return !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable || t.getAttribute("role") === "combobox");
}

/** A part of the settings opened on its own, and the tabs they're split over on a narrow screen. */
type Deeper = "style" | "versions" | "export" | "servers";
const DEEPER: Record<Deeper, string> = { style: "This episode's style", versions: "Versions", export: "Export", servers: "Other servers" };
type Tab = "text" | "still" | "versions";

/** What the next redraw is asked for, on top of what the fields say and what's on the card. */
type Asked = { zone?: string; still_id?: number; scrim?: string };
/** What a document was drawn with, whether something on it was placed or set by hand, and where the text was put: a longer
 * title can push it off that place, and a shorter one goes back to it. */
type DrawnWith = { style: StyleOverrides; scrim?: string; byHand: boolean; place?: Rect };

type Props = {
  cardId: number;
  strip: StripItem[];
  stripTitle: string;
  /** Seasons to go to from the strip. */
  seasons?: SeasonChoice[];
  /** Review: the picture from before starts out on the corner of the card. */
  review?: boolean;
  onGo: (cardId: number) => void;
  /** Called after A (approve) or picking a card (`use`, when the server had an artist's); the page decides what comes next. */
  onApproved: (cardId: number, use?: "artist" | "frametxt") => void | Promise<void>;
  onChanged?: () => void;
  backHref: string;
  backLabel: string;
  /** Review: go to the card's whole season (the button by the strip, and G). */
  onSeason?: () => void;
};

export function CardWorkspace({ cardId, strip, stripTitle, seasons, review = false, onGo, onApproved, onChanged, backHref, backLabel, onSeason }: Props) {
  const [detail, setDetail] = useState<CardDetail | null>(null);
  const [saved, setSaved] = useState<CardDoc | null>(null);
  const [doc, setDoc] = useState<CardDoc | null>(null);
  const [past, setPast] = useState<CardDoc[]>([]);
  const [future, setFuture] = useState<CardDoc[]>([]);
  const [sources, setSources] = useState<StageSources | null>(null);
  const [check, setCheck] = useState<CardCheck | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [drawing, setDrawing] = useState(false); // a redraw is under way: apart from `busy`, which is what was asked for by a button
  const [deeper, setDeeper] = useState<Deeper | null>(null);
  const [tab, setTab] = useState<Tab>("text");
  const [lifted, setLifted] = useState(false); // the panel along the bottom, over the row of episodes
  const [keysShown, setKeysShown] = useState(false);
  const wide = useWideEditor();
  const [showFaces, setShowFaces] = useState(false);
  const [inset, setInset] = useState(review);
  const [realSize, setRealSize] = useState(false);
  // Compare versions: open, with the version to put on the left (undefined: the one before)
  const [comparing, setComparing] = useState<{ left?: number } | null>(null);
  const [picking, setPicking] = useState(false);
  // With an artist's card to pick or not, the editor only opens when asked for.
  const [editing, setEditing] = useState(false);
  const [titleText, setTitleText] = useState("");
  const [labelText, setLabelText] = useState("");
  // Something typed or slid that the card doesn't show yet.
  const [pending, setPending] = useState(false);
  const [scrimChoice, setScrimChoice] = useState<string | undefined>(undefined);
  // This episode's own title style changes. Undo and redo bring back what each document was drawn with too.
  const [overrides, setOverrides] = useState<StyleOverrides>({});
  const [savedOverrides, setSavedOverrides] = useState<StyleOverrides>({});
  const drawnWith = useRef(new WeakMap<CardDoc, DrawnWith>());
  // The latest of each, for what runs after a wait.
  const now = useRef({ doc, overrides, title: titleText, label: labelText, scrim: scrimChoice });
  now.current = { doc, overrides, title: titleText, label: labelText, scrim: scrimChoice };
  // Redraws run one at a time, and the last one has everything. `wanted` counts the changes, `drawn` says up to which the card
  // shows them. `fields`: one of them is in a field, so it isn't dropped when a redraw fails. `base`: the card when a spot,
  // still or shadow was picked; what's changed by hand after that stays.
  const redraws = useRef({ wanted: 0, drawn: 0, fields: false, asked: {} as Asked, base: null as CardDoc | null, timer: undefined as number | undefined, running: null as Promise<boolean> | null });
  // Saving, approving or changing the show's style, from the click until it's done: only one of them at a time.
  const [finishing, setFinishing] = useState<"save" | "approve" | "promote" | null>(null);
  const finishingNow = useRef(false);
  const [said, setSaid] = useState("");
  useEffect(() => {
    if (!said) return;
    const t = window.setTimeout(() => setSaid(""), 2500);
    return () => window.clearTimeout(t);
  }, [said]);

  const dirty = !!doc && !!saved && (pending || !sameDoc(doc, saved) || !sameOverrides(overrides, savedOverrides));
  const aside = detail?.card.status === "artist" && !!detail.artist; // the artist's card is there, FrameTxt's stepped aside
  const choice = detail?.artist?.pick ? detail.artist : null; // pick one
  const working = detail && ["queued", "generating", "applying", "restoring"].includes(detail.card.status);

  // -- loading ---------------------------------------------------------------------------

  const runs = useRef(0);
  const shownCard = useRef<number | null>(null); // null once the editor is closed
  useEffect(() => {
    shownCard.current = cardId;
    return () => {
      shownCard.current = null;
    };
  }, [cardId]);

  /** Forgets the redraws not on the card yet: the card they were for has changed. */
  const dropRedraws = () => {
    window.clearTimeout(redraws.current.timer);
    redraws.current = { wanted: 0, drawn: 0, fields: false, asked: {}, base: null, timer: undefined, running: null };
    setPending(false);
    setDrawing(false);
  };

  const load = useCallback(async () => {
    try {
      const d = await api.get<CardDetail>(`/api/cards/${cardId}`);
      if (shownCard.current !== cardId) return null; // on another card by now
      setDetail(d);
      const layers = d.version?.layers ?? null;
      setSaved(layers);
      setDoc(layers);
      setPast([]);
      setFuture([]);
      setError(null);
      dropRedraws();
      dragBase.current = null;
      setTitleText((layers && textLayer(layers, "title")?.text) ?? d.episode.title);
      setLabelText((layers && textLayer(layers, "label")?.text) ?? "");
      setScrimChoice(undefined);
      const ov = d.style?.overrides ?? {};
      setOverrides(ov);
      setSavedOverrides(ov);
      if (layers) drawnWith.current.set(layers, { style: ov, byHand: d.version?.layout_source === "user" });
      return d;
    } catch (e) {
      if (shownCard.current === cardId) setError(e instanceof ApiError ? e.message : "Couldn't load the card.");
      return null;
    }
  }, [cardId]);

  useEffect(() => {
    setDetail(null);
    setDoc(null);
    setSaved(null);
    setCheck(null);
    setSources(null);
    setEditing(false);
    setDeeper((d) => (d === "style" ? d : null)); // stays open, to go through several episodes
    setNotice(null);
    setError(null);
    setSaid("");
    runs.current++; // what the last card was busy with isn't about this one
    setBusy(null);
    dropRedraws();
    dragBase.current = null;
    load();
    return dropRedraws;
  }, [load]);

  // Poll while the card is being laid out again (L, fresh stills).
  useEffect(() => {
    if (!working) return;
    let t = 0;
    const again = () => {
      t = window.setTimeout(async () => {
        if (!(await load()) && t) again(); // couldn't ask: try once more
      }, 2000);
    };
    again();
    return () => {
      window.clearTimeout(t);
      t = 0;
    };
  }, [working, detail, load]);

  // Fonts, the still at card size and the title art for the browser renderer.
  const stillId = doc ? stillOf(doc) : null;
  const artKey = doc ? JSON.stringify(doc.layers.filter((l) => l.type === "art" && !l.hidden).map((l) => (l.type === "art" ? [l.asset_id, l.w, l.h] : 0))) : "";
  const fontKey = doc ? JSON.stringify(doc.layers.map((l) => (l.type === "text" ? [l.font, l.weight, l.size, l.icon?.asset_id, l.icon?.w, l.icon?.h] : 0))) : "";
  useEffect(() => {
    if (!doc || stillId == null) return;
    let cancelled = false;
    (async () => {
      try {
        const fonts = await fontBook(doc.layers.map((l) => (l.type === "text" ? l.font : undefined)));
        await loadDocFonts(doc, fonts);
        const [background, art, icon] = await Promise.all([loadImage(stillCanvasUrl(stillId)), loadArt(doc), loadIcon(doc)]);
        if (!cancelled) setSources({ fonts, background, art, icon });
      } catch {
        if (!cancelled) setError("Couldn't load the still or fonts for the preview.");
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stillId, artKey, fontKey]);

  // Readability, faces and the rules, worked out by the server a moment after each change.
  useEffect(() => {
    if (!doc) return;
    const t = window.setTimeout(() => {
      api
        .post<CardCheck>(`/api/cards/${cardId}/check`, { doc })
        .then((c) => shownCard.current === cardId && setCheck(c))
        .catch(() => undefined);
    }, 300);
    return () => window.clearTimeout(t);
  }, [doc, cardId]);

  // -- editing ---------------------------------------------------------------------------

  /** Puts a redrawn card on the page, as one step to undo. */
  const commit = (next: CardDoc, { style, scrim, byHand, place }: DrawnWith) => {
    const before = dragBase.current ?? now.current.doc;
    if (before) setPast((p) => [...p.slice(-49), before]);
    setFuture([]);
    drawnWith.current.set(next, { style, scrim, byHand, place });
    if (dragBase.current) {
      // In the middle of a slide: undoing the slide goes back to this card as it would be without it.
      const start = clone(next);
      const [s, was] = [scrimOf(start), scrimOf(dragBase.current)];
      if (s && was) s.opacity = was.opacity;
      drawnWith.current.set(start, { style, scrim, byHand, place });
      dragBase.current = start;
    }
    setDoc(next);
    setOverrides(style);
    setScrimChoice(scrim);
    now.current = { ...now.current, doc: next, overrides: style, scrim };
  };

  /** Show a document from the history, with the style overrides it was drawn with. */
  const showDoc = (next: CardDoc) => {
    dropRedraws();
    setDoc(next);
    const withIt = drawnWith.current.get(next);
    setOverrides(withIt?.style ?? overrides);
    setScrimChoice(withIt?.scrim);
    setTitleText((t) => textLayer(next, "title")?.text ?? t);
    setLabelText((l) => textLayer(next, "label")?.text ?? l);
  };

  // While dragging the document changes on every frame; history gets one entry per drag.
  const dragBase = useRef<CardDoc | null>(null);
  /** `placed`: the text was moved. The rest of the card is still drawn as it was, whatever the settings say by now. */
  const byHandNow = (next: CardDoc, placed: boolean) => {
    const from = now.current.doc;
    const was = from ? drawnWith.current.get(from) : undefined;
    drawnWith.current.set(next, { style: was?.style ?? overrides, scrim: was?.scrim, place: placed ? undefined : was?.place, byHand: true });
    now.current = { ...now.current, doc: next };
  };
  const onStageChange = (next: CardDoc, done: boolean, placed = true) => {
    byHandNow(next, placed);
    if (!dragBase.current) dragBase.current = doc;
    if (done) {
      const base = dragBase.current;
      dragBase.current = null;
      if (base) setPast((p) => [...p.slice(-49), base]);
      setFuture([]);
    }
    setDoc(next);
  };

  const undo = useCallback(() => {
    if (!doc) return;
    if (redraws.current.wanted !== redraws.current.drawn) return showDoc(doc); // not on the card yet: only that goes
    if (!past.length) return;
    setFuture((f) => [doc, ...f]);
    showDoc(past[past.length - 1]);
    setPast((p) => p.slice(0, -1));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [past, doc, overrides]);

  const redo = useCallback(() => {
    if (!future.length || !doc) return;
    setPast((p) => [...p, doc]);
    showDoc(future[0]);
    setFuture((f) => f.slice(1));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [future, doc, overrides]);

  const run = async <T,>(what: string, fn: () => Promise<T>): Promise<T | undefined> => {
    const mine = ++runs.current;
    setBusy(what);
    setError(null);
    setNotice(null);
    try {
      return await fn();
    } catch (e) {
      if (shownCard.current === cardId) setError(e instanceof ApiError ? e.message : "Something went wrong.");
      return undefined;
    } finally {
      if (runs.current === mine) setBusy(null); // a later one may still be going
    }
  };

  /** Sends the card. When that's refused, the page shows why, and the card as it is now (say back in Review). */
  const sendIt = async () => {
    try {
      return await api.post(`/api/cards/${cardId}/apply`);
    } catch (e) {
      await load();
      throw e;
    }
  };

  const artLayer = doc?.layers.find((l) => l.type === "art");
  const artShown = !!artLayer && !artLayer.hidden;

  /** Draws the card with the built-in rules (no AI call) until it shows every change asked for. What was set by hand
   * stays, unless a new spot or still was picked. False when it couldn't, or the changes were dropped. */
  const redraw = (): Promise<boolean> => {
    const q = redraws.current;
    window.clearTimeout(q.timer);
    q.timer = undefined;
    if (q.running) return q.running; // it goes on until it has this too
    const work = async (): Promise<boolean> => {
      while (q.drawn !== q.wanted) {
        const upTo = q.wanted;
        const asked = q.asked;
        const { doc: from, title, label, scrim, overrides: style } = now.current;
        if (!from) return false;
        const base = q.base ?? from;
        const moves = !!asked.zone || !!asked.still_id;
        // On a card changed by hand the shadow stays the kind it has, until it goes somewhere else.
        const kind = !moves && drawnWith.current.get(from)?.byHand ? scrimOf(from)?.style : undefined;
        const chosen = asked.scrim ?? scrim;
        const body = {
          zone: asked.zone ?? from.zone ?? "auto",
          still_id: asked.still_id ?? stillOf(from) ?? undefined,
          scrim: chosen ?? SCRIMS.find((s) => s.value === kind)?.value,
          title: title.trim() || undefined, // an empty field: the episode's own
          label: label.trim() || undefined,
          style,
        };
        setDrawing(true);
        setError(null);
        setNotice(null);
        const d = await (async () => {
          const got = await api.post<CardDraft>(`/api/cards/${cardId}/draft`, body);
          // To measure the text with. Without them only its place can't be kept.
          const fonts = await fontBook([from, got.doc].flatMap((x) => x.layers.map((l) => (l.type === "text" ? l.font : undefined)))).catch(() => null);
          if (fonts) await loadDocFonts(got.doc, fonts).catch(() => undefined);
          return { ...got, fonts };
        })().catch((e) => {
          if (redraws.current === q) setError(e instanceof ApiError ? e.message : "Something went wrong.");
          return null;
        });
        if (redraws.current !== q) return false; // dropped meanwhile
        if (!d) {
          q.asked = {};
          q.base = null;
          if (!q.fields) q.drawn = q.wanted; // the card is as it was; a field still says something else
          setPending(q.drawn !== q.wanted);
          return false;
        }
        if (q.wanted !== upTo) continue; // more was asked for meanwhile
        const before = now.current.doc;
        const was = before ? drawnWith.current.get(before) : undefined;
        let next = d.doc;
        let byHand = false;
        let place: Rect | undefined;
        if (before && !moves && was?.byHand) {
          byHand = true;
          const block = (x: CardDoc) => (d.fonts && !showsArt(x) ? textBlock(x, d.fonts, true) : null);
          place = was.place ?? block(before) ?? undefined;
          next = keepByHand(before, d.doc, place ?? null, block(d.doc));
        }
        if (before && !sameDoc(before, base)) {
          byHand = true;
          next = keepSince(base, before, next); // the shadow was changed while this was drawn
        }
        q.drawn = upTo;
        q.fields = false;
        q.asked = {};
        q.base = null;
        setPending(false);
        commit(next, { style: d.style_overrides, scrim: chosen, byHand, place });
      }
      return true;
    };
    const running: Promise<boolean> = work().finally(() => {
      if (redraws.current === q) setDrawing(false);
      if (q.running === running) q.running = null;
    });
    q.running = running;
    return running;
  };
  // Along the bottom the messages are at the top of what scrolls: show them.
  const messageBox = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!wide && (notice || error)) messageBox.current?.scrollIntoView({ block: "nearest" });
  }, [wide, notice, error]);

  const latestRedraw = useRef(redraw);
  latestRedraw.current = redraw;

  const draft = (asked: Asked = {}): Promise<boolean> => {
    if (shownCard.current !== cardId) return Promise.resolve(false); // on another card by now
    const q = redraws.current;
    q.asked = { ...q.asked, ...asked };
    if (!q.base || asked.zone || asked.still_id) q.base = now.current.doc;
    q.wanted++;
    setPending(true);
    return redraw();
  };

  /** Redraws after a pause, for typing and sliding: the field shows it at once. */
  const draftSoon = (wait: number) => {
    const q = redraws.current;
    q.wanted++;
    q.fields = true;
    setPending(true);
    window.clearTimeout(q.timer);
    q.timer = window.setTimeout(() => void latestRedraw.current(), wait);
  };

  const typeText = (which: "title" | "label") => (text: string, atOnce = false) => {
    (which === "title" ? setTitleText : setLabelText)(text);
    now.current = { ...now.current, [which]: text };
    if (atOnce) void redraw();
    else draftSoon(500);
  };

  const changeStyle = (next: StyleOverrides) => {
    setOverrides(next);
    now.current = { ...now.current, overrides: next };
    draftSoon(350);
  };

  const saveLatest = useRef<() => Promise<boolean>>(async () => false);
  /** "Use for whole show": save this card, then make its change the show's style (every episode is laid out again). */
  const promote = async (key: keyof StyleOverrides) => {
    if (!detail) return;
    const n = await run("promote", () => api.get<LayoutCount>(`/api/shows/${detail.episode.show_id}/layout/count?force=true`));
    if (!n || shownCard.current !== cardId) return; // left, or on another card, meanwhile
    if (
      !(await confirm({
        title: "Use this for the whole show?",
        text: "It becomes the show's title style and every episode is laid out again. Episodes with their own change to it keep theirs.",
        warning: "New spots are picked, so text you moved by hand on other episodes is redone.",
        cost: aiCostText(n.ai_requests, n.model),
        action: "Use for whole show",
        loses: true,
      }))
    )
      return;
    while (finishingNow.current) await new Promise((r) => window.setTimeout(r, 50)); // a save under way
    await alone("promote", async () => {
      if (!(await saveLatest.current())) return; // with what was changed while the count loaded
      const r = await run("promote", () => api.post<{ queued: { queued: number } | null }>(`/api/cards/${cardId}/style/promote`, { keys: [key] }));
      if (r) {
        await load();
        onChanged?.();
        setNotice(`The show's title style is updated. ${r.queued?.queued ?? 0} episodes are being laid out again.`);
      }
    });
  };

  const setStrength = (opacity: number, done: boolean) => {
    if (!doc) return;
    const to = Math.round(opacity * 100) / 100;
    if (done && !dragBase.current && scrimOf(doc)?.opacity === to) return;
    const next = clone(doc);
    const s = next.layers.find((l): l is ScrimLayer => l.type === "scrim");
    if (s) s.opacity = to;
    onStageChange(next, done, false);
  };

  const setLetterShadow = (on: boolean) => {
    if (!doc) return;
    const next = clone(doc);
    for (const l of next.layers) if (l.type === "text" && (l.id === "title" || l.id === "label")) (l as TextLayer).shadow = on ? { ...GENTLE_SHADOW } : null;
    setPast((p) => [...p.slice(-49), doc]);
    setFuture([]);
    byHandNow(next, false);
    setDoc(next);
  };

  const save = async (): Promise<boolean> => {
    if (!dirty) return !!now.current.doc;
    if (!(await latestRedraw.current()) || shownCard.current !== cardId) return false; // with what was just typed
    const { doc, overrides } = now.current;
    if (!doc) return false;
    const d = await run("save", () => api.post<CardDetail>(`/api/cards/${cardId}/versions`, { doc, style_overrides: overrides }));
    if (!d || shownCard.current !== cardId) return false;
    setDetail(d);
    const layers = d.version?.layers ?? doc;
    const ov = d.style?.overrides ?? overrides;
    drawnWith.current.set(layers, { style: ov, scrim: now.current.scrim, byHand: true, place: drawnWith.current.get(doc)?.place });
    setSaved(layers);
    setSavedOverrides(ov);
    const same = now.current.doc === doc;
    const all = same && redraws.current.wanted === redraws.current.drawn;
    if (same) {
      setDoc(layers);
      if (sameOverrides(now.current.overrides, overrides)) setOverrides(ov);
      setPast([]);
      setFuture([]);
    } // else it was changed again while this was saving, and isn't saved yet
    if (all) setEditing(false); // back to the choice, if there is one
    onChanged?.();
    return true;
  };

  saveLatest.current = save;

  const alone = async (what: "save" | "approve" | "promote", work: () => Promise<unknown>) => {
    if (finishingNow.current) return;
    finishingNow.current = true;
    setFinishing(what);
    try {
      await work();
    } finally {
      finishingNow.current = false;
      setFinishing(null);
    }
  };
  /** Saving says how it went, next to the buttons, for a moment: with the keyboard nothing else would show it. */
  const saveAndSay = async () => {
    const some = dirty;
    if (await save()) setSaid(some ? "Saved" : "Nothing to save");
  };
  const finish = (what: "save" | "approve") => alone(what, what === "save" ? saveAndSay : approve);

  const approve = async () => {
    if (!detail?.version || working || choice || aside) return;
    if (!(await save())) return;
    const ok = await run("approve", () => api.post(`/api/cards/${cardId}/approve`));
    if (ok) {
      onChanged?.();
      await onApproved(cardId); // locked until the page has moved on
    }
  };

  /** The artist's card or FrameTxt's, when the server shows the artist's. */
  const pick = async (use: "artist" | "frametxt") => {
    if (use === "frametxt" && !(await confirm({
      title: `Use FrameTxt's card on ${server().label}?`,
      text: `It's sent in place of the artist's.${sendNote(false)}`,
      action: "Send FrameTxt's card",
    }))) return;
    if (!(await run(`pick-${use}`, () => api.post(`/api/cards/${cardId}/pick`, { use })))) return;
    onChanged?.();
    await onApproved(cardId, use);
  };

  const send = async () => {
    if (!detail) return;
    const kometa = detail.episode.kometa_overlay
      ? `This episode carries Kometa's "Overlay" label. Kometa may replace the thumbnail on its next run.`
      : null;
    if (!(await confirm({ title: `Send this card to ${server().label}?`, text: sendNote(false).trim(), warning: kometa, action: "Send card" }))) return;
    const ok = await run("send", sendIt);
    if (ok) {
      await load();
      onChanged?.();
    }
  };

  // "Keep theirs" on another server: the picture that replaced the card there stays, and FrameTxt stops
  // checking and sending it there. "Send ours again" undoes that and sends the card there.
  const keepTheirs = async (o: CardOnServer) => {
    if (!detail) return;
    if (!(await confirm({ title: `Keep the picture on ${o.name}?`, text: "FrameTxt stops checking and sending this episode's card there until you send ours again.", action: "Keep theirs" }))) return;
    const ok = await run("keep", () => api.post(`/api/servers/${o.server_id}/keep`, { episode_id: detail.episode.id, keep: true }));
    if (ok) {
      await load();
      onChanged?.();
    }
  };

  const sendOursAgain = async (o: CardOnServer) => {
    if (!detail) return;
    if (!(await confirm({ title: `Send this card to ${o.name} again?`, text: "It replaces the picture there now.", action: "Send ours again" }))) return;
    const ok = await run("keep", async () => {
      await api.post(`/api/servers/${o.server_id}/keep`, { episode_id: detail.episode.id, keep: false });
      return sendIt();
    });
    if (ok) {
      await load();
      onChanged?.();
    }
  };

  /** FrameTxt's card in place of the artist's, on one other server. */
  const useOursThere = async (o: CardOnServer) => {
    if (!detail) return;
    if (!(await confirm({ title: `Use FrameTxt's card on ${o.name}?`, text: "It's sent in place of the artist's.", action: "Send FrameTxt's card" }))) return;
    const ok = await run("keep", () => api.post(`/api/servers/${o.server_id}/send`, { episode_id: detail.episode.id }));
    if (ok) {
      await load();
      onChanged?.();
    }
  };

  const restore = async () => {
    const again = detail?.card.applied_version_id == null; // the main server has its original back, another one doesn't
    if (!(await confirm(
      again
        ? { title: "Try again to put the original back?", text: "The other servers get their originals back. FrameTxt keeps this card.", action: "Put originals back", danger: true }
        : { title: `Put the original back in ${server().label}?`, text: `${server().canLock ? "The thumbnail is unlocked again. " : ""}FrameTxt keeps this card.`, action: "Put original back", danger: true },
    ))) return;
    const ok = await run("restore", () => api.post(`/api/cards/${cardId}/restore`));
    if (ok) {
      await load();
      onChanged?.();
    }
  };

  const confirmLeave = async () =>
    !dirty || (await confirm({ title: "Leave without saving?", text: "You have changes that aren't saved.", action: "Leave without saving", danger: true }));

  /** The whole season, from the G key or the button by the strip. */
  const toSeason = async () => {
    if (onSeason && (await confirmLeave())) onSeason();
  };

  // Links and quick search ask too. In a new tab nothing here is lost, so that asks nothing.
  useAskBeforeLeaving(dirty ? confirmLeave : null);

  const go = async (id: number | undefined) => {
    if (id == null || id === cardId || finishing || !(await confirmLeave())) return;
    onGo(id);
  };

  const relayout = async (opts: { ai?: boolean } = {}) => {
    if (!detail || !(await confirmLeave())) return;
    if (!opts.ai) {
      // The show can be set to have AI place its cards.
      const cost = await run("relayout", () => oneCardCost(detail.episode.show_id));
      if (cost === undefined || shownCard.current !== cardId) return;
      if (cost && !(await confirm(doc ? { title: "Lay out this card again?", text: "The still and the spot are picked again.", cost, action: "Lay out again" } : { title: "Lay out this card?", text: "The still and the spot are picked for you.", cost, action: "Lay out" }))) return;
    }
    const ok = await run(opts.ai ? "ai" : "relayout", () => api.post(`/api/episodes/${detail.episode.id}/layout`, opts));
    if (ok !== undefined) {
      setEditing(false);
      await load();
      onChanged?.();
    }
  };

  /** Lay this card out again with the AI model picking the still and spot, whatever the show's setting. */
  const askAi = async () => {
    if (!detail) return;
    let info: PlacementSettings;
    try {
      info = await api.get<PlacementSettings>("/api/settings/placement");
    } catch {
      setError("Couldn't check the AI model.");
      return;
    }
    const whyNot = placementWhyNot(info);
    if (whyNot) {
      setError(`${whyNot} (Settings → AI models)`);
      return;
    }
    const cost = `That's 1 request to ${info.model ?? "your AI model"}, which costs tokens.`;
    if (!(await confirm({ title: "Ask AI to place this card?", text: "It picks this card's still and where the text goes.", cost, action: "Ask AI" }))) return;
    await relayout({ ai: true });
  };

  /** Download the episode's stills from TMDB again and put a TMDB still on the card in place of
   * the one there now (a new one first). Says why when TMDB has none. */
  const freshTmdb = async () => {
    if (!detail || !doc) return;
    const r = await run("tmdb", () =>
      api.post<{ added: number[]; tmdb: number[]; reason: string | null; stills: CardDetail["stills"] }>(`/api/episodes/${detail.episode.id}/stills/tmdb`),
    );
    if (!r || shownCard.current !== cardId) return;
    setDetail((d) => (d ? { ...d, stills: r.stills } : d));
    const current = stillOf(doc);
    const pick = r.added[0] ?? r.tmdb.find((id) => id !== current);
    if (pick != null) {
      if (!(await draft({ still_id: pick, zone: "auto" }))) return;
      setNotice(r.added.length ? "TMDB's still is on the card now. Save to keep it." : "Using TMDB's still. Save to keep it.");
    } else if (r.tmdb.includes(current ?? -1)) setNotice("The card already uses TMDB's only still for this episode.");
    else setNotice(`${r.reason ?? "TMDB has no still for this episode."} Try "${server().label} stills", or upload your own still.`);
  };

  /** Every thumbnail Plex offers (its metadata agents', not ones apps uploaded): a new one goes on the card. */
  const plexStills = async () => {
    if (!detail || !doc) return;
    const r = await run("plex", () =>
      api.post<{ added: number[]; plex: number[]; reason: string | null; stills: CardDetail["stills"] }>(`/api/episodes/${detail.episode.id}/stills/plex`),
    );
    if (!r || shownCard.current !== cardId) return;
    setDetail((d) => (d ? { ...d, stills: r.stills } : d));
    const current = stillOf(doc);
    const pick = r.added[0] ?? r.plex.find((id) => id !== current);
    if (pick != null) {
      if (!(await draft({ still_id: pick, zone: "auto" }))) return;
      const n = r.plex.length;
      setNotice(`${n} still${n === 1 ? "" : "s"} from ${server().label} under Stills; one is on the card now. Save to keep it.`);
    } else setNotice(`${r.reason ?? `${server().label} has no other thumbnails for this episode.`} You can upload your own still instead.`);
  };

  /** Frames grabbed from the episode's video file under /media: the best new one goes on the card. */
  const videoFrames = async () => {
    if (!detail || !doc) return;
    const r = await run("frames", () =>
      api.post<{ added: number[]; frames: number[]; reason: string | null; stills: CardDetail["stills"] }>(`/api/episodes/${detail.episode.id}/stills/frames`),
    );
    if (!r || shownCard.current !== cardId) return;
    setDetail((d) => (d ? { ...d, stills: r.stills } : d));
    if (r.added.length) {
      const score = (id: number) => r.stills.find((s) => s.id === id)?.quality ?? 0;
      const best = [...r.added].sort((a, b) => score(b) - score(a))[0];
      if (!(await draft({ still_id: best, zone: "auto" }))) return;
      const n = r.added.length;
      setNotice(`${n} new frame${n === 1 ? "" : "s"} from the video under Stills; the clearest is on the card now. Save to keep it, or click "Video frames" again for other moments.`);
    } else setNotice(r.reason ?? "No new frames came from the video.");
  };

  /** Your own still: added to the episode and put on the card. */
  const uploadStill = async (file: File) => {
    if (!detail) return;
    const r = await run("upload", () => api.upload<{ still_id: number; stills: CardDetail["stills"] }>(`/api/episodes/${detail.episode.id}/stills/upload`, file));
    if (!r || shownCard.current !== cardId) return;
    setDetail((d) => (d ? { ...d, stills: r.stills } : d));
    if (await draft({ still_id: r.still_id, zone: "auto" })) setNotice("Your still is on the card now. Save to keep it.");
  };

  /** A frame picked from the video: it joins the strip and goes on the card. */
  const framePicked = async (stillId: number, stills: CardDetail["stills"]) => {
    setPicking(false);
    setDetail((d) => (d ? { ...d, stills } : d));
    if (await draft({ still_id: stillId, zone: "auto" })) setNotice("The frame you picked is on the card now. Save to keep it.");
  };

  const deleteStill = async (id: number) => {
    if (!(await confirm({ title: "Delete this still?", text: "FrameTxt won't offer or download it again for this episode.", action: "Delete still", danger: true }))) return;
    const r = await run("delete", () => api.del<{ stills: CardDetail["stills"] }>(`/api/stills/${id}`));
    if (r && shownCard.current === cardId) setDetail((d) => (d ? { ...d, stills: r.stills } : d));
  };

  const nextStill = () => {
    if (!detail || !doc) return;
    const i = detail.stills.findIndex((s) => s.id === stillOf(doc)); // -1: the card's own was replaced by a copy without black bars
    if (detail.stills.length < (i < 0 ? 1 : 2)) return;
    draft({ still_id: detail.stills[(i + 1) % detail.stills.length].id, zone: "auto" });
  };

  const useVersion = async (versionId: number) => {
    if (!(await confirmLeave())) return;
    const d = await run("version", () => api.post<CardDetail>(`/api/cards/${cardId}/current`, { version_id: versionId }));
    if (d) {
      setComparing(null);
      setEditing(false);
      await load();
      onChanged?.();
    }
  };

  // -- strip and keys --------------------------------------------------------------------

  const index = strip.findIndex((s) => s.card_id === cardId);
  const prevId = index > 0 ? strip[index - 1].card_id : undefined;
  const nextId = index >= 0 && index < strip.length - 1 ? strip[index + 1].card_id : undefined;

  // Keyboard shortcuts; the list people see is SHORTCUTS in Shortcuts.tsx, so change both.
  const keys = useRef<(e: KeyboardEvent) => void>(() => undefined);
  keys.current = (e: KeyboardEvent) => {
    const mod = e.ctrlKey || e.metaKey;
    const k = e.key.toLowerCase();
    // In a field too: saving, and going back from the style.
    const anywhere = (mod && k === "s") || (e.key === "Escape" && !!deeper && (e.target as HTMLElement).tagName === "INPUT");
    if ((isTyping(e) && !anywhere) || e.defaultPrevented || e.altKey || windowOpen()) return;
    if ((choice && !editing) || aside) {
      // Picking has no key of its own, so A can't choose by accident; with the artist's card kept there's nothing to edit
      if (mod || busy) return;
      if (k === "g" && onSeason) onSeason();
      else if (e.key === "ArrowRight") go(nextId);
      else if (e.key === "ArrowLeft") go(prevId);
      else return;
      e.preventDefault();
      return;
    }
    if (finishing === "approve" && !(mod && k === "s")) return; // on its way to the next card
    if (mod && k === "z") {
      e.preventDefault();
      if (e.shiftKey) redo();
      else undo();
    } else if (mod && k === "y") {
      e.preventDefault();
      redo();
    } else if (mod && k === "s") {
      e.preventDefault();
      void finish("save");
    } else if (mod) {
      return;
    } else if (busy || drawing) {
      return;
    } else if (k === "a") void finish("approve");
    else if (k === "l") relayout();
    else if (k === "s") nextStill();
    else if (k === "t") freshTmdb();
    else if (k === "e" && doc) {
      setTab("text");
      if (deeper === "style") goBack();
      else setDeeper("style");
    } else if (e.key === "Escape" && deeper) goBack();
    else if (k === "f") setShowFaces((f) => !f);
    else if (k === "r") setRealSize((r) => !r);
    else if (k === "c" && (detail?.versions.length ?? 0) > 1) setComparing({});
    else if (k === "g" && onSeason) {
      void toSeason();
    }
    else if (e.key === "ArrowRight") go(nextId);
    else if (e.key === "ArrowLeft") go(prevId);
    else return;
    e.preventDefault();
  };
  useEffect(() => {
    const h = (e: KeyboardEvent) => keys.current(e);
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);

  useEffect(() => {
    const h = (e: BeforeUnloadEvent) => {
      if (dirty) e.preventDefault();
    };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [dirty]);

  // -- view ------------------------------------------------------------------------------

  /** Out of a deeper setting, with the keyboard back on the row that opened it. */
  const goBack = () => {
    const row = deeper;
    flushSync(() => setDeeper(null)); // the row is there now: a frame later, this could take the keyboard from what was pressed next
    document.querySelector<HTMLElement>(`[data-row="${row}"]`)?.focus();
  };

  const stripPart = (
    <CardStrip items={strip} current={cardId} title={stripTitle} seasons={seasons} onGo={(id) => go(id)} onSeason={onSeason && (() => void toSeason())} />
  );

  if (!detail) {
    return (
      <div className="flex flex-col gap-4 p-4 md:p-8 xl:p-10">
        <Link href={backHref} className="self-start text-sm font-semibold hover:underline">
          Back to {backLabel}
        </Link>
        {error ? <Banner tone="error" title={error} /> : <span className="flex items-center gap-3 text-sm text-muted"><Spinner /> Loading…</span>}
      </div>
    );
  }

  const ep = detail.episode;
  const v = detail.version;
  // Once a card is on Plex, "Plex now" is that card: show the backed-up original instead.
  // With an artist's card to pick or not, the picture to compare with is theirs.
  const theirs = !!detail.artist?.covers || !!choice;
  const original = ep.has_original && !theirs ? `/api/episodes/${ep.id}/original?w=960` : ep.thumb ? plexImage(ep.thumb, 960, 540) : undefined;
  const originalName = theirs ? "the artist's card" : ep.has_original ? "the original" : `${server().label} now`;
  const status = detail.card.status;
  const current = detail.card.current_version_id;
  const onPlex = detail.card.applied_version_id != null;
  const others = detail.card.servers ?? [];
  // Another server still needs this version (added later, a failed send, or replaced there)
  const othersNeed = status === "applied" && detail.card.applied_version_id === current && others.some((o) => o.found && !o.off && !o.held && !["sent", "kept", "artist"].includes(stateOf(o, current)));
  const canSend = !choice && (status === "approved" || ((status === "stale" || status === "taken_over") && onPlex) || othersNeed);
  const subtitle = `${ep.show_title} · ${epLabel(ep.season, ep.number)} · ${ep.title}`;

  if (aside)
    return (
      <ArtistCardPage
        detail={detail}
        strip={stripPart}
        onPicked={async () => {
          await load();
          onChanged?.();
        }}
      />
    );

  if (choice && !editing)
    return (
      <PickCard
        detail={detail}
        busy={!!busy}
        picking={busy === "pick-artist" ? "artist" : busy === "pick-frametxt" ? "frametxt" : null}
        error={error}
        onKeep={() => pick("artist")}
        onUse={() => pick("frametxt")}
        onEdit={() => setEditing(true)}
        onPrev={prevId != null ? () => go(prevId) : undefined}
        onNext={nextId != null ? () => go(nextId) : undefined}
        backHref={backHref}
        backLabel={backLabel}
        others={others.map((o) => ({ id: o.server_id, name: o.name, text: stateText(o, current) }))}
        strip={stripPart}
      />
    );

  /** Back to the choice without saving. */
  const stopEditing = async () => {
    if (!(await confirmLeave())) return;
    if (dirty) await load();
    setEditing(false);
  };

  const locked = !!working || !!busy || finishing === "approve" || finishing === "promote";
  // Saving doesn't lock the text and its settings: a field that's switched off loses the keyboard, and what's typed next
  // would be taken for shortcuts. What's changed meanwhile isn't saved yet, and stays.
  const textLocked = locked && !(busy === "save" && finishing === "save");

  /** At the top, and along the bottom on a narrow screen. */
  const mainButton = (className?: string) =>
    choice ? (
      <Button variant="primary" onClick={stopEditing} disabled={!!busy} title="Go back to picking a card" className={className}>
        Back to the choice
      </Button>
    ) : (
      <Button variant="primary" onClick={() => finish("approve")} disabled={!v || !!working || !!finishing} busy={finishing === "approve"} title="Approve and go to the next episode (A)" className={className}>
        {finishing !== "approve" && <Check className="size-4" aria-hidden />}
        Approve and next
      </Button>
    );
  const saveButton = (
    <Button onClick={() => finish("save")} disabled={!dirty || !!finishing} busy={finishing === "save"} title={`Save as a new version (${MOD} S)`}>
      Save
    </Button>
  );
  const sendText = status === "applying" ? "Sending…" : onPlex ? "Send again" : `Send to ${server().label}`;
  const iconButton = "flex size-9 shrink-0 items-center justify-center rounded-lg text-soft hover:bg-raised disabled:opacity-45 disabled:hover:bg-transparent";
  const canRestore = detail.card.restorable && !choice && status !== "restoring";

  const actions = (
    <>
      {wide && (
        <>
          <button type="button" onClick={undo} disabled={!past.length && !pending} aria-label="Undo" title={`Undo (${MOD} Z)`} className={iconButton}>
            <Undo2 className="size-4" aria-hidden />
          </button>
          <button type="button" onClick={redo} disabled={!future.length} aria-label="Redo" title={`Redo (${MOD} Shift Z)`} className={iconButton}>
            <Redo2 className="size-4" aria-hidden />
          </button>
        </>
      )}
      <Menu>
        <MenuTrigger aria-label="More" title="More" className={iconButton}>
          {busy === "restore" || (!wide && (busy === "send" || status === "applying")) ? <Spinner /> : <Ellipsis className="size-4" aria-hidden />}
        </MenuTrigger>
        <MenuContent align="end">
          {!wide && (
            <>
              {canSend && (
                <MenuItem icon={<Send />} onClick={send} disabled={!!working || !!busy || dirty} note={dirty ? "Save your changes first" : undefined}>
                  {sendText}
                </MenuItem>
              )}
              <MenuItem icon={<Undo2 />} onClick={undo} disabled={!past.length && !pending}>
                Undo
              </MenuItem>
              <MenuItem icon={<Redo2 />} onClick={redo} disabled={!future.length}>
                Redo
              </MenuItem>
              {doc && (
                <MenuItem icon={<Ruler />} onClick={() => setRealSize((r) => !r)}>
                  {realSize ? "Large" : "Real size"}
                </MenuItem>
              )}
            </>
          )}
          {onSeason && (
            <MenuItem icon={<LayoutGrid />} onClick={() => void toSeason()}>
              Whole season
            </MenuItem>
          )}
          <MenuItem icon={<Columns2 />} onClick={() => setComparing({})} disabled={detail.versions.length < 2} note={detail.versions.length < 2 ? "There's only one so far" : undefined}>
            Compare versions
          </MenuItem>
          {wide && (
            <MenuItem icon={<Keyboard />} onClick={() => setKeysShown(true)}>
              Keyboard shortcuts
            </MenuItem>
          )}
          {canRestore && (
            <>
              <MenuSeparator />
              <MenuItem icon={<RotateCcw />} danger onClick={restore} disabled={!!working || !!busy || dirty} note={dirty ? "Save your changes first" : "Puts back the picture from before"}>
                Restore original
              </MenuItem>
            </>
          )}
        </MenuContent>
      </Menu>
      {wide && ((canSend || status === "applying") && !choice) && (
        <Button onClick={send} busy={busy === "send" || status === "applying"} disabled={!!working || dirty} title={`Back up the current thumbnail and upload this card${server().canLock ? " and lock it" : ""}`}>
          {sendText}
        </Button>
      )}
      {(wide || dirty) && saveButton}
      {wide && mainButton()}
    </>
  );

  const odd = status === "stale" && !detail.card.plex_change && others.find((o) => o.state === "stale");
  const stateNow = choice ? "Pick a card" : odd ? `Changed in ${odd.name}` : (STATUS_TEXT[status] ?? status);
  const statusPart = (
    <>
      <span role="status" className={cx("shrink-0 text-xs font-semibold empty:absolute", said === "Saved" ? "text-approved" : "text-muted")}>
        {said}
      </span>
      {v && !said && (
        <span title={v.layout_source === "vision_model" ? `Placed by ${v.model_used ?? "your AI model"}` : v.layout_source === "user" ? "Edited by hand" : "Placed by built-in rules"} className="hidden shrink-0 text-xs text-muted sm:inline">
          {sourceLabel(v.layout_source)}
        </span>
      )}
      {(wide || !said) && <span title={stateNow} className={cx("min-w-0 truncate rounded-full border border-edge px-2.5 py-0.5 text-xs", !wide && dirty ? "max-w-[25%]" : "max-w-36")}>{stateNow}</span>}
    </>
  );

  const picture =
    doc && realSize ? (
      <div className={cx(!wide && "max-h-[calc(45dvh/var(--view-zoom))] min-h-0 overflow-y-auto px-4 md:px-7")}>
        <RealSize doc={doc} sources={sources} />
      </div>
    ) : (
      // As wide as there's room for; when the window is short, only as wide as its height allows.
      <div className={cx("flex justify-center", wide ? "[container-type:size] aspect-video min-h-[220px] w-full" : "shrink-0")}>
        <div className={cx("relative aspect-video", wide ? "w-[min(100cqw,calc(100cqh*16/9))]" : "w-full max-w-[calc(45dvh/var(--view-zoom)*16/9)] md:max-w-[calc(min(45dvh/var(--view-zoom),100dvh/var(--view-zoom)-460px)*16/9)] min-w-[min(100%,320px)] [&>div:first-child]:rounded-none")}>
          {doc ? (
            <CardStage doc={doc} sources={sources} faces={check?.faces ?? v?.analysis?.faces ?? []} showFaces={showFaces} onChange={onStageChange} editable={!locked && !pending} />
          ) : (
            <div className="flex aspect-video w-full flex-col items-center justify-center gap-3 rounded-lg bg-raised text-sm text-muted">
              {working ? <span className="flex items-center gap-3"><Spinner /> Laying out…</span> : "No layout yet"}
              {!working && (
                <Button onClick={() => relayout()} busy={busy === "relayout"} disabled={!!busy} className="bg-hover text-text">
                  Lay out this card
                </Button>
              )}
            </div>
          )}
          {inset && original && (
            <div className="pointer-events-none absolute top-3 right-3 w-[24%] overflow-hidden rounded-md border border-line shadow-lg">
              <img src={original} alt="" className="aspect-video w-full object-cover" />
              <span className="absolute bottom-1 left-1 rounded bg-label/80 px-1.5 py-0.5 text-[10px] text-on-label first-letter:uppercase">{originalName}</span>
            </div>
          )}
          {working && doc && (
            <span className="absolute top-3 left-3 flex items-center gap-2 rounded-full bg-label/80 px-3 py-1.5 text-xs text-on-label">
              <Spinner /> {STATUS_TEXT[status]}…
            </span>
          )}
        </div>
      </div>
    );

  const messages = (notice || error) && (
    <div ref={messageBox} className="flex shrink-0 flex-col gap-2">
      {notice && <Banner tone="info" title={notice} />}
      {error && <Banner tone="error" title={error} />}
    </div>
  );

  const stills = doc && (
    <Stills
      stills={detail.stills}
      inUse={stillOf(doc)}
      savedStill={v?.still_id ?? null}
      disabled={locked}
      busy={busy}
      wrap={!wide}
      onPick={(id) => draft({ still_id: id, zone: "auto" })}
      onDelete={deleteStill}
      onFresh={freshTmdb}
      onServer={plexStills}
      onFrames={videoFrames}
      onPickFrame={() => setPicking(true)}
      onUpload={uploadStill}
      onRelayout={() => relayout()}
      onAskAi={askAi}
    />
  );

  const notes = cardNotes({ detail, check, dirty });
  const textPart = doc && (
    <TextSettings
      doc={doc}
      check={check}
      title={titleText}
      onTitle={typeText("title")}
      disabled={textLocked}
      drawing={drawing}
      onZone={(zone) => draft({ zone })}
      onScrim={(scrim) => draft({ scrim })}
      onStrength={setStrength}
      onLetterShadow={setLetterShadow}
      faces={realSize ? null : { shown: showFaces, onShow: setShowFaces }}
      before={original && !realSize ? { name: `Show ${originalName}`, shown: inset, onShow: setInset } : null}
    />
  );
  const versionsPart = doc && <Versions detail={detail} doc={doc} disabled={!!busy || !!working} onUse={useVersion} onCompare={(left) => setComparing({ left })} />;
  const own = Object.keys(overrides).length;
  const elsewhere = serversLine(detail);
  const rows = (
    <>
      {doc && <OpenRow row="style" name={DEEPER.style} value={own ? `${own} changed` : "Show's style"} onOpen={() => setDeeper("style")} />}
      {wide && doc && <OpenRow row="versions" name={DEEPER.versions} value={detail.versions.length} onOpen={() => setDeeper("versions")} />}
      {wide && doc && <OpenRow row="export" name={DEEPER.export} onOpen={() => setDeeper("export")} />}
      {others.length > 0 && <OpenRow row="servers" name={DEEPER.servers} value={elsewhere.text} tone={elsewhere.tone} onOpen={() => setDeeper("servers")} />}
    </>
  );
  const deeperPart = deeper && (deeper !== "style" || doc) && (
    <>
      <BackRow name={DEEPER[deeper]} onBack={goBack} />
      {deeper === "style" && (
        <EpisodeStyle style={detail.style} overrides={overrides} label={labelText} onLabel={typeText("label")} disabled={textLocked} artShown={artShown} showId={ep.show_id} onChange={changeStyle} onPromote={promote} />
      )}
      {deeper === "versions" && versionsPart}
      {deeper === "export" && <ExportCard cardId={detail.card.id} />}
      {deeper === "servers" && <OtherServers detail={detail} disabled={!!working || !!busy} dirty={dirty} onKeep={keepTheirs} onSendAgain={sendOursAgain} onUseOurs={useOursThere} />}
    </>
  );

  const panel = (
    <div className="flex min-h-full flex-col gap-5 px-5 pt-5">
      {deeperPart || (
        <>
          {doc && (
            <Segmented
              label="Card size"
              value={realSize ? "real" : "large"}
              onChange={(size) => setRealSize(size === "real")}
              options={[
                { value: "large", label: "Large" },
                { value: "real", label: "Real size" },
              ]}
              className="[&>button]:flex-1"
            />
          )}
          {notes}
          {textPart}
          <div className="sticky bottom-0 flex flex-col bg-ground pb-3">{rows}</div>
        </>
      )}
    </div>
  );

  const sheet = (
    <>
      <Segmented
        label="Settings"
        value={tab}
        onChange={(to) => {
          setTab(to);
          setDeeper(null);
        }}
        options={[
          { value: "text", label: "Text", dot: notes.length > 0 ? "worth a look" : undefined },
          { value: "still", label: "Still" },
          { value: "versions", label: "Versions" },
        ]}
        className="mx-4 shrink-0 md:mx-7 [&>button]:flex-1"
      />
      <div key={`${tab}-${deeper}`} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4 md:px-7">
        {messages}
        {deeperPart ||
          (tab === "text" ? (
            <>
              {notes}
              {textPart}
              <div className="flex flex-col">{rows}</div>
            </>
          ) : !doc ? (
            <p className="text-sm text-muted">Lay out this card first.</p>
          ) : tab === "still" ? (
            stills
          ) : (
            <>
              {versionsPart}
              <ExportCard cardId={detail.card.id} />
            </>
          ))}
      </div>
      <div className="sticky bottom-0 flex shrink-0 items-center gap-2 border-t border-line bg-surface px-4 pt-3 pb-[calc(env(safe-area-inset-bottom)+12px)] md:px-7">
        <Button onClick={() => go(prevId)} disabled={prevId == null} aria-label="Previous episode" className="size-12 shrink-0 px-0">
          <ChevronLeft className="size-4" aria-hidden />
        </Button>
        {mainButton("h-12 min-w-0 flex-1 px-2 text-[15px]")}
        <Button onClick={() => go(nextId)} disabled={nextId == null} aria-label="Next episode" className="size-12 shrink-0 px-0">
          <ChevronRight className="size-4" aria-hidden />
        </Button>
      </div>
    </>
  );

  return (
    <>
      <CardShell episode={ep} backHref={backHref} backLabel={backLabel} status={statusPart} actions={actions} strip={stripPart} panel={panel} sheet={sheet} lifted={lifted} onLift={setLifted}>
        {picture}
        {wide && messages}
        {wide && stills}
      </CardShell>
      {picking && <FramePicker episodeId={ep.id} subtitle={subtitle} onClose={() => setPicking(false)} onPicked={(id, stills) => framePicked(id, stills as CardDetail["stills"])} />}
      {comparing && (
        <CompareVersions
          cardId={detail.card.id}
          versions={detail.versions}
          currentId={current}
          appliedId={detail.card.applied_version_id}
          startId={comparing.left}
          subtitle={subtitle}
          busy={busy === "version"}
          onUse={useVersion}
          onClose={() => setComparing(null)}
        />
      )}
      {keysShown && <ShortcutsDialog onClose={() => setKeysShown(false)} />}
    </>
  );
}

function sameOverrides(a: StyleOverrides, b: StyleOverrides): boolean {
  const ka = Object.keys(a).sort();
  const kb = Object.keys(b).sort();
  return ka.length === kb.length && ka.every((k, i) => k === kb[i] && a[k as keyof StyleOverrides] === b[k as keyof StyleOverrides]);
}

const seasonName = (n: number) => (n === 0 ? "Specials" : `Season ${n}`);

function seasonStrip(show: ShowDetailResponse | null, detail: CardDetail | null): StripItem[] {
  const season = show?.seasons.find((s) => s.season === detail?.episode.season);
  return (season?.episodes ?? [])
    .filter((e) => e.card_id)
    .map((e) => ({ card_id: e.card_id!, version_id: e.version_id, title: e.title, season: e.season, number: e.number, status: e.status, thumb: showsArtist(e) ? e.thumb : null }));
}

/** /cards/:id — the editor with the episode's season as the strip. */
export function EditorPage({ cardId }: { cardId: number }) {
  const [detail, setDetail] = useState<CardDetail | null>(null);
  const [show, setShow] = useState<ShowDetailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let here = true; // false once another card is shown: a late answer isn't about that one
    setError(null);
    (async () => {
      try {
        const d = await api.get<CardDetail>(`/api/cards/${cardId}`);
        if (!here) return;
        setDetail(d);
        if (show?.show.id === d.episode.show_id) return;
        const itsShow = await api.get<ShowDetailResponse>(`/api/shows/${d.episode.show_id}`);
        if (here) setShow(itsShow);
      } catch (e) {
        if (here) setError(e instanceof ApiError ? e.message : "Couldn't load the card.");
      }
    })();
    return () => {
      here = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cardId]);

  const refreshShow = useCallback(async () => {
    if (!detail) return show;
    const fresh = await api.get<ShowDetailResponse>(`/api/shows/${detail.episode.show_id}`).catch(() => show);
    setShow((cur) => (!fresh || (cur && cur.show.id !== fresh.show.id) ? cur : fresh)); // on another show's card by now
    return fresh;
  }, [detail, show]);

  const strip: StripItem[] = useMemo(() => seasonStrip(show, detail), [show, detail]);
  const seasons = useMemo(
    () =>
      (show?.seasons ?? []).flatMap((s): SeasonChoice[] => {
        const first = s.episodes.find((e) => e.card_id);
        return first ? [{ season: s.season, label: seasonName(s.season), card_id: first.card_id! }] : [];
      }),
    [show],
  );

  if (error)
    return (
      <div className="flex flex-col gap-4 p-4 md:p-8 xl:p-10">
        <Link href="/" className="self-start text-sm font-semibold hover:underline">
          Back to Library
        </Link>
        <Banner tone="error" title={error} />
      </div>
    );

  return (
    <CardWorkspace
      cardId={cardId}
      strip={strip}
      stripTitle={detail ? seasonName(detail.episode.season) : "Season"}
      seasons={seasons}
      onGo={(id) => navigate(`/cards/${id}`)}
      onApproved={async () => {
        // Next card still waiting in this season: later episodes first, then earlier ones skipped on the way.
        // None left: the season is done, so go to Review, where approved cards are sent.
        const fresh = seasonStrip(await refreshShow(), detail);
        if (window.location.pathname !== `/cards/${cardId}`) return; // gone somewhere else meanwhile
        const waiting = (s: StripItem) => s.card_id !== cardId && !["approved", "applied", "applying", "artist"].includes(s.status);
        const i = fresh.findIndex((s) => s.card_id === cardId);
        const next = fresh.slice(i + 1).find(waiting) ?? fresh.slice(0, Math.max(i, 0)).find(waiting);
        navigate(next ? `/cards/${next.card_id}` : "/review");
      }}
      onChanged={refreshShow}
      backHref={detail ? `/shows/${detail.episode.show_id}?season=${detail.episode.season}` : "/"}
      backLabel={detail?.episode.show_title ?? "Library"}
    />
  );
}
