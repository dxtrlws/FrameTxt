// Draws a card from its layer document onto a 2D canvas. This mirrors render() in
// backend/app/imaging/render.py step for step (same fonts, same letter placement, same
// scrim maths, same blur), so the editor preview matches the JPG sent to Plex.
// tests: `npm run test:pixels` compares the two.

import { hexToRgb } from "./color";
import { applyScrim, scrimBounds } from "./scrim";
import { canvasSize, drawnLayers, pyRound, textPx, visibleArt, type ArtLayer, type CardDoc, type Shadow, type TextLayer } from "./doc";
import { fontString, type FontBook, type ResolvedFont } from "./fonts";

export type CardSources = {
  /** The still, already cropped to the card size (GET /api/stills/{id}/canvas). */
  background: CanvasImageSource;
  /** The title art, ideally already resized to its box by the server (GET /api/art/{id}?w=&h=); null if missing. */
  art?: CanvasImageSource | null;
  fonts: FontBook;
};

type Ctx = CanvasRenderingContext2D;

function scratch(W: number, H: number): Ctx {
  const c = document.createElement("canvas");
  c.width = W;
  c.height = H;
  return c.getContext("2d", { willReadFrequently: false })!;
}

/** Load every font the document could draw with (including the typed title kept behind title art). */
export async function loadDocFonts(doc: CardDoc, fonts: FontBook): Promise<void> {
  await Promise.all(
    doc.layers
      .filter((l): l is TextLayer => l.type === "text")
      .flatMap((l) => [fonts.load(l.font, l.weight), ...(l.bold ? [fonts.load(l.font, l.bold_weight ?? 700)] : [])]),
  );
}

/** Soft shadow: paint a mask, blur it (Gaussian, sigma = blur × height), tint, fade. Same as Pillow's
 *  GaussianBlur + point(p × opacity) + paste. */
function drawShadow(ctx: Ctx, W: number, H: number, shadow: Shadow, paint: (m: Ctx) => void): void {
  const mask = scratch(W, H);
  paint(mask);
  const blurred = scratch(W, H);
  blurred.filter = `blur(${Math.max(1.0, (shadow.blur ?? 0.004) * H)}px)`;
  blurred.drawImage(mask.canvas, 0, 0);
  blurred.filter = "none";
  blurred.globalCompositeOperation = "source-in";
  blurred.fillStyle = shadow.color ?? "#000000";
  blurred.fillRect(0, 0, W, H);
  ctx.save();
  ctx.globalAlpha = shadow.opacity ?? 0.4;
  ctx.drawImage(blurred.canvas, 0, 0);
  ctx.restore();
}

/** Same rounding as snap() on the server. */
export const snap = (v: number) => Math.floor(v + 0.5);

/** Letters are drawn SUPERSAMPLE times larger and box-averaged down, exactly as the server does,
 *  so font hinting and anti-aliasing differences between FreeType and the browser vanish. */
export const SUPERSAMPLE = 4;

type Place = [string, number, number, number]; // char, x, y on the supersampled grid, 1 if bold

/** The bold letters of a layer's first line (the season or episode number): font, start, end. */
type Bold = [ResolvedFont, number, number];

function boldPart(fonts: FontBook, layer: TextLayer): Bold | null {
  const span = layer.bold;
  if (!span || span.length !== 2 || !(span[0] >= 0 && span[0] < span[1])) return null;
  return [fonts.resolve(layer.font, layer.bold_weight ?? 700).resolved, span[0], span[1]];
}

/** Width of a line with its bold part (like line_width(..., bold) on the server). Chars by code point. */
function lineWidthBold(fonts: FontBook, font: ResolvedFont, line: string, px: number, tracking: number, bold: Bold | null): number {
  if (!bold) return fonts.lineWidth(font, line, px, tracking);
  const chars = [...line];
  let w = 0;
  chars.forEach((ch, j) => (w += fonts.advance(bold[1] <= j && j < bold[2] ? bold[0] : font, ch, px)));
  return w + tracking * Math.max(0, chars.length - 1);
}

