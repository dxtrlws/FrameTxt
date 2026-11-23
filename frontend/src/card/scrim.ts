// The shadow behind the text: a line-for-line port of scrim_alpha() in
// backend/app/imaging/render.py, so the preview darkens exactly the same pixels.

import type { ScrimBox, ScrimLayer } from "./doc";
import { hexToRgb } from "./color";

function smoothstep(e0: number, e1: number, x: number): number {
  let t = (x - e0) / (e1 - e0);
  t = t < 0 ? 0 : t > 1 ? 1 : t;
  return t * t * (3 - 2 * t);
}

/** numpy.interp for increasing xp. */
function interp(x: number, xp: number[], fp: number[]): number {
  if (x <= xp[0]) return fp[0];
  const n = xp.length - 1;
  if (x >= xp[n]) return fp[n];
  for (let i = 0; i < n; i++) {
    if (x <= xp[i + 1]) {
      const span = xp[i + 1] - xp[i];
      if (span === 0) return fp[i + 1];
      return fp[i] + ((fp[i + 1] - fp[i]) * (x - xp[i])) / span;
    }
  }
  return fp[n];
}

function textScrim(style: string, anchor: string, opacity: number, box: ScrimBox): (u: number, v: number) => number {
  const { x: bx, y: by, w: bw, h: bh } = box;
  const left = anchor.endsWith("left");
  const center = anchor.endsWith("center");
  if (style === "gradient" && anchor.startsWith("bottom")) {
    const reach = 1.0 - by + 0.03;
    const mid = bx + bw / 2;
    const edge = center ? bw / 2 : left ? bx + bw : 1.0 - bx;
    return (u, v) => {
      let t = (1.0 - v) / (reach + 0.3);
      t = t < 0 ? 0 : t > 1 ? 1 : t;
      const vert = 1.0 - smoothstep(0.0, 1.0, t) ** 0.8;
      const dx = center ? Math.abs(u - mid) : left ? u : 1.0 - u;
      const side = 1.0 - smoothstep(edge * 0.6, edge + 0.45, dx);
      return opacity * vert * side;
    };
  }
  let cx = bx + bw / 2;
  if (!center) cx = left ? cx - (cx - 0.0) * 0.35 : cx + (1.0 - cx) * 0.35;
  let cy = by + bh / 2;
  if (anchor.startsWith("bottom")) cy = cy + (1.0 - cy) * 0.35;
  const rx = bw * 1.1 + 0.2;
  const ry = bh * 1.3 + 0.22;
  return (u, v) => {
    const d = Math.sqrt(((u - cx) / rx) ** 2 + ((v - cy) / ry) ** 2);
    return opacity * Math.exp(-2.4 * d * d) * (1.0 - smoothstep(0.9, 1.5, d));
  };
}

function frameScrim(style: string, anchor: string, opacity: number, extent: number): (u: number, v: number) => number {
  const cx = anchor.endsWith("left") ? 0.0 : anchor.endsWith("center") ? 0.5 : 1.0;
  const cy = anchor.startsWith("bottom") ? 1.0 : 0.5;
  const bottom = anchor.startsWith("bottom");
  if (style === "vignette") {
    const [rx, ry] = bottom ? [0.75 * extent, 0.95 * extent] : [0.6 * extent, 0.85 * extent];
    return (u, v) => interp(Math.sqrt(((u - cx) / rx) ** 2 + ((v - cy) / ry) ** 2), [0.0, 0.45, 0.75], [opacity, opacity * 0.49, 0.0]);
  }
  if (style === "gradient") {
    const stops = (bottom ? [0.0, 0.2, 0.48] : [0.0, 0.22, 0.5]).map((s) => s * extent);
    return (u, v) => interp(bottom || cx === 0.5 ? 1.0 - v : cx === 0.0 ? u : 1.0 - u, stops, [opacity, opacity * 0.625, 0.0]);
  }
  if (style === "band") {
    return (u, v) =>
      interp(bottom || cx === 0.5 ? 1.0 - v : cx === 0.0 ? u : 1.0 - u, [0.0, extent, Math.min(1.0, extent + 0.35)], [opacity, opacity, 0.0]);
  }
  if (style === "soft" && cx === 0.5) {
    // Centred at the bottom: a low glow that rises highest behind the middle.
    return (u, v) => interp(0.5 * Math.abs(u - 0.5) + 0.8 * (1.0 - v), [0.0, 0.6], [opacity, 0.0]);
  }
  if (style === "soft") {
    return (u, v) => {
      const dx = cx === 0.0 ? u : 1.0 - u;
      return interp(bottom ? (dx + (1.0 - v)) / 2 : dx, [0.0, 0.6], [opacity, 0.0]);
    };
  }
  return () => 0;
}

