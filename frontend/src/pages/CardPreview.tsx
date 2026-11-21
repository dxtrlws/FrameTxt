import { useEffect, useState } from "react";
import { api, ApiError, cardImage, epLabel, flagText, plexImage, type Box, type CardDetail } from "../api";
import { Banner, Button, cx, Spinner } from "../ui";

const ZONE_NAMES: Record<string, string> = {
  bottom_left: "Bottom left",
  bottom_right: "Bottom right",
  middle_left: "Middle left",
  middle_right: "Middle right",
};

function pct(n: number) {
  return `${(n * 100).toFixed(2)}%`;
}

function Rect({ box, className, label }: { box: Box; className: string; label?: string }) {
  return (
    <div className={cx("absolute", className)} style={{ left: pct(box.x), top: pct(box.y), width: pct(box.w), height: pct(box.h) }}>
      {label && <span className="absolute -top-5 left-0 rounded bg-ground/80 px-1.5 py-0.5 font-mono text-[10px] whitespace-nowrap">{label}</span>}
    </div>
  );
}

/** One episode's card: the render, the original, and why it was laid out this way. */
export function CardPreview({ cardId, onClose, onChanged }: { cardId: number; onClose: () => void; onChanged: () => void }) {
  const [data, setData] = useState<CardDetail | null>(null);
  const [view, setView] = useState<"card" | "original">("card");
  const [overlay, setOverlay] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = () =>
    api
      .get<CardDetail>(`/api/cards/${cardId}`)
      .then(setData)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load the card."));

  useEffect(() => {
    load();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cardId]);

  // Keep polling while it's being laid out again.
  const busyStatus = data && (data.card.status === "queued" || data.card.status === "generating");
  useEffect(() => {
    if (!busyStatus) return;
    const t = window.setTimeout(load, 2000);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  const redo = async (opts: { refresh_tmdb?: boolean; still_id?: number }) => {
    if (!data) return;
    setBusy(true);
    try {
      await api.post(`/api/episodes/${data.episode.id}/layout`, opts);
      await load();
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't queue it.");
    }
    setBusy(false);
  };

  const v = data?.version;
  const analysis = v?.analysis;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-8" onClick={onClose}>
      <div
        role="dialog"
        aria-modal
        className="flex max-h-full w-[1180px] max-w-full flex-col gap-5 overflow-auto rounded-2xl border border-line bg-surface p-7"
        onClick={(e) => e.stopPropagation()}
      >
        {!data ? (
          <div className="flex items-center gap-3 py-20 text-sm text-muted">{error ? <Banner tone="error" title={error} /> : <><Spinner /> Loading…</>}</div>
        ) : (
          <>
            <div className="flex items-start justify-between gap-4">
              <div className="flex flex-col gap-1">
                <span className="font-mono text-xs text-muted">
                  {data.episode.show_title} · {epLabel(data.episode.season, data.episode.number)}
                </span>
                <h2 className="font-display text-[28px] leading-8 font-extrabold tracking-[-0.03em]">{data.episode.title}</h2>
              </div>
              {v && (
                <span
                  className={cx(
                    "ml-auto self-center rounded-full px-3 py-1.5 text-xs font-semibold",
                    v.layout_source === "vision_model" ? "bg-accent text-on-accent" : "border border-line text-text",
                  )}
                >
                  {v.layout_source === "vision_model" ? `Placed by ${v.model_used ?? "your AI model"}` : "Placed by built-in rules"}
                </span>
              )}
              <button aria-label="Close" className="text-2xl leading-none text-muted hover:text-text" onClick={onClose}>
                ×
              </button>
            </div>

            <div className="flex items-center gap-2">
              {(["card", "original"] as const).map((k) => (
                <button
                  key={k}
                  onClick={() => setView(k)}
                  className={cx("rounded-full px-3.5 py-1.5 text-xs", view === k ? "bg-text font-semibold text-ground" : "border border-line text-text")}
                >
                  {k === "card" ? "FrameTxt card" : "Plex now"}
                </button>
              ))}
              <label className="ml-auto flex cursor-pointer items-center gap-2 text-xs text-muted">
                <input type="checkbox" checked={overlay} onChange={(e) => setOverlay(e.target.checked)} className="accent-[var(--color-accent)]" />
                Show faces and spots
              </label>
            </div>

            <div className="relative aspect-video w-full shrink-0 overflow-hidden rounded-lg bg-raised">
              {view === "card" && v ? (
                <img src={cardImage(data.card.id, v.id, 1180)} alt="" className="h-full w-full object-cover" />
              ) : view === "original" && data.episode.thumb ? (
                <img src={plexImage(data.episode.thumb, 1180, 664)} alt="" className="h-full w-full object-cover" />
              ) : (
                <div className="flex h-full items-center justify-center text-sm text-muted">
                  {busyStatus ? (
                    <span className="flex items-center gap-3">
                      <Spinner /> Laying out…
                    </span>
                  ) : (
                    "No layout yet"
                  )}
                </div>
              )}
              {overlay && analysis && (
                <div className="pointer-events-none absolute inset-0">
                  {analysis.text_box && <Rect box={analysis.text_box} className="border-2 border-accent" label="Text" />}
                  {analysis.faces.map((f, i) => (
                    <Rect key={i} box={f} className="border-2 border-failed" label={`Face ${Math.round((f.score ?? 1) * 100)}%`} />
                  ))}
                </div>
              )}
              {busyStatus && v && (
                <span className="absolute top-3 left-3 flex items-center gap-2 rounded-full bg-ground/80 px-3 py-1.5 text-xs">
                  <Spinner /> Laying out again…
                </span>
              )}
            </div>

            {error && <Banner tone="error" title={error} />}
            {data.card.status === "failed" && data.last_error && <Banner tone="error" title="The last layout failed">{data.last_error}</Banner>}

            {v && analysis && (
              <div className="grid grid-cols-[1.2fr_1fr] gap-6">
                <div className="flex flex-col gap-3">
                  <span className="label-caps">Why here</span>
                  <p className="text-sm leading-6 text-text">{v.reason}</p>
                  <span className="text-xs text-muted">
                    {v.layout_source === "vision_model"
                      ? `Chosen by ${v.model_used}`
                      : v.model_used
                        ? `Built-in rules (${v.model_used} wasn't used for this card, see below)`
                        : "Chosen by the built-in rules (no AI model set)"}{" "}
                    · still from{" "}
                    {analysis.still_source === "tmdb" ? "TMDB" : analysis.still_source === "frame" ? "the video file" : "Plex"} ·
                    contrast {analysis.contrast}:1 · version {v.version_no}
                  </span>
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
                <div className="flex flex-col gap-2">
                  <span className="label-caps">Spots</span>
                  {Object.values(analysis.zones).map((z) => (
                    <div key={z.zone} className="flex items-center gap-3 text-xs">
                      <span className={cx("w-24", v.layers.zone === z.zone ? "font-semibold text-accent" : "text-text")}>{ZONE_NAMES[z.zone]}</span>
                      <div className="h-1 flex-1 rounded bg-raised">
                        <div className={cx("h-1 rounded", z.eligible ? "bg-approved" : "bg-failed")} style={{ width: `${Math.max(4, z.score * 100)}%` }} />
                      </div>
                      <span className="w-28 text-right font-mono text-muted">{z.eligible ? `score ${z.score.toFixed(2)}` : "face in the way"}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {data.stills.length > 0 && (
              <div className="flex flex-col gap-2.5">
                <div className="flex items-center justify-between">
                  <span className="label-caps">Stills · click one to use it</span>
                  <Button variant="ghost" onClick={() => redo({ refresh_tmdb: true })} busy={busy} disabled={!!busyStatus} className="px-2 py-1">
                    Get fresh stills from TMDB
                  </Button>
                </div>
                <div className="flex gap-2.5 overflow-x-auto pb-1">
                  {data.stills.map((st) => {
                    const inUse = v?.still_id === st.id;
                    return (
                      <button
                        key={st.id}
                        disabled={inUse || !!busyStatus}
                        onClick={() => redo({ still_id: st.id })}
                        title={inUse ? "In use" : "Lay out again with this still"}
                        className={cx(
                          "relative shrink-0 overflow-hidden rounded",
                          inUse ? "outline-2 outline-accent" : "opacity-80 hover:opacity-100 hover:outline-2 hover:outline-text",
                        )}
                      >
                        <img src={`/api/stills/${st.id}/image?w=320`} alt="" className="h-[90px] w-[160px] object-cover" />
                        <span className="absolute bottom-1 left-1 rounded bg-ground/80 px-1.5 py-0.5 font-mono text-[10px] uppercase">
                          {st.source === "frame" ? "video" : st.source} · {st.width}px
                        </span>
                        {inUse && <span className="absolute top-1 right-1 rounded bg-accent px-1.5 py-0.5 text-[10px] font-semibold text-on-accent">In use</span>}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            <div className="flex items-center justify-between border-t border-line pt-5">
              <span className="text-xs text-muted">Approving and sending to Plex arrive with the review screens.</span>
              <Button variant="primary" onClick={() => redo({})} busy={busy} disabled={!!busyStatus}>
                Lay out again
              </Button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