function letterPositions(
  fonts: FontBook, font: ResolvedFont, px: number, lines: string[], x: number, baseline: number, step: number,
  tracking: number, align: string, bold: Bold | null = null,
): Place[] {
  const K = SUPERSAMPLE;
  const out: Place[] = [];
  lines.forEach((line, i) => {
    const b = i === 0 ? bold : null;
    let cursor = align === "right" ? x - lineWidthBold(fonts, font, line, px, tracking, b) : x;
    [...line].forEach((ch, j) => {
      const isBold = b !== null && b[1] <= j && j < b[2];
      if (!/\s/.test(ch)) out.push([ch, snap(cursor * K), snap((baseline + i * step) * K), isBold ? 1 : 0]);
      cursor += fonts.advance(isBold ? b[0] : font, ch, px) + tracking;
    });
  });
  return out;
}

type Mask = { alpha: Uint8ClampedArray; x: number; y: number; w: number; h: number; base?: Mask };

const floorTo = (v: number, k: number) => Math.floor(v / k) * k;
const ceilTo = (v: number, k: number) => Math.ceil(v / k) * k;

// Masks are reused when the text only moves by whole pixels (dragging in the editor).
const maskCache = new Map<string, Mask>();
const tintCache = new Map<Mask, Map<string, HTMLCanvasElement>>();

/** Coverage of the letters (plus outline when strokeW > 0) at 1x, like glyph_mask() on the server. */
function glyphMask(font: ResolvedFont, px: number, places: Place[], strokeW = 0, bold: ResolvedFont | null = null): Mask | null {
  if (!places.length) return null;
  const K = SUPERSAMPLE;
  const bx = floorTo(places[0][1], K);
  const by = floorTo(places[0][2], K);
  const rel: Place[] = places.map(([ch, x, y, b]) => [ch, x - bx, y - by, b]);
  const boldKey = bold ? `${bold.css}|${bold.weight}` : "";
  const key = `${font.css}|${font.weight}|${boldKey}|${px}|${strokeW}|${JSON.stringify(rel)}`;
  let mask = maskCache.get(key);
  if (!mask) {
    mask = buildMask(font, px, rel, strokeW, bold);
    if (maskCache.size > 96) {
      const first = maskCache.keys().next().value as string;
      const old = maskCache.get(first);
      if (old) tintCache.delete(old);
      maskCache.delete(first);
    }
    maskCache.set(key, mask);
  }
  return { ...mask, x: mask.x + bx / K, y: mask.y + by / K, base: mask };
}

function buildMask(font: ResolvedFont, px: number, places: Place[], strokeW: number, bold: ResolvedFont | null = null): Mask {
  const K = SUPERSAMPLE;
  const pad = (strokeW + 2) * K + Math.floor((px * K) / 2);
  const xs = places.map((p) => p[1]);
  const ys = places.map((p) => p[2]);
  const x0 = floorTo(Math.min(...xs) - pad - px * K, K);
  const x1 = ceilTo(Math.max(...xs) + pad + px * K * 2, K);
  const y0 = floorTo(Math.min(...ys) - pad - px * K * 2, K);
  const y1 = ceilTo(Math.max(...ys) + pad + px * K, K);
  const big = scratch(x1 - x0, y1 - y0);
  setFont(big, font, px * K);
  big.fillStyle = "#ffffff";
  if (strokeW) {
    big.strokeStyle = "#ffffff";
    big.lineWidth = strokeW * K * 2;
    big.lineJoin = "round";
    big.lineCap = "round";
  }
  let current = 0;
  for (const [ch, gx, gy, b] of places) {
    const want = b && bold ? 1 : 0;
    if (want !== current) {
      setFont(big, want ? bold! : font, px * K);
      current = want;
    }
    if (strokeW) big.strokeText(ch, gx - x0, gy - y0);
    big.fillText(ch, gx - x0, gy - y0);
  }
  const src = big.getImageData(0, 0, x1 - x0, y1 - y0).data;
  const bw = x1 - x0;
  const w = bw / K;
  const h = (y1 - y0) / K;
  const alpha = new Uint8ClampedArray(w * h);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      let sum = 0;
      for (let dy = 0; dy < K; dy++) {
        let i = ((y * K + dy) * bw + x * K) * 4 + 3;
        for (let dx = 0; dx < K; dx++, i += 4) sum += src[i];
      }
      alpha[y * w + x] = (sum + (K * K) / 2) / (K * K);
    }
  }
  return { alpha, x: x0 / K, y: y0 / K, w, h };
}