export function scrimFunction(layer: ScrimLayer): (u: number, v: number) => number {
  const style = layer.style ?? "vignette";
  const anchor = layer.anchor ?? "bottom_left";
  const opacity = layer.opacity ?? 0.78;
  if (layer.box && (style === "vignette" || style === "gradient")) return textScrim(style, anchor, opacity, layer.box);
  return frameScrim(style, anchor, opacity, layer.extent ?? 1.0);
}

/** The part of the card (fractions) where the scrim can be non-zero; outside it the alpha is
 *  exactly 0, so skipping it changes nothing but saves time while dragging. */
export function scrimBounds(layer: ScrimLayer): { u0: number; u1: number; v0: number; v1: number } {
  const all = { u0: 0, u1: 1, v0: 0, v1: 1 };
  const style = layer.style ?? "vignette";
  const anchor = layer.anchor ?? "bottom_left";
  const box = layer.box;
  if (style === "none") return { u0: 0, u1: 0, v0: 0, v1: 0 };
  if (!box || (style !== "vignette" && style !== "gradient")) return all;
  const left = anchor.endsWith("left");
  const center = anchor.endsWith("center");
  if (style === "gradient" && anchor.startsWith("bottom")) {
    const reach = 1.0 - box.y + 0.03;
    const edge = center ? box.w / 2 : left ? box.x + box.w : 1.0 - box.x;
    const v0 = Math.max(0, 1 - (reach + 0.3) - 0.01);
    const span = edge + 0.45 + 0.01;
    if (center) {
      const mid = box.x + box.w / 2;
      return { u0: Math.max(0, mid - span), u1: Math.min(1, mid + span), v0, v1: 1 };
    }
    return left ? { u0: 0, u1: Math.min(1, span), v0, v1: 1 } : { u0: Math.max(0, 1 - span), u1: 1, v0, v1: 1 };
  }
  let cx = box.x + box.w / 2;
  if (!center) cx = left ? cx - cx * 0.35 : cx + (1.0 - cx) * 0.35;
  let cy = box.y + box.h / 2;
  if (anchor.startsWith("bottom")) cy = cy + (1.0 - cy) * 0.35;
  const rx = (box.w * 1.1 + 0.2) * 1.5 + 0.01;
  const ry = (box.h * 1.3 + 0.22) * 1.5 + 0.01;
  return { u0: Math.max(0, cx - rx), u1: Math.min(1, cx + rx), v0: Math.max(0, cy - ry), v1: Math.min(1, cy + ry) };
}

/** Darken the pixels in place, like apply_scrim() (numpy float32 maths, truncated to 0–255).
 *  `data` may be a part of the card starting at (ox, oy); W×H is the whole card. */
export function applyScrim(data: ImageData, layer: ScrimLayer, W = data.width, H = data.height, ox = 0, oy = 0): void {
  const alphaAt = scrimFunction(layer);
  const [cr, cg, cb] = hexToRgb(layer.color ?? "#000000");
  const px = data.data;
  const f = Math.fround;
  const w = data.width;
  for (let ry = 0; ry < data.height; ry++) {
    const v = f((ry + oy) / Math.max(1, H - 1));
    for (let rx = 0; rx < w; rx++) {
      const a = f(alphaAt(f((rx + ox) / Math.max(1, W - 1)), v));
      if (a === 0) continue;
      const i = (ry * w + rx) * 4;
      const keep = f(1 - a);
      px[i] = trunc(f(f(px[i] * keep) + f(cr * a)));
      px[i + 1] = trunc(f(f(px[i + 1] * keep) + f(cg * a)));
      px[i + 2] = trunc(f(f(px[i + 2] * keep) + f(cb * a)));
    }
  }
}

function trunc(n: number): number {
  return n <= 0 ? 0 : n >= 255 ? 255 : Math.trunc(n);
}
