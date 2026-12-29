// Card editor, layout "C · Season flow": the Plex thumbnail and the new card side by side, one
// settings bar, and a strip of the season's episodes (← → to move, A to approve and go on).
// "More settings" opens layers, text, stills, versions and the reasons for the layout.
// The Review page uses the same workspace with the review list as its strip.

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { motionOk } from "../a11y";
import {
  aiCostText,
  api,
  REPLACED_BY,
  ApiError,
  cardImage,
  epLabel,
  CHECK_HINT,
  checkFlags,
  flagText,
  placementWhyNot,
  plexImage,
  type CardCheck,
  type CardDetail,
  type CardOnServer,
  type CardDraft,
  type CardStyle,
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
import { clone, sameDoc, scrimOf, textLayer, ZONE_NAMES, ZONES } from "../card/edit";
import { loadDocFonts } from "../card/render";
import { fontBook, loadArt, loadIcon, loadImage, stillCanvasUrl, stillOf } from "../card/sources";
import { Link, navigate, useAskBeforeLeaving } from "../router";
import { asking, Banner, Button, cx, Key, Spinner } from "../ui";
import { server, sendNote } from "../server";
import { formatDateTime } from "../time";
import { showsArtist } from "../artist";
import { PickCard } from "./PickCard";
import { ArtistCardPage } from "./ArtistCard";
import { ViewSwitch } from "./SeasonGrid";

export type StripItem = {
  card_id: number;
  version_id: number | null;
  title: string;
  season: number;
  number: number | null;
  status: string;
  show_title?: string;
  /** The server's picture, where that's the artist's card. */
  thumb?: string | null;
};

const SCRIMS: { value: string; label: string }[] = [
  { value: "vignette", label: "Soft oval" },
  { value: "gradient", label: "Corner gradient" },
  { value: "soft", label: "Soft side" },
  { value: "none", label: "None" },
];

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

/** What another server has of this card (the "Also on" line). */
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
function stateText(o: CardOnServer, version: number | null): string {
  const st = stateOf(o, version);
  if (st === "covered") return `gets the ${o.covered_by} card`;
  if (o.off) return "not updated there any more";
  if (o.held && (st === "unsent" || st === "old" || st === "failed")) return "waits until you check its library mapping";
  return o.copies > 1 ? `${SERVER_STATE[st].text} (${o.copies} copies)` : SERVER_STATE[st].text;
}

function stateOf(o: CardOnServer, version: number | null): OtherState {
  if (!o.found) return o.covered_by ? "covered" : "missing";
  if (o.state === "") return "unsent";
  return o.state === "sent" && version != null && o.sent_version_id !== version ? "old" : o.state;
}

function isTyping(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null;
  return !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
}

function sourceLabel(source: string | undefined | null): string {
  return source === "vision_model" ? "AI" : source === "user" ? "Edited" : "Rules";
}

type Props = {
  cardId: number;
  strip: StripItem[];
  stripTitle: string;
  /** Review: the original is a small inset on the card instead of a second picture. */
  review?: boolean;
  onGo: (cardId: number) => void;
  /** Called after A (approve) or picking a card (`use`, when the server had an artist's); the page decides what comes next. */
  onApproved: (cardId: number, use?: "artist" | "frametxt") => void;
  onChanged?: () => void;
  backHref: string;
  backLabel: string;
  /** Review: switch to the card's whole season (the switch and G). */
  onSeason?: () => void;
};

export function CardWorkspace({ cardId, strip, stripTitle, review = false, onGo, onApproved, onChanged, backHref, backLabel, onSeason }: Props) {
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
  const [more, setMore] = useState(false);
  const [showFaces, setShowFaces] = useState(false);
  const [inset, setInset] = useState(true);
  const [realSize, setRealSize] = useState(false);
  // Compare versions: open, with the version to put on the left (undefined: the one before)
  const [comparing, setComparing] = useState<{ left?: number } | null>(null);
  const [picking, setPicking] = useState(false);
  // With an artist's card to pick or not, the editor only opens when asked for.
  const [editing, setEditing] = useState(false);
  const [titleText, setTitleText] = useState("");
  const [labelText, setLabelText] = useState("");
  // What the card started with, so a draft only overrides what was actually changed.
  const initial = useRef({ title: "", label: "" });
  const [scrimChoice, setScrimChoice] = useState<string | undefined>(undefined);
  // This episode's own title style changes. Each document remembers the overrides it was drawn with,
  // so undo/redo bring the matching style back.
  const [overrides, setOverrides] = useState<StyleOverrides>({});
  const [savedOverrides, setSavedOverrides] = useState<StyleOverrides>({});
  const docStyle = useRef(new WeakMap<CardDoc, StyleOverrides>());
  const styleTimer = useRef<number | undefined>(undefined);

  const dirty = !!doc && !!saved && (!sameDoc(doc, saved) || !sameOverrides(overrides, savedOverrides));
  const aside = detail?.card.status === "artist" && !!detail.artist; // the artist's card is there, FrameTxt's stepped aside
  const choice = detail?.artist?.pick ? detail.artist : null; // pick one
  const working = detail && ["queued", "generating", "applying", "restoring"].includes(detail.card.status);

  // -- loading ---------------------------------------------------------------------------

  const load = useCallback(async () => {
    try {
      const d = await api.get<CardDetail>(`/api/cards/${cardId}`);
      setDetail(d);
      const layers = d.version?.layers ?? null;
      setSaved(layers);
      setDoc(layers);
      setPast([]);
      setFuture([]);
      setError(null);
      const t = (layers && textLayer(layers, "title")?.text) ?? d.episode.title;
      const l = (layers && textLayer(layers, "label")?.text) ?? "";
      initial.current = { title: t, label: l };
      setTitleText(t);
      setLabelText(l);
      setScrimChoice(undefined);
      const ov = d.style?.overrides ?? {};
      setOverrides(ov);
      setSavedOverrides(ov);
      if (layers) docStyle.current.set(layers, ov);
      return d;
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't load the card.");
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
    load();
  }, [load]);

  // Poll while the card is being laid out again (L, fresh stills).
  useEffect(() => {
    if (!working) return;
    const t = window.setTimeout(load, 2000);
    return () => window.clearTimeout(t);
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
        .then(setCheck)
        .catch(() => undefined);
    }, 300);
    return () => window.clearTimeout(t);
  }, [doc, cardId]);

  // -- editing ---------------------------------------------------------------------------

  const commit = useCallback(
    (next: CardDoc, nextOverrides: StyleOverrides = overrides) => {
      if (doc) setPast((p) => [...p.slice(-49), doc]);
      setFuture([]);
      docStyle.current.set(next, nextOverrides);
      setDoc(next);
      setOverrides(nextOverrides);
    },
    [doc, overrides],
  );

  /** Show a document from the history, with the style overrides it was drawn with. */
  const showDoc = (next: CardDoc) => {
    setDoc(next);
    setOverrides(docStyle.current.get(next) ?? overrides);
  };

  // While dragging the document changes on every frame; history gets one entry per drag.
  const dragBase = useRef<CardDoc | null>(null);
  const onStageChange = (next: CardDoc, done: boolean) => {
    docStyle.current.set(next, overrides);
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
    if (!past.length || !doc) return;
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
    setBusy(what);
    setError(null);
    setNotice(null);
    try {
      return await fn();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong.");
      return undefined;
    } finally {
      setBusy(null);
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

  const scrim = doc ? scrimOf(doc) : undefined;
  const title = doc ? textLayer(doc, "title") : undefined;
  const artLayer = doc?.layers.find((l) => l.type === "art");
  const artShown = !!artLayer && !artLayer.hidden;

  /** Lay the card out again with the built-in rules (no AI call), keeping the other choices. */
  const draft = async (opts: { zone?: string; still_id?: number; scrim?: string; style?: StyleOverrides }) => {
    if (!doc) return;
    if (opts.scrim) setScrimChoice(opts.scrim);
    const t = titleText.trim();
    const l = labelText.trim();
    const body = {
      zone: opts.zone ?? doc.zone ?? "auto",
      still_id: opts.still_id ?? stillOf(doc) ?? undefined,
      scrim: opts.scrim ?? scrimChoice,
      title: t && t !== initial.current.title ? t : undefined,
      label: l && l !== initial.current.label ? l : undefined,
      style: opts.style ?? overrides,
    };
    const d = await run("draft", () => api.post<CardDraft>(`/api/cards/${cardId}/draft`, body));
    if (d) {
      commit(d.doc, d.style_overrides);
      setCheck(d.check);
    }
  };

  /** Change this episode's title style: the picker shows it at once, the card is redrawn a moment later. */
  const changeStyle = (next: StyleOverrides) => {
    setOverrides(next);
    window.clearTimeout(styleTimer.current);
    styleTimer.current = window.setTimeout(() => draft({ style: next }), 350);
  };

  const shownCard = useRef<number | null>(null); // null once the editor is closed
  useEffect(() => {
    shownCard.current = cardId;
    return () => {
      shownCard.current = null;
    };
  }, [cardId]);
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
    if (!(await saveLatest.current())) return; // with what was changed while the count loaded
    const r = await run("promote", () => api.post<{ queued: { queued: number } | null }>(`/api/cards/${cardId}/style/promote`, { keys: [key] }));
    if (r) {
      await load();
      onChanged?.();
      setNotice(`The show's title style is updated. ${r.queued?.queued ?? 0} episodes are being laid out again.`);
    }
  };

  const setScrimOpacity = (opacity: number) => {
    if (!doc) return;
    const next = clone(doc);
    const s = next.layers.find((l): l is ScrimLayer => l.type === "scrim");
    if (s) s.opacity = Math.round(opacity * 100) / 100;
    commit(next);
  };

  const setLetterShadow = (on: boolean) => {
    if (!doc) return;
    const next = clone(doc);
    for (const l of next.layers) if (l.type === "text" && (l.id === "title" || l.id === "label")) (l as TextLayer).shadow = on ? { ...GENTLE_SHADOW } : null;
    commit(next);
  };

  const save = async (): Promise<boolean> => {
    if (!doc) return false;
    if (!dirty) return true;
    const d = await run("save", () => api.post<CardDetail>(`/api/cards/${cardId}/versions`, { doc, style_overrides: overrides }));
    if (!d) return false;
    setDetail(d);
    const layers = d.version?.layers ?? doc;
    const ov = d.style?.overrides ?? overrides;
    docStyle.current.set(layers, ov);
    setSaved(layers);
    setDoc(layers);
    setOverrides(ov);
    setSavedOverrides(ov);
    setPast([]);
    setFuture([]);
    setEditing(false); // back to the choice, if there is one
    onChanged?.();
    return true;
  };

  saveLatest.current = save;

  const approve = async () => {
    if (!detail?.version || working || choice || aside) return;
    if (!(await save())) return;
    const ok = await run("approve", () => api.post(`/api/cards/${cardId}/approve`));
    if (ok) {
      onChanged?.();
      onApproved(cardId);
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
    onApproved(cardId, use);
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

  /** The whole-season view, from the G key or the switch at the top. */
  const toSeason = async () => {
    if (onSeason && (await confirmLeave())) onSeason();
  };

  // Links and quick search ask too. In a new tab nothing here is lost, so that asks nothing.
  useAskBeforeLeaving(dirty ? confirmLeave : null);

  const go = async (id: number | undefined) => {
    if (id == null || id === cardId || !(await confirmLeave())) return;
    onGo(id);
  };

  const relayout = async (opts: { refresh_tmdb?: boolean; ai?: boolean } = {}) => {
    if (!detail || !(await confirmLeave())) return;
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
    if (!r) return;
    setDetail((d) => (d ? { ...d, stills: r.stills } : d));
    const current = stillOf(doc);
    const pick = r.added[0] ?? r.tmdb.find((id) => id !== current);
    if (pick != null) {
      await draft({ still_id: pick, zone: "auto" });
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
    if (!r) return;
    setDetail((d) => (d ? { ...d, stills: r.stills } : d));
    const current = stillOf(doc);
    const pick = r.added[0] ?? r.plex.find((id) => id !== current);
    if (pick != null) {
      await draft({ still_id: pick, zone: "auto" });
      const n = r.plex.length;
      setNotice(`${n} still${n === 1 ? "" : "s"} from ${server().label} in the strip; one is on the card now. Save to keep it.`);
    } else setNotice(`${r.reason ?? `${server().label} has no other thumbnails for this episode.`} You can upload your own still instead.`);
  };

  /** Frames grabbed from the episode's video file under /media: the best new one goes on the card. */
  const videoFrames = async () => {
    if (!detail || !doc) return;
    const r = await run("frames", () =>
      api.post<{ added: number[]; frames: number[]; reason: string | null; stills: CardDetail["stills"] }>(`/api/episodes/${detail.episode.id}/stills/frames`),
    );
    if (!r) return;
    setDetail((d) => (d ? { ...d, stills: r.stills } : d));
    if (r.added.length) {
      const score = (id: number) => r.stills.find((s) => s.id === id)?.quality ?? 0;
      const best = [...r.added].sort((a, b) => score(b) - score(a))[0];
      await draft({ still_id: best, zone: "auto" });
      const n = r.added.length;
      setNotice(`${n} new frame${n === 1 ? "" : "s"} from the video in the strip; the clearest is on the card now. Save to keep it, or click "Video frames" again for other moments.`);
    } else setNotice(r.reason ?? "No new frames came from the video.");
  };

  /** Your own still: added to the episode and put on the card. */
  const uploadStill = async (file: File) => {
    if (!detail) return;
    const r = await run("upload", () => api.upload<{ still_id: number; stills: CardDetail["stills"] }>(`/api/episodes/${detail.episode.id}/stills/upload`, file));
    if (!r) return;
    setDetail((d) => (d ? { ...d, stills: r.stills } : d));
    await draft({ still_id: r.still_id, zone: "auto" });
    setNotice("Your still is on the card now. Save to keep it.");
  };

  /** A frame picked from the video: it joins the strip and goes on the card. */
  const framePicked = async (stillId: number, stills: CardDetail["stills"]) => {
    setPicking(false);
    setDetail((d) => (d ? { ...d, stills } : d));
    await draft({ still_id: stillId, zone: "auto" });
    setNotice("The frame you picked is on the card now. Save to keep it.");
  };

  const deleteStill = async (id: number) => {
    if (!(await confirm({ title: "Delete this still?", text: "FrameTxt won't offer or download it again for this episode.", action: "Delete still", danger: true }))) return;
    const r = await run("delete", () => api.del<{ stills: CardDetail["stills"] }>(`/api/stills/${id}`));
    if (r) setDetail((d) => (d ? { ...d, stills: r.stills } : d));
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
    if (isTyping(e) || e.altKey || asking()) return;
    const mod = e.ctrlKey || e.metaKey;
    const k = e.key.toLowerCase();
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
    if (mod && k === "z") {
      e.preventDefault();
      if (e.shiftKey) redo();
      else undo();
    } else if (mod && k === "y") {
      e.preventDefault();
      redo();
    } else if (mod && k === "s") {
      e.preventDefault();
      save();
    } else if (mod) {
      return;
    } else if (busy) {
      return;
    } else if (k === "a") approve();
    else if (k === "l") relayout();
    else if (k === "s") nextStill();
    else if (k === "t") freshTmdb();
    else if (k === "e") setMore((m) => !m);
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

  const ep = detail?.episode;
  const v = detail?.version;
  const contrast = check?.contrast;
  const letterShadow = !!title?.shadow;

  if (!detail) {
    return (
      <div className="flex flex-col gap-4 p-4 md:p-8 xl:p-10">
        {error ? <Banner tone="error" title={error} /> : <span className="flex items-center gap-3 text-sm text-muted"><Spinner /> Loading…</span>}
      </div>
    );
  }

  // Once a card is on Plex, "Plex now" is that card: show the backed-up original instead.
  // With an artist's card to pick or not, the picture to compare with is theirs.
  const theirs = !!detail.artist?.covers || !!choice;
  const original = ep?.has_original && !theirs ? `/api/episodes/${ep.id}/original?w=960` : ep?.thumb ? plexImage(ep.thumb, 960, 540) : undefined;
  const status = detail.card.status;
  const onPlex = detail.card.applied_version_id != null;
  const others = detail.card.servers ?? [];
  // Another server still needs this version (added later, a failed send, or replaced there)
  const othersNeed = status === "applied" && detail.card.applied_version_id === detail.card.current_version_id && others.some((o) => o.found && !o.off && !o.held && !["sent", "kept", "artist"].includes(stateOf(o, detail.card.current_version_id)));
  const canSend = status === "approved" || ((status === "stale" || status === "taken_over") && onPlex) || othersNeed;
  const change = detail.card.plex_change;
  // Not on the main server any more, but another one still has FrameTxt's card (a problem there, or an artist's card came back here)
  const leftElsewhere = !onPlex && detail.card.restorable;

  if (aside)
    return (
      <ArtistCardPage
        detail={detail}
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
        view={onSeason && <ViewSwitch onSeason={onSeason} />}
        others={others.map((o) => ({ id: o.server_id, name: o.name, text: stateText(o, detail.card.current_version_id) }))}
        strip={
          <>
            <span className="label-caps">
              {stripTitle} {index >= 0 && <span className="text-muted">· {index + 1} of {strip.length}</span>}
            </span>
            <Strip items={strip} current={cardId} onPick={(id) => go(id)} />
          </>
        }
      />
    );

  /** Back to the choice without saving. */
  const stopEditing = async () => {
    if (!(await confirmLeave())) return;
    if (dirty) await load();
    setEditing(false);
  };

  /** At the top, and in the phone's bar. */
  const mainButton = (className: string) =>
    choice ? (
      <Button variant="primary" onClick={stopEditing} disabled={!!busy} title="Go back to picking a card" className={className}>
        Back to the choice
      </Button>
    ) : (
      <Button variant="primary" onClick={approve} disabled={!v || !!working} busy={busy === "approve"} title="Approve and go to the next episode (A)" className={className}>
        Approve and next
      </Button>
    );

  return (
    <div className="flex flex-col gap-5 px-4 py-5 md:px-8 md:py-8 xl:px-10">
      {picking && ep && (
        <FramePicker
          episodeId={ep.id}
          subtitle={`${ep.show_title} · ${epLabel(ep.season, ep.number)} · ${ep.title}`}
          onClose={() => setPicking(false)}
          onPicked={(id, stills) => framePicked(id, stills as CardDetail["stills"])}
        />
      )}
      {comparing && ep && (
        <CompareVersions
          cardId={detail.card.id}
          versions={detail.versions}
          currentId={detail.card.current_version_id}
          appliedId={detail.card.applied_version_id}
          startId={comparing.left}
          subtitle={`${ep.show_title} · ${epLabel(ep.season, ep.number)} · ${ep.title}`}
          busy={busy === "version"}
          onUse={useVersion}
          onClose={() => setComparing(null)}
        />
      )}
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1.5">
          <Link href={backHref} className="text-xs text-muted hover:text-text">
            ← {backLabel}
          </Link>
          <span className="font-mono text-xs text-muted">
            {ep?.show_title} · {ep && epLabel(ep.season, ep.number)}
          </span>
          <h1 className="font-display truncate text-[32px] leading-9 font-extrabold tracking-[-0.03em]">{ep?.title}</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {onSeason && <ViewSwitch onSeason={toSeason} />}
          {v && (
            <span
              title={v.layout_source === "vision_model" ? `Placed by ${v.model_used ?? "your AI model"}` : v.layout_source === "user" ? "Edited by hand" : "Placed by built-in rules"}
              className={cx(
                "rounded px-2 py-1 font-mono text-[10px] tracking-wider uppercase",
                v.layout_source === "vision_model" ? "bg-accent text-on-accent" : "border border-line text-muted",
              )}
            >
              {sourceLabel(v.layout_source)}
            </span>
          )}
          <span className="rounded-full border border-line px-3 py-1 text-xs">
            {choice
              ? "Pick a card"
              : status === "stale" && !change && others.some((o) => o.state === "stale")
              ? `Changed in ${others.find((o) => o.state === "stale")?.name}`
              : (STATUS_TEXT[status] ?? status)}
          </span>
          <Button variant="ghost" onClick={undo} disabled={!past.length} title="Undo (Ctrl+Z)" className="px-2.5">
            Undo
          </Button>
          <Button variant="ghost" onClick={redo} disabled={!future.length} title="Redo (Ctrl+Shift+Z)" className="px-2.5">
            Redo
          </Button>
          <Button onClick={save} disabled={!dirty} busy={busy === "save"} title="Save as a new version (Ctrl+S)">
            Save
          </Button>
          {detail.card.restorable && !choice && status !== "restoring" && (
            <Button variant="ghost" onClick={restore} busy={busy === "restore"} disabled={!!working} title={`Put the original thumbnail back${server().canLock ? " and unlock it" : ""}`}>
              Restore original
            </Button>
          )}
          {((canSend && !choice) || status === "applying") && (
            <Button onClick={send} busy={busy === "send" || status === "applying"} disabled={!!working || dirty} title={`Back up the current thumbnail and upload this card${server().canLock ? " and lock it" : ""}`}>
              {status === "applying" ? "Sending…" : onPlex ? "Send again" : `Send to ${server().label}`}
            </Button>
          )}
          {mainButton("max-md:hidden")}
        </div>
      </div>

      {/* Phone: approve and move between episodes from a bar above the tabs, in reach of a thumb */}
      <div className="sticky bottom-[calc(var(--tabbar,60px)+env(safe-area-inset-bottom)+10px)] z-30 order-last flex items-center gap-2 md:hidden">
        <Button onClick={() => go(prevId)} disabled={prevId == null} aria-label="Previous episode" className="h-12 w-12 shrink-0 px-0 text-lg shadow-lg">
          ‹
        </Button>
        {mainButton("h-12 flex-1 text-[15px] shadow-lg")}
        <Button onClick={() => go(nextId)} disabled={nextId == null} aria-label="Next episode" className="h-12 w-12 shrink-0 px-0 text-lg shadow-lg">
          ›
        </Button>
      </div>

      {change && !choice && (status === "stale" || status === "taken_over") && (
        <div className="flex flex-col gap-1 rounded-lg border border-stale/40 bg-stale/10 px-4 py-3">
          <span className="text-sm font-semibold text-stale">
            {status === "taken_over" ? `Replaced on ${server().label} ${change.times} times` : `Changed in ${server().label} since it was sent`}
          </span>
          <span className="text-xs leading-5 text-text">
            {REPLACED_BY[change.source] ?? REPLACED_BY.unknown}
            {change.provider && change.source !== "another_app" ? ` (${change.provider})` : ""}.{" "}
            {status === "taken_over"
              ? "FrameTxt stopped sending it back to review so the two apps don't keep taking turns. Turn off episode thumbnails for this show in the other app, then send it again."
              : "Sending it again puts this card back. If another app keeps replacing it, turn that off in the other app first."}
          </span>
        </div>
      )}

      {others.length > 0 && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
          <span>Also on</span>
          {others.map((o) => (
            <span key={o.server_id} className={cx(SERVER_STATE[stateOf(o, detail.card.current_version_id)].tone)}>
              <b className="font-semibold text-text">{o.name}</b> · {stateText(o, detail.card.current_version_id)}
              {(o.state === "stale" || o.state === "taken_over") && !o.off && onPlex && (
                <button type="button" onClick={() => keepTheirs(o)} disabled={!!working || !!busy} className="ml-2 font-semibold text-text hover:underline disabled:opacity-50" title={`Keep the picture ${o.name} shows now and stop sending this card there`}>
                  Keep theirs
                </button>
              )}
              {o.state === "artist" && !o.off && !o.held && status === "applied" && detail.card.applied_version_id === detail.card.current_version_id && (
                <button type="button" onClick={() => useOursThere(o)} disabled={!!working || !!busy || dirty} className="ml-2 font-semibold text-text hover:underline disabled:opacity-50" title={`Replace the artist's card on ${o.name}`}>
                  Use FrameTxt's card
                </button>
              )}
              {o.state === "kept" && !o.off && !o.held && onPlex && !choice && (
                <button type="button" onClick={() => sendOursAgain(o)} disabled={!!working || !!busy || dirty} className="ml-2 font-semibold text-text hover:underline disabled:opacity-50" title={`Put this card back on ${o.name}`}>
                  Send ours again
                </button>
              )}
            </span>
          ))}
          {others
            .filter((o) => (stateOf(o, detail.card.current_version_id) === "failed" && o.error) || (leftElsewhere && o.error))
            .map((o) => (
              <span key={`why-${o.server_id}`} className="basis-full leading-5 text-failed">
                {o.name}: {o.error}
              </span>
            ))}
        </div>
      )}

      {v && !dirty && checkFlags(v.flags).length > 0 && (
        <div className="flex flex-col gap-1.5 rounded-lg border border-stale/40 bg-stale/10 px-4 py-3">
          <span className="text-sm font-semibold text-stale">
            {["approved", "applied"].includes(detail.card.status) ? "Flagged when it was laid out" : choice ? "Worth a look before you use it" : "Worth a look before you approve"}
          </span>
          <ul className="flex flex-col gap-1 text-xs leading-5 text-text">
            {checkFlags(v.flags).map((f) => (
              <li key={f}>
                <span className="font-semibold">{flagText(f)}.</span> {CHECK_HINT[f]}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Original and new */}
      <div className={cx("grid gap-4", review ? "grid-cols-1" : "grid-cols-1 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.7fr)]")}>
        {/* Narrow screens: the new card first, the server's picture under it */}
        {!review && (
          <div className="order-2 flex flex-col gap-2 lg:order-none">
            <span className="label-caps">{theirs ? "The artist's card" : ep?.has_original ? "Original (backed up)" : `${server().label} now`}</span>
            <div className="aspect-video w-full overflow-hidden rounded-lg bg-raised">
              {original ? <img src={original} alt="" className="h-full w-full object-cover" /> : <div className="flex h-full items-center justify-center text-xs text-muted">No thumbnail in {server().label}</div>}
            </div>
          </div>
        )}
        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between">
            <span className="label-caps">{dirty ? "New card · not saved" : "New card"}</span>
            <div className="flex items-center gap-3">
              {review && original && !realSize && (
                <button className="text-xs text-muted hover:text-text" onClick={() => setInset((i) => !i)}>
                  {inset ? `Hide ${server().label} now` : `Show ${server().label} now`}
                </button>
              )}
              {doc && (
                <div className="flex items-center gap-1.5">
                  <div className="flex rounded-full border border-line bg-surface p-[3px]" role="radiogroup" aria-label="Card size">
                    {([false, true] as const).map((real) => (
                      <button
                        key={String(real)}
                        role="radio"
                        aria-checked={realSize === real}
                        onClick={() => setRealSize(real)}
                        className={cx("rounded-full px-3 py-1 text-xs", realSize === real ? "bg-text font-semibold text-ground" : "text-muted hover:text-text")}
                      >
                        {real ? "Real size" : "Large"}
                      </button>
                    ))}
                  </div>
                  <Key>R</Key>
                </div>
              )}
            </div>
          </div>
          <div className="relative">
            {doc && realSize ? (
              <RealSize doc={doc} sources={sources} />
            ) : doc ? (
              <CardStage doc={doc} sources={sources} faces={check?.faces ?? v?.analysis?.faces ?? []} showFaces={showFaces} onChange={onStageChange} editable={!working} />
            ) : (
              <div className="flex aspect-video w-full items-center justify-center rounded-lg bg-raised text-sm text-muted">
                {working ? <span className="flex items-center gap-3"><Spinner /> Laying out…</span> : "No layout yet"}
              </div>
            )}
            {review && inset && original && !realSize && (
              <div className="pointer-events-none absolute top-3 right-3 w-[24%] overflow-hidden rounded-md border border-line shadow-lg">
                <img src={original} alt="" className="aspect-video w-full object-cover" />
                <span className="absolute bottom-1 left-1 rounded bg-ground/80 px-1.5 py-0.5 text-[10px]">{server().label} now</span>
              </div>
            )}
            {working && doc && !realSize && (
              <span className="absolute top-3 left-3 flex items-center gap-2 rounded-full bg-ground/80 px-3 py-1.5 text-xs">
                <Spinner /> Laying out again…
              </span>
            )}
          </div>
        </div>
      </div>

      {/* One settings bar */}
      {doc && (
        <div className="flex flex-wrap items-center gap-x-5 gap-y-3 rounded-2xl bg-surface px-4 py-3">
          <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Where the text goes">
            {ZONES.map((z) => (
              <button
                key={z}
                onClick={() => draft({ zone: z })}
                disabled={!!busy || !!working}
                title={ZONE_NAMES[z]}
                className={cx("rounded-md px-2.5 py-1.5 text-xs", doc.zone === z ? "bg-text font-semibold text-ground" : "border border-line text-text hover:bg-raised")}
              >
                {ZONE_NAMES[z]}
              </button>
            ))}
            <button
              onClick={() => draft({ zone: "auto" })}
              disabled={!!busy || !!working}
              title="Let the built-in rules pick the spot"
              className="rounded-md px-2.5 py-1.5 text-xs text-muted hover:text-text"
            >
              Best spot
            </button>
          </div>
          <label className="flex items-center gap-2 text-xs text-muted">
            Shadow
            <select
              value={scrim?.style ?? "vignette"}
              onChange={(e) => draft({ scrim: e.target.value })}
              disabled={!!busy || !!working}
              className="rounded-md border border-line bg-raised px-2 py-1.5 text-xs text-text"
            >
              {SCRIMS.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
              {scrim?.style && !SCRIMS.some((s) => s.value === scrim.style) && <option value={scrim.style}>{scrim.style}</option>}
            </select>
          </label>
          {scrim && scrim.style !== "none" && (
            <label className="flex items-center gap-2 text-xs text-muted">
              Strength
              <input
                type="range"
                min={0.15}
                max={0.9}
                step={0.01}
                value={scrim.opacity ?? 0.6}
                onChange={(e) => setScrimOpacity(Number(e.target.value))}
                className="w-28 accent-[var(--color-accent)]"
              />
            </label>
          )}
          {!artShown && (
            <label className="flex items-center gap-2 text-xs text-muted">
              <input type="checkbox" checked={letterShadow} onChange={(e) => setLetterShadow(e.target.checked)} className="accent-[var(--color-accent)]" />
              Letter shadow
            </label>
          )}
          {artShown && (
            <span className="text-xs text-muted" title="Title art was taken out of FrameTxt. Moving the text keeps it; any other change uses the typed title.">
              Old title art
            </span>
          )}
          <span
            className={cx(
              "rounded-full px-2.5 py-1 font-mono text-[11px]",
              contrast == null ? "border border-line text-muted" : check?.readable ? "bg-approved/15 text-approved" : "bg-stale/15 text-stale",
            )}
            title="How well the title stands out from the picture behind it (4.5:1 or more reads well)"
          >
            {contrast == null ? "Contrast …" : `${check?.readable ? "Contrast" : "Low contrast"} ${contrast.toFixed(1)}:1`}
          </span>
          <label className="flex items-center gap-2 text-xs text-muted">
            <input type="checkbox" checked={showFaces} onChange={(e) => setShowFaces(e.target.checked)} className="accent-[var(--color-accent)]" />
            Faces
          </label>
          {busy === "draft" && <Spinner className="text-muted" />}
          <Button variant="ghost" onClick={() => setMore((m) => !m)} className="ml-auto px-2.5 py-1.5 text-xs">
            {more ? "Fewer settings" : "More settings"}
          </Button>
        </div>
      )}

      {doc && (
        <StillStrip
          stills={detail.stills}
          inUse={stillOf(doc)}
          savedStill={v?.still_id ?? null}
          disabled={!!busy || !!working}
          busy={busy}
          onPick={(id) => draft({ still_id: id, zone: "auto" })}
          onDelete={deleteStill}
          onFresh={freshTmdb}
          onPlex={plexStills}
          onFrames={videoFrames}
          onPickFrame={() => setPicking(true)}
          onUpload={uploadStill}
          onRelayout={() => relayout()}
          onAskAi={askAi}
        />
      )}

      {notice && <Banner tone="info" title={notice} />}
      {error && <Banner tone="error" title={error} />}
      {check && check.warnings.length > 0 && (
        <Banner tone="info" title="Outside the usual layout rules">
          {check.warnings.join(" ")} You can still save it.
        </Banner>
      )}
      {detail.card.status === "failed" && detail.last_error && <Banner tone="error" title="The last layout failed">{detail.last_error}</Banner>}

      {more && doc && (
        <MoreSettings
          detail={detail}
          doc={doc}
          busy={busy}
          working={!!working}
          titleText={titleText}
          labelText={labelText}
          setTitleText={setTitleText}
          setLabelText={setLabelText}
          onApplyText={() => draft({})}
          onVersion={useVersion}
          onCompare={(left) => setComparing({ left })}
          overrides={overrides}
          onStyle={changeStyle}
          onPromote={promote}
          artShown={artShown}
        />
      )}

      {/* Season strip (or the review list) */}
      <div className="flex flex-col gap-2.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="label-caps">
            {stripTitle} {index >= 0 && <span className="text-muted">· {index + 1} of {strip.length}</span>}
          </span>
          <span className="hidden flex-wrap items-center gap-2 text-[11px] text-muted lg:flex">
            {!choice && <><Key>A</Key> approve and next </>}<Key>←</Key>
            <Key>→</Key> {review ? "back / skip" : "episodes"} <Key>S</Key> next still <Key>T</Key> fresh TMDB still <Key>L</Key> lay out again <Key>E</Key> more settings <Key>R</Key> real size{onSeason && <> <Key>G</Key> whole season</>}
          </span>
        </div>
        <Strip items={strip} current={cardId} onPick={(id) => go(id)} />
      </div>
    </div>
  );
}

function sameOverrides(a: StyleOverrides, b: StyleOverrides): boolean {
  const ka = Object.keys(a).sort();
  const kb = Object.keys(b).sort();
  return ka.length === kb.length && ka.every((k, i) => k === kb[i] && a[k as keyof StyleOverrides] === b[k as keyof StyleOverrides]);
}

/** This episode's title style: the show's style unless changed here. Changes stay on this episode
 * (kept when it's laid out again) until "Show style" drops them or "Use for whole show" moves them to the show. */
function EpisodeStyle({
  style,
  overrides,
  disabled,
  artShown,
  showId,
  onChange,
  onPromote,
}: {
  style: CardStyle;
  overrides: StyleOverrides;
  disabled: boolean;
  artShown: boolean;
  showId: number;
  onChange: (next: StyleOverrides) => void;
  onPromote: (key: keyof StyleOverrides) => void;
}) {
  const value = <K extends keyof StyleOverrides>(k: K) => (overrides[k] ?? style.show[k]) as NonNullable<StyleOverrides[K]>;
  const set = (k: keyof StyleOverrides, v: string | number) => onChange({ ...overrides, [k]: v });
  const reset = (k: keyof StyleOverrides) => {
    const next = { ...overrides };
    delete next[k];
    onChange(next);
  };

  const row = (k: keyof StyleOverrides, name: string, control: ReactNode) => {
    const own = k in overrides;
    return (
      <div key={k} className="flex flex-col gap-1">
        <div className="flex items-center justify-between gap-2 text-xs text-muted">
          <span>
            {name} {own && <span className="text-accent">· this episode</span>}
          </span>
          {own && (
            <span className="flex gap-1">
              <Button variant="ghost" onClick={() => reset(k)} disabled={disabled} className="px-2 py-0.5 text-[11px]">
                Show style
              </Button>
              <Button variant="ghost" onClick={() => onPromote(k)} disabled={disabled} className="px-2 py-0.5 text-[11px]">
                Use for whole show
              </Button>
            </span>
          )}
        </div>
        {control}
      </div>
    );
  };

  const color = (k: "title_color" | "label_color") => (
    <input
      type="color"
      value={value(k).toLowerCase()}
      disabled={disabled}
      onChange={(e) => set(k, e.target.value.toUpperCase())}
      className="h-8 w-full cursor-pointer rounded-md border border-line bg-raised"
    />
  );

  return (
    <div className="flex flex-col gap-2.5 border-t border-line pt-3">
      <span className="label-caps">Style for this episode</span>
      {row("title_color", "Title colour", color("title_color"))}
      {row(
        "title_font",
        "Title font",
        <select
          value={value("title_font")}
          disabled={disabled}
          onChange={(e) => set("title_font", e.target.value)}
          className="rounded-md border border-line bg-raised px-2 py-1.5 text-sm text-text"
        >
          {style.fonts.map((f) => (
            <option key={f} value={f}>
              {f}
            </option>
          ))}
        </select>,
      )}
      {row(
        "title_scale",
        `Title size · ${Math.round(value("title_scale") * 1000) / 10}% of the height`,
        <input
          type="range"
          min={8}
          max={22}
          step={0.5}
          value={value("title_scale") * 100}
          disabled={disabled}
          onChange={(e) => set("title_scale", Number(e.target.value) / 100)}
          className="accent-[var(--color-accent)]"
        />,
      )}
      {row(
        "label_scale",
        `Season and episode size · ${Math.round((value("label_scale") ?? 0.045) * 1000) / 10}% of the height`,
        <input
          type="range"
          min={2.5}
          max={8}
          step={0.25}
          value={(value("label_scale") ?? 0.045) * 100}
          disabled={disabled}
          onChange={(e) => set("label_scale", Number(e.target.value) / 100)}
          className="accent-[var(--color-accent)]"
        />,
      )}
      {row("label_color", "Season and episode colour", color("label_color"))}
      <p className="text-[11px] leading-5 text-muted">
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

function ExportButtons({ cardId }: { cardId: number }) {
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
    <div className="flex flex-col gap-1.5">
      <div className="flex gap-2">
        <Button onClick={psd} busy={busy} className="px-3 py-1.5 text-xs" title="Photoshop file with one layer per part of the card">
          Layered PSD
        </Button>
        <a
          href={`/api/cards/${cardId}/export.zip`}
          className="rounded-lg border border-line px-3 py-1.5 text-xs hover:bg-raised"
          title="card.jpg, one transparent PNG per layer, and the layer document"
        >
          ZIP of layers
        </a>
      </div>
      <span className="text-[11px] text-muted">Exports the saved card.</span>
      {error && <span className="text-[11px] text-failed">{error}</span>}
    </div>
  );
}

function StillStrip({
  stills,
  inUse,
  savedStill,
  disabled,
  busy,
  onPick,
  onDelete,
  onFresh,
  onPlex,
  onFrames,
  onPickFrame,
  onUpload,
  onRelayout,
  onAskAi,
}: {
  stills: CardDetail["stills"];
  inUse: number | null;
  savedStill: number | null;
  disabled: boolean;
  busy: string | null;
  onPick: (id: number) => void;
  onDelete: (id: number) => void;
  onFresh: () => void;
  onPlex: () => void;
  onFrames: () => void;
  onPickFrame: () => void;
  onUpload: (file: File) => void;
  onRelayout: () => void;
  onAskAi: () => void;
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="label-caps">
          Stills <span className="text-muted">· pick one to use it</span>
        </span>
        <div className="flex flex-wrap gap-1">
          <Button onClick={onFresh} busy={busy === "tmdb"} disabled={disabled} className="px-3 py-1.5 text-xs" title="Download this episode's stills from TMDB again (T)">
            Fresh TMDB still
          </Button>
          <Button
            onClick={onPlex}
            busy={busy === "plex"}
            disabled={disabled}
            className="px-3 py-1.5 text-xs"
            title={`Get every thumbnail ${server().label} has for this episode, apart from ones apps uploaded (those have text on them)`}
          >
            {server().label} stills
          </Button>
          <Button
            onClick={onFrames}
            busy={busy === "frames"}
            disabled={disabled}
            className="px-3 py-1.5 text-xs"
            title="Grab frames from the episode's video file (needs your media folder mounted at /media). Click again for other moments."
          >
            {busy === "frames" ? "Grabbing frames…" : "Video frames"}
          </Button>
          <Button
            onClick={onPickFrame}
            disabled={disabled}
            className="px-3 py-1.5 text-xs"
            title="Scrub through the episode's video file and pick the exact frame (needs your media folder mounted at /media)"
          >
            Pick a frame…
          </Button>
          <Button
            onClick={() => fileRef.current?.click()}
            busy={busy === "upload"}
            disabled={disabled}
            className="px-3 py-1.5 text-xs"
            title="Use your own picture as the still (JPG, PNG or WebP, ideally 1920 × 1080)"
          >
            Upload still
          </Button>
          <input
            ref={fileRef}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) onUpload(file);
            }}
          />
          <Button
            variant="ghost"
            onClick={onAskAi}
            busy={busy === "ai"}
            disabled={disabled}
            className="px-2.5 py-1.5 text-xs"
            title="Lay out again with your AI model picking the still and where the text goes (1 request)"
          >
            Ask AI
          </Button>
          <Button variant="ghost" onClick={onRelayout} disabled={disabled} className="px-2.5 py-1.5 text-xs" title="Lay out again the way this show is set up (L)">
            Lay out again
          </Button>
        </div>
      </div>
      <div className="flex gap-2.5 overflow-x-auto pb-1">
        {stills.map((st) => {
          const on = inUse === st.id;
          const locked = on || savedStill === st.id;
          return (
            <div key={st.id} className="group relative shrink-0">
              <button
                disabled={on || disabled}
                onClick={() => onPick(st.id)}
                title={on ? "On the card" : "Use this still"}
                className={cx("block overflow-hidden rounded", on ? "outline-2 outline-accent" : "opacity-80 hover:opacity-100 hover:outline-2 hover:outline-text")}
              >
                <img src={`/api/stills/${st.id}/image?w=320`} alt="" className="h-[72px] w-[128px] object-cover md:h-[90px] md:w-[160px]" />
                <span className="absolute bottom-1 left-1 rounded bg-ground/80 px-1.5 py-0.5 font-mono text-[10px] uppercase">
                  {st.source === "frame" ? "video" : st.source === "upload" ? "yours" : st.source} · {st.width}px
                </span>
                {on && <span className="absolute top-1 left-1 rounded bg-accent px-1.5 py-0.5 text-[10px] font-semibold text-on-accent">On the card</span>}
              </button>
              {!locked && (
                <button
                  onClick={() => onDelete(st.id)}
                  disabled={disabled}
                  aria-label="Delete this still"
                  title="Delete this still"
                  className="absolute top-1 right-1 flex h-6 w-6 items-center justify-center rounded-full bg-ground/85 text-sm leading-none text-text opacity-70 group-hover:opacity-100 hover:bg-failed hover:text-ground"
                >
                  ×
                </button>
              )}
            </div>
          );
        })}
        {!stills.length && <span className="text-xs text-muted">No stills yet.</span>}
      </div>
    </div>
  );
}

function Strip({ items, current, onPick }: { items: StripItem[]; current: number; onPick: (id: number) => void }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Scroll the strip sideways only (scrollIntoView would also scroll the page).
    const box = ref.current;
    const el = box?.querySelector<HTMLElement>(`[data-card="${current}"]`);
    if (box && el) box.scrollTo({ left: el.offsetLeft - box.clientWidth / 2 + el.clientWidth / 2, behavior: motionOk() ? "smooth" : "auto" });
  }, [current]);
  return (
    <div ref={ref} className="flex gap-2.5 overflow-x-auto pb-2">
      {items.map((it) => {
        const on = it.card_id === current;
        return (
          <button
            key={it.card_id}
            data-card={it.card_id}
            onClick={() => onPick(it.card_id)}
            title={`${it.show_title ? `${it.show_title} · ` : ""}${epLabel(it.season, it.number)} ${it.title}`}
            className={cx("flex w-[128px] shrink-0 flex-col gap-1.5 text-left md:w-[168px]", on ? "" : "opacity-70 hover:opacity-100")}
          >
            <div className={cx("relative overflow-hidden rounded", on && "outline-2 outline-offset-2 outline-accent")}>
              {it.thumb || it.version_id ? (
                <img src={(it.thumb && plexImage(it.thumb, 336, 189)) || cardImage(it.card_id, it.version_id!, 168)} alt="" loading="lazy" className="aspect-video w-full bg-raised object-cover" />
              ) : (
                <div className="aspect-video w-full bg-raised" />
              )}
              <span
                className={cx(
                  "absolute top-1 left-1 h-2 w-2 rounded-full",
                  it.thumb ? "bg-artist" : it.status === "approved" || it.status === "applied" ? "bg-approved" : it.status === "needs_review" ? "bg-review" : it.status === "artist" ? "bg-artist" : "bg-queued",
                )}
              />
            </div>
            <span className="truncate font-mono text-[10px] text-muted">
              {it.show_title ? `${it.show_title} · ` : ""}
              {epLabel(it.season, it.number)}
            </span>
          </button>
        );
      })}
    </div>
  );
}

function MoreSettings({
  detail,
  doc,
  busy,
  working,
  titleText,
  labelText,
  setTitleText,
  setLabelText,
  onApplyText,
  onVersion,
  onCompare,
  overrides,
  onStyle,
  onPromote,
  artShown,
}: {
  detail: CardDetail;
  doc: CardDoc;
  busy: string | null;
  working: boolean;
  titleText: string;
  labelText: string;
  setTitleText: (s: string) => void;
  setLabelText: (s: string) => void;
  onApplyText: () => void;
  onVersion: (id: number) => void;
  onCompare: (left?: number) => void;
  overrides: StyleOverrides;
  onStyle: (next: StyleOverrides) => void;
  onPromote: (key: keyof StyleOverrides) => void;
  artShown: boolean;
}) {
  const v = detail.version;
  const stillId = stillOf(doc);
  const layers = useMemo(() => {
    const art = doc.layers.find((l) => l.type === "art");
    const artOn = !!art && !art.hidden;
    return doc.layers.map((l) => {
      let name = l.id;
      let note = "";
      if (l.type === "image") {
        // The card's own still can have left the choices, for a copy without black bars.
        const from = detail.stills.find((s) => s.id === stillId)?.source ?? (stillId === v?.still_id ? v?.analysis?.still_source : undefined);
        name = "Still";
        note = from
          ? from === "frame"
            ? "from the video file"
            : from === "upload"
              ? "uploaded by you"
              : `from ${from === "tmdb" ? "TMDB" : server().label}`
          : "";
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
    });
  }, [doc, detail.stills, stillId, v]);

  return (
    <div className="grid grid-cols-1 gap-6 rounded-2xl bg-surface p-5 lg:grid-cols-3">
      <div className="flex flex-col gap-2.5">
        <span className="label-caps">Layers</span>
        {layers
          .slice()
          .reverse()
          .map((l) => (
            <div key={l.id} className={cx("flex flex-col rounded-md border border-line px-3 py-2", l.hidden && "opacity-60")}>
              <span className="text-sm">{l.name}</span>
              {l.note && <span className="text-[11px] text-muted">{l.note}</span>}
            </div>
          ))}
      </div>

      <div className="flex flex-col gap-3">
        <span className="label-caps">Text</span>
        <label className="flex flex-col gap-1 text-xs text-muted">
          Title
          <input
            value={titleText}
            onChange={(e) => setTitleText(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && onApplyText()}
            className="rounded-md border border-line bg-raised px-3 py-2 text-sm text-text"
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted">
          Season and episode
          <input
            value={labelText}
            onChange={(e) => setLabelText(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && onApplyText()}
            className="rounded-md border border-line bg-raised px-3 py-2 font-mono text-sm text-text"
          />
        </label>
        <div className="flex items-center gap-2">
          <Button onClick={onApplyText} busy={busy === "draft"} className="px-3 py-1.5 text-xs">
            Use this text
          </Button>
        </div>
        {detail.style ? (
          <EpisodeStyle
            style={detail.style}
            overrides={overrides}
            disabled={!!busy || working}
            artShown={artShown}
            showId={detail.episode.show_id}
            onChange={onStyle}
            onPromote={onPromote}
          />
        ) : (
          <p className="text-[11px] leading-5 text-muted">
            Font, colour and size come from{" "}
            <Link href={`/shows/${detail.episode.show_id}`} className="text-text underline">
              Title style
            </Link>{" "}
            on the show page.
          </p>
        )}
      </div>

      <div className="flex flex-col gap-3">
        <span className="label-caps">Export</span>
        <ExportButtons cardId={detail.card.id} />
        <div className="mt-2 flex items-baseline justify-between">
          <span className="label-caps">Versions</span>
          {detail.versions.length > 1 && (
            <button onClick={() => onCompare()} className="flex items-center gap-1.5 text-xs font-semibold text-text hover:underline">
              Compare <Key>C</Key>
            </button>
          )}
        </div>
        <div className="flex max-h-56 flex-col gap-1.5 overflow-y-auto">
          {detail.versions.map((ver) => {
            const on = ver.id === detail.card.current_version_id;
            return (
              <div key={ver.id} className="flex items-center gap-2.5 rounded-md border border-line px-2.5 py-1.5">
                <img src={cardImage(detail.card.id, ver.id, 96)} alt="" className="aspect-video w-16 rounded-sm object-cover" />
                <div className="flex flex-1 flex-col">
                  <span className="text-xs">
                    Version {ver.version_no} · {sourceLabel(ver.layout_source)}
                  </span>
                  <span className="text-[10px] text-muted">
                    {formatDateTime(ver.created_at)}
                    {ver.id === detail.card.applied_version_id && <span className="text-approved"> · Sent</span>}
                  </span>
                </div>
                {on ? (
                  <span className="text-[11px] text-accent">In use</span>
                ) : (
                  <span className="flex">
                    <Button variant="ghost" onClick={() => onCompare(ver.id)} className="px-2 py-1 text-xs">
                      Compare
                    </Button>
                    <Button variant="ghost" onClick={() => onVersion(ver.id)} disabled={!!busy || working} className="px-2 py-1 text-xs">
                      Use
                    </Button>
                  </span>
                )}
              </div>
            );
          })}
        </div>
        {v?.reason && (
          <>
            <span className="label-caps mt-2">Why here</span>
            <p className="text-xs leading-5 text-text">{v.reason}</p>
          </>
        )}
        {v && v.flags.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {v.flags.map((f) => (
              <span key={f} className="rounded-full border border-stale/50 px-2 py-0.5 text-[11px] text-stale">
                {flagText(f)}
              </span>
            ))}
          </div>
        )}
      </div>

    </div>
  );
}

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

  const loadStrip = useCallback(async () => {
    try {
      const d = await api.get<CardDetail>(`/api/cards/${cardId}`);
      setDetail(d);
      if (!show || show.show.id !== d.episode.show_id) setShow(await api.get<ShowDetailResponse>(`/api/shows/${d.episode.show_id}`));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't load the card.");
    }
  }, [cardId, show]);

  useEffect(() => {
    loadStrip();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cardId]);

  const refreshShow = useCallback(async () => {
    if (!detail) return show;
    const fresh = await api.get<ShowDetailResponse>(`/api/shows/${detail.episode.show_id}`).catch(() => show);
    setShow(fresh);
    return fresh;
  }, [detail, show]);

  const strip: StripItem[] = useMemo(() => seasonStrip(show, detail), [show, detail]);

  if (error) return <div className="p-4 md:p-8 xl:p-10"><Banner tone="error" title={error} /></div>;
  const seasonName = detail ? (detail.episode.season === 0 ? "Specials" : `Season ${detail.episode.season}`) : "Season";

  return (
    <CardWorkspace
      cardId={cardId}
      strip={strip}
      stripTitle={seasonName}
      onGo={(id) => navigate(`/cards/${id}`)}
      onApproved={async () => {
        // Next card still waiting in this season: later episodes first, then earlier ones skipped on the way.
        // None left: the season is done, so go to Review, where approved cards are sent.
        const fresh = seasonStrip(await refreshShow(), detail);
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