/** A solid colour with the mask as its alpha, on its own canvas. */
function maskCanvas(mask: Mask, color: string): HTMLCanvasElement {
  const base = mask.base ?? mask;
  let tints = tintCache.get(base);
  if (!tints) tintCache.set(base, (tints = new Map()));
  const hit = tints.get(color);
  if (hit) return hit;
  const c = scratch(mask.w, mask.h);
  const [r, g, b] = hexToRgb(color);
  const img = c.createImageData(mask.w, mask.h);
  for (let i = 0; i < mask.alpha.length; i++) {
    img.data[i * 4] = r;
    img.data[i * 4 + 1] = g;
    img.data[i * 4 + 2] = b;
    img.data[i * 4 + 3] = mask.alpha[i];
  }
  c.putImageData(img, 0, 0);
  tints.set(color, c.canvas);
  return c.canvas;
}

function setFont(ctx: Ctx, font: ResolvedFont, px: number): void {
  ctx.font = fontString(font, px);
  ctx.textBaseline = "alphabetic";
  ctx.textAlign = "left";
  const c = ctx as Ctx & { fontKerning?: string; letterSpacing?: string };
  c.fontKerning = "none";
  if ("letterSpacing" in c) c.letterSpacing = "0px";
}

export function drawTextLayer(ctx: Ctx, layer: TextLayer, fonts: FontBook, W: number, H: number): void {
  const px = textPx(layer.size, H);
  const { resolved: font } = fonts.resolve(layer.font, layer.weight);
  const tracking = (layer.tracking ?? 0) * px;
  const step = px * (layer.line_height ?? 1.05);
  const x = layer.x * W;
  const y = layer.y * H + font.ascent * px; // first baseline
  const align = layer.align ?? "left";
  const lines = layer.lines?.length ? layer.lines : [layer.text ?? ""];
  const bold = boldPart(fonts, layer);
  const boldFont = bold ? bold[0] : null;

  if (layer.shadow) {
    const sh = layer.shadow;
    const places = letterPositions(fonts, font, px, lines, x + (sh.dx ?? 0) * H, y + (sh.dy ?? 0.002) * H, step, tracking, align, bold);
    const mask = glyphMask(font, px, places, 0, boldFont);
    if (mask) drawShadow(ctx, W, H, sh, (m) => m.drawImage(maskCanvas(mask, "#ffffff"), mask.x, mask.y));
  }
  const places = letterPositions(fonts, font, px, lines, x, y, step, tracking, align, bold);
  if (layer.stroke) {
    const strokeW = Math.max(1, pyRound((layer.stroke.width ?? 0.03) * px));
    const mask = glyphMask(font, px, places, strokeW, boldFont);
    if (mask) ctx.drawImage(maskCanvas(mask, layer.stroke.color ?? "#000000"), mask.x, mask.y);
  }
  const mask = glyphMask(font, px, places, 0, boldFont);
  if (mask) ctx.drawImage(maskCanvas(mask, layer.color ?? "#FFFFFF"), mask.x, mask.y);
}

export function artRect(layer: ArtLayer, W: number, H: number): { x: number; y: number; w: number; h: number } {
  return {
    x: pyRound(layer.x * W),
    y: pyRound(layer.y * H),
    w: Math.max(1, pyRound(layer.w * W)),
    h: Math.max(1, pyRound(layer.h * H)),
  };
}

