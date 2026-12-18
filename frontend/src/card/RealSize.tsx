// "Real size" in the card editor: the card at the widths an episode picture usually shows at
// (a phone list, a web episode list, a TV row), with a word on whether the title and the
// S/E label can still be read there, and optionally the watched bar media apps draw on top.

import { useEffect, useMemo, useRef, useState } from "react";
import { pageZoom } from "../a11y";
import { cx } from "../ui";
import { canvasSize, textPx, type CardDoc, type TextLayer } from "./doc";
import type { StageSources } from "./CardStage";
import { renderCard } from "./render";

export const SIZES = [
  { name: "Phone list", width: 160 },
  { name: "Web episode list", width: 280 },
  { name: "TV row", width: 400 },
] as const;

/** Letters smaller than this many pixels (the font size, as shown) are too small to read. */
export const READABLE_PX = 9;

type Verdict = { ok: boolean; text: string };

/** How big a text layer's letters show at this width, in pixels. */
export function shownPx(doc: CardDoc, id: string, width: number): number | null {
  const layer = doc.layers.find((l) => l.type === "text" && l.id === id && !l.hidden) as TextLayer | undefined;
  if (!layer || !layer.text.trim()) return null;
  const [W, H] = canvasSize(doc);
  return textPx(layer.size, H) * (width / W);
}

export function verdict(doc: CardDoc, width: number): Verdict {
  const title = shownPx(doc, "title", width);
  const label = shownPx(doc, "label", width);
  const titleOk = title === null || title >= READABLE_PX;
  const labelOk = label === null || label >= READABLE_PX;
  if (!titleOk && !labelOk) return { ok: false, text: "Title and label too small to read" };
  if (!titleOk) return { ok: false, text: "Title too small to read" };
  if (!labelOk) return { ok: false, text: "Label too small to read" };
  if (title !== null && label !== null) return { ok: true, text: "Title and label both readable" };
  return { ok: true, text: "Readable" };
}

const KEY = "frametxt.realSize";
type Options = { watched: boolean; light: boolean };

function loadOptions(): Options {
  try {
    const o = JSON.parse(localStorage.getItem(KEY) || "{}");
    return { watched: o.watched !== false, light: o.light === true };
  } catch {
    return { watched: true, light: false };
  }
}

function Small({ full, width, watched }: { full: HTMLCanvasElement; width: number; watched: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [W, H] = [full.width, full.height];
  // Shown at its real size even with a bigger Text size (which zooms the page).
  const cssW = width / pageZoom();
  const cssH = cssW * (H / W);
  const ratio = (window.devicePixelRatio || 1) * pageZoom();
  useEffect(() => {
    const c = ref.current;
    if (!c) return;
    c.width = Math.round(cssW * ratio);
    c.height = Math.round(cssH * ratio);
    const ctx = c.getContext("2d")!;
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(full, 0, 0, c.width, c.height);
  });
  return (
    <div className="relative overflow-hidden rounded-[4px]" style={{ width: cssW, height: cssH }}>
      <canvas ref={ref} style={{ width: cssW, height: cssH }} className="block" />
      {watched && (
        <div className="absolute inset-x-0 bottom-0 h-[3px] bg-white/25" aria-hidden>
          <div className="h-full w-[38%] bg-[#f2f2f3]" />
        </div>
      )}
    </div>
  );
}

export function RealSize({ doc, sources }: { doc: CardDoc; sources: StageSources | null }) {
  const [W, H] = canvasSize(doc);
  const full = useMemo(() => {
    const c = document.createElement("canvas");
    c.width = W;
    c.height = H;
    return c;
  }, [W, H]);
  const [drawn, setDrawn] = useState(0);
  useEffect(() => {
    if (!sources) return;
    const id = requestAnimationFrame(() => {
      renderCard(full.getContext("2d")!, doc, sources);
      setDrawn((n) => n + 1);
    });
    return () => cancelAnimationFrame(id);
  }, [doc, sources, full]);

  // A size wider than the space (the TV row on a phone) is left out rather than squeezed.
  const box = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(0);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setRoom(el.clientWidth - 48));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const fits = SIZES.filter((s) => !room || s.width / pageZoom() <= room);
  const left = SIZES.filter((s) => !fits.includes(s));

  const [opts, setOpts] = useState(loadOptions);
  const set = (o: Partial<Options>) =>
    setOpts((prev) => {
      const next = { ...prev, ...o };
      localStorage.setItem(KEY, JSON.stringify(next));
      return next;
    });

  return (
    <div className="flex flex-col gap-3">
      <div
        ref={box}
        className={cx(
          "flex min-h-[220px] flex-wrap items-end justify-center gap-x-10 gap-y-8 rounded-lg px-6 pt-10 pb-7",
          opts.light ? "bg-[#ececee] text-[#121214]" : "bg-[#0b0b0d] text-text",
        )}
      >
        {!sources || drawn === 0 ? (
          <div className="self-center text-sm text-muted">Loading…</div>
        ) : (
          fits.map((s) => {
            const v = verdict(doc, s.width);
            return (
              <div key={s.name} className="flex flex-col gap-2" style={{ width: s.width / pageZoom() }}>
                <Small full={full} width={s.width} watched={opts.watched} />
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-[13px] font-semibold">{s.name}</span>
                  <span className={cx("font-mono text-[11px]", opts.light ? "text-[#5c5c66]" : "text-muted")}>{s.width} px</span>
                </div>
                <div className="flex items-start gap-1.5">
                  <span className={cx("mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full", v.ok ? "bg-approved" : "bg-stale")} aria-hidden />
                  <span className={cx("text-xs", v.ok ? (opts.light ? "text-[#3a3a42]" : "text-[#c9c9ce]") : opts.light ? "text-[#9a5b00]" : "text-stale")}>{v.text}</span>
                </div>
              </div>
            );
          })
        )}
        {left.length > 0 && <div className="w-full text-center text-xs text-muted">{left.map((s) => s.name).join(" and ")} needs a wider screen.</div>}
      </div>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[13px]">
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={opts.watched} onChange={(e) => set({ watched: e.target.checked })} className="accent-[var(--color-accent)]" />
          Show a watched bar
        </label>
        <div className="flex items-center gap-2" role="radiogroup" aria-label="Background">
          <span className="text-muted">Background</span>
          {([false, true] as const).map((light) => (
            <button
              key={String(light)}
              role="radio"
              aria-checked={opts.light === light}
              onClick={() => set({ light })}
              className={cx("rounded-md px-2.5 py-1 text-xs", opts.light === light ? "bg-text font-semibold text-ground" : "border border-line hover:bg-raised")}
            >
              {light ? "Light" : "Dark"}
            </button>
          ))}
        </div>
        <span className="text-muted">Widths an episode picture usually shows at. Dragging the text works in Large.</span>
      </div>
    </div>
  );
}
