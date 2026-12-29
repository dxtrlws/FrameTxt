// "Pick a frame" in the card editor: scrub through the episode's video file and keep the exact frame you
// want as a still. Each moment is one frame from ffmpeg on the server (about half a second), so the big
// picture follows when you stop moving rather than playing smoothly.

import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import { asking, Button, cx, Spinner } from "../ui";

type Video = { duration: number; spoiler_safe: boolean };

const STRIP = 10; // thumbnails along the timeline

const kbd = "rounded border border-line bg-raised px-1.5 py-0.5 font-mono text-[10px] text-text";

export function clock(seconds: number, tenths = true): string {
  const s = Math.max(0, seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const ss = tenths ? sec.toFixed(1).padStart(4, "0") : String(Math.floor(sec)).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

function frameUrl(episodeId: number, t: number, w: number): string {
  // `cut`: a new address, because browsers keep a frame for a day and the ones from before still had their black bars.
  return `/api/episodes/${episodeId}/video/frame?t=${t.toFixed(1)}&w=${w}&cut=1`;
}

export function FramePicker({
  episodeId,
  subtitle,
  onClose,
  onPicked,
}: {
  episodeId: number;
  subtitle: string;
  onClose: () => void;
  /** The frame was kept as a still: its id and the episode's stills now. */
  onPicked: (stillId: number, stills: unknown) => void;
}) {
  const [video, setVideo] = useState<Video | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [t, setT] = useState(0);
  const [shown, setShown] = useState<string | null>(null); // the big picture's address once loaded
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api
      .get<Video>(`/api/episodes/${episodeId}/video`)
      .then((v) => {
        setVideo(v);
        setT(Math.round(v.duration * (v.spoiler_safe ? 0.15 : 0.25) * 2) / 2); // somewhere past the opening
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't open the video file."));
  }, [episodeId]);

  // The big picture: asked for once you stop moving for a moment; the last one stays up meanwhile.
  useEffect(() => {
    if (!video) return;
    const url = frameUrl(episodeId, t, 960);
    const timer = window.setTimeout(() => {
      setLoading(true);
      const img = new Image();
      img.onload = () => {
        setShown(url);
        setLoading(false);
      };
      img.onerror = () => {
        setLoading(false);
        setError("ffmpeg couldn't read that moment of the video file.");
      };
      img.src = url;
    }, 180);
    return () => window.clearTimeout(timer);
  }, [episodeId, t, video]);

  const step = (by: number) => video && setT((cur) => Math.min(video.duration, Math.max(0, Math.round((cur + by) * 2) / 2)));

  const keep = async () => {
    setSaving(true);
    try {
      const r = await api.post<{ still_id: number; stills: unknown }>(`/api/episodes/${episodeId}/stills/frame`, { t });
      onPicked(r.still_id, r.stills);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't keep that frame.");
      setSaving(false);
    }
  };

  // Keys go to this window only (the editor's own keys, such as ← → for episodes, wait until it closes).
  const keys = useRef<(e: KeyboardEvent) => void>(() => undefined);
  keys.current = (e: KeyboardEvent) => {
    if (e.metaKey || e.ctrlKey || e.altKey || asking()) return;
    if (e.key === "Escape") onClose();
    else if (e.key === "ArrowLeft") step(e.shiftKey ? -10 : -0.5);
    else if (e.key === "ArrowRight") step(e.shiftKey ? 10 : 0.5);
    else if (e.key === "Enter" && video && !saving) keep();
    else if (e.key === "Tab") return;
    else {
      e.stopImmediatePropagation();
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

  // Timeline: click or drag to move.
  const bar = useRef<HTMLDivElement>(null);
  const seek = (clientX: number) => {
    const el = bar.current;
    if (!el || !video) return;
    const r = el.getBoundingClientRect();
    const share = Math.min(1, Math.max(0, (clientX - r.left) / r.width));
    setT(Math.round(share * video.duration * 2) / 2);
  };

  const safeEnd = video?.spoiler_safe ? video.duration / 3 : null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 md:p-8" onClick={onClose}>
      <div
        role="dialog"
        aria-modal
        aria-label="Pick a frame"
        className="flex max-h-full w-[1000px] max-w-full flex-col gap-4 overflow-auto rounded-2xl border border-line bg-surface p-5 md:p-6"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-6">
          <div className="flex flex-col gap-1">
            <h2 className="font-display text-[22px] leading-7 font-extrabold tracking-[-0.02em]">Pick a frame</h2>
            <p className="text-[13px] text-muted">{subtitle}</p>
          </div>
          <button onClick={onClose} className="flex h-8 w-8 items-center justify-center rounded-full bg-raised text-soft hover:text-text" aria-label="Close">
            ✕
          </button>
        </div>

        {error && !video ? (
          <div className="flex aspect-video items-center justify-center rounded-lg bg-raised px-8 text-center text-sm text-soft">{error}</div>
        ) : (
          <>
            <div className="relative aspect-video overflow-hidden rounded-lg bg-raised">
              {shown && <img src={shown} alt={`The episode at ${clock(t)}`} className="h-full w-full object-cover" />}
              {(!video || (loading && !shown)) && (
                <div className="absolute inset-0 flex items-center justify-center text-sm text-muted">
                  <Spinner />
                </div>
              )}
              <span className="absolute top-3.5 left-3.5 flex items-center gap-2 rounded-md bg-ground/80 px-2 py-1 font-mono text-xs text-text">
                {clock(t)}
                {loading && shown && <Spinner className="h-3 w-3" />}
              </span>
            </div>

            <div className="flex flex-col gap-2">
              <div
                ref={bar}
                className="relative flex h-[54px] cursor-pointer touch-none gap-0.5 overflow-hidden rounded-lg bg-raised select-none"
                onPointerDown={(e) => {
                  e.currentTarget.setPointerCapture(e.pointerId);
                  seek(e.clientX);
                }}
                onPointerMove={(e) => e.buttons === 1 && seek(e.clientX)}
                role="slider"
                aria-label="Moment in the episode"
                aria-valuemin={0}
                aria-valuemax={video ? Math.round(video.duration) : 0}
                aria-valuenow={Math.round(t)}
                aria-valuetext={clock(t, false)}
              >
                {video &&
                  Array.from({ length: STRIP }, (_, i) => {
                    const at = ((i + 0.5) / STRIP) * video.duration;
                    const dim = safeEnd !== null && at > safeEnd;
                    return (
                      <img
                        key={i}
                        src={frameUrl(episodeId, at, 160)}
                        alt=""
                        draggable={false}
                        loading="lazy"
                        className={cx("h-full min-w-0 flex-1 object-cover", dim && "opacity-35")}
                      />
                    );
                  })}
                {video && (
                  <div
                    className="pointer-events-none absolute top-0 bottom-0 w-1 -translate-x-1/2 rounded-sm bg-white shadow-[0_0_0_2px_rgba(0,0,0,0.85),0_0_8px_rgba(0,0,0,0.6)]"
                    style={{ left: `${(t / Math.max(1, video.duration)) * 100}%` }}
                  />
                )}
              </div>
              <div className="flex items-baseline justify-between gap-3 font-mono text-[11px] text-subtle">
                <span>0:00</span>
                {safeEnd !== null && <span className="text-center text-stale">Spoiler-safe show: after the first third may give the story away</span>}
                <span>{video ? clock(video.duration, false) : ""}</span>
              </div>
            </div>

            {error && video && <p className="text-[13px] text-failed">{error}</p>}

            <div className="flex flex-wrap items-center gap-x-3.5 gap-y-3">
              <div className="hidden items-center gap-1.5 text-[13px] text-muted md:flex">
                <kbd className={kbd}>←</kbd>
                <kbd className={kbd}>→</kbd> half a second <kbd className={cx(kbd, "ml-1")}>Shift</kbd> 10 seconds
              </div>
              <div className="flex-1" />
              <div className="flex gap-1 md:hidden">
                <Button variant="ghost" onClick={() => step(-0.5)} className="px-3 py-1.5 text-sm" aria-label="Half a second back">
                  −½ s
                </Button>
                <Button variant="ghost" onClick={() => step(0.5)} className="px-3 py-1.5 text-sm" aria-label="Half a second on">
                  +½ s
                </Button>
              </div>
              <Button variant="ghost" onClick={onClose}>
                Cancel
              </Button>
              <Button variant="primary" onClick={keep} busy={saving} disabled={!video}>
                Use this frame
              </Button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