export function drawArtLayer(ctx: Ctx, layer: ArtLayer, art: CanvasImageSource, W: number, H: number): void {
  const r = artRect(layer, W, H);
  if (layer.shadow) {
    const sh = layer.shadow;
    drawShadow(ctx, W, H, sh, (m) => m.drawImage(art, r.x + pyRound((sh.dx ?? 0) * H), r.y + pyRound((sh.dy ?? 0.002) * H), r.w, r.h));
  }
  ctx.drawImage(art, r.x, r.y, r.w, r.h);
}

/** Draw the whole card. Fonts must already be loaded (loadDocFonts). */
export function renderCard(ctx: Ctx, doc: CardDoc, src: CardSources): void {
  const [W, H] = canvasSize(doc);
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = "source-over";
  ctx.imageSmoothingQuality = "high";
  ctx.clearRect(0, 0, W, H);
  ctx.drawImage(src.background, 0, 0, W, H);
  // Title art that can't be drawn falls back to the typed title, like the server.
  const artOk = visibleArt(doc) === null || Boolean(src.art);
  for (const layer of drawnLayers(doc, artOk)) {
    if (layer.type === "scrim") {
      const b = scrimBounds(layer);
      const x0 = Math.floor(b.u0 * (W - 1));
      const y0 = Math.floor(b.v0 * (H - 1));
      const x1 = Math.min(W, Math.ceil(b.u1 * (W - 1)) + 1);
      const y1 = Math.min(H, Math.ceil(b.v1 * (H - 1)) + 1);
      if (x1 > x0 && y1 > y0) {
        const data = ctx.getImageData(x0, y0, x1 - x0, y1 - y0);
        applyScrim(data, layer, W, H, x0, y0);
        ctx.putImageData(data, x0, y0);
      }
    } else if (layer.type === "text") {
      drawTextLayer(ctx, layer, src.fonts, W, H);
    } else if (layer.type === "art" && src.art) {
      drawArtLayer(ctx, layer, src.art, W, H);
    }
  }
  ctx.restore();
}

// -- block measurement (for dragging; the server checks the rules again on save) ----------

export type Rect = { x: number; y: number; w: number; h: number };

export function layerRect(layer: TextLayer | ArtLayer, fonts: FontBook, W: number, H: number): Rect {
  if (layer.type === "art") return { x: layer.x, y: layer.y, w: layer.w, h: layer.h };
  const px = textPx(layer.size, H);
  const { resolved: font } = fonts.resolve(layer.font, layer.weight);
  const lines = layer.lines?.length ? layer.lines : [layer.text ?? ""];
  const tracking = (layer.tracking ?? 0) * px;
  const bold = boldPart(fonts, layer);
  const width = Math.max(...lines.map((l, i) => lineWidthBold(fonts, font, l, px, tracking, i === 0 ? bold : null)));
  const first = layer.y * H + font.ascent * px;
  const last = first + (lines.length - 1) * px * (layer.line_height ?? 1.05);
  const m = scratch(4, 4);
  setFont(m, font, px);
  const cap = m.measureText("H").actualBoundingBoxAscent;
  const x = layer.x * W;
  const left = layer.align === "right" ? x - width : x;
  return { x: left / W, y: (first - cap) / H, w: width / W, h: (last - first + cap) / H };
}

export function textBlock(doc: CardDoc, fonts: FontBook, artOk: boolean): Rect | null {
  const [W, H] = canvasSize(doc);
  const rects = drawnLayers(doc, artOk)
    .filter((l): l is TextLayer | ArtLayer => l.type === "text" || l.type === "art")
    .map((l) => layerRect(l, fonts, W, H));
  if (!rects.length) return null;
  const x0 = Math.min(...rects.map((r) => r.x));
  const y0 = Math.min(...rects.map((r) => r.y));
  const x1 = Math.max(...rects.map((r) => r.x + r.w));
  const y1 = Math.max(...rects.map((r) => r.y + r.h));
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}
