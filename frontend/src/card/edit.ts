// Small, pure edits to a layer document for the editor (the server checks the rules on save).

import type { CardDoc, Layer, ScrimLayer, TextLayer } from "./doc";
import type { Rect } from "./render";

export const MARGIN = 0.05;
export const TOP_LIMIT = 0.3;

export const ZONE_NAMES: Record<string, string> = {
  bottom_left: "Bottom left",
  bottom_center: "Bottom centre",
  bottom_right: "Bottom right",
  middle_left: "Middle left",
  middle_right: "Middle right",
};

export function clone(doc: CardDoc): CardDoc {
  return JSON.parse(JSON.stringify(doc)) as CardDoc;
}

const round5 = (v: number) => Math.round(v * 1e5) / 1e5;
const round4 = (v: number) => Math.round(v * 1e4) / 1e4;

/** Move the text (and title art, and the scrim around it) by dx/dy, in fractions of the card. */
export function moved(doc: CardDoc, dx: number, dy: number): CardDoc {
  const out = clone(doc);
  for (const l of out.layers) {
    if (l.type === "text" || l.type === "art") {
      l.x = round5(l.x + dx);
      l.y = round5(l.y + dy);
    } else if (l.type === "scrim" && l.box) {
      l.box = { ...l.box, x: round4(l.box.x + dx), y: round4(l.box.y + dy) };
    }
  }
  return out;
}

/** Whether old title art stands in for the typed title. */
export function showsArt(doc: CardDoc): boolean {
  return doc.layers.some((l) => l.type === "art" && !l.hidden);
}

/** `to`, a redraw of `from` in the same spot, with what was set by hand on `from` still there: where the text is (by the
 * side it leans on, so a longer title grows away from it), how strong the shadow is, and the letters' own shadow.
 * `a`: where the text was put, `b`: where the redraw has it (null: not known, so it isn't moved). */
export function keepByHand(from: CardDoc, to: CardDoc, a: Rect | null, b: Rect | null): CardDoc {
  const out = clone(to);
  const strength = scrimOf(from);
  for (const l of out.layers) {
    if (l.type === "scrim" && strength && l.style === strength.style) l.opacity = strength.opacity;
    if (l.type === "text" && (l.id === "title" || l.id === "label") && !showsArt(from)) l.shadow = textLayer(from, l.id)?.shadow;
  }
  if (!a || !b || from.zone !== to.zone) return out;
  const along = (way: "start" | "middle" | "end", at: number, size: number) => at + (way === "start" ? 0 : way === "end" ? size : size / 2);
  const side = to.zone?.endsWith("left") ? "start" : to.zone?.endsWith("right") ? "end" : "middle";
  const edge = to.zone?.startsWith("bottom") ? "end" : "middle";
  const [dx, dy] = clampMove(b, along(side, a.x, a.w) - along(side, b.x, b.w), along(edge, a.y, a.h) - along(edge, b.y, b.h));
  return Math.abs(dx) < 0.002 && Math.abs(dy) < 0.002 ? out : moved(out, dx, dy);
}

/** `to`, a redraw that was asked for when the card was `from`, with the shadow changes made since (up to `latest`). */
export function keepSince(from: CardDoc, latest: CardDoc, to: CardDoc): CardDoc {
  const out = clone(to);
  const [was, is] = [scrimOf(from), scrimOf(latest)];
  for (const l of out.layers) {
    if (l.type === "scrim" && was && is && was.opacity !== is.opacity) l.opacity = is.opacity;
    if (l.type === "text" && (l.id === "title" || l.id === "label")) {
      const [before, after] = [textLayer(from, l.id)?.shadow, textLayer(latest, l.id)?.shadow];
      if (JSON.stringify(before) !== JSON.stringify(after)) l.shadow = after;
    }
  }
  return out;
}

/** How far the block may move and still follow the rules (margins, never in the top part). */
export function clampMove(block: Rect, dx: number, dy: number): [number, number] {
  const minDx = MARGIN - block.x;
  const maxDx = 1 - MARGIN - (block.x + block.w);
  const minDy = TOP_LIMIT - block.y;
  const maxDy = 1 - MARGIN - (block.y + block.h);
  return [Math.min(maxDx, Math.max(minDx, dx)), Math.min(maxDy, Math.max(minDy, dy))];
}

/** Like zone_of() on the server: a bottom block centred within 3% of the middle is "bottom centre". */
export function zoneOf(block: Rect): string {
  const mid = block.x + block.w / 2;
  const bottom = block.y + block.h > 0.8;
  if (bottom && Math.abs(mid - 0.5) <= 0.03) return "bottom_center";
  return `${bottom ? "bottom" : "middle"}_${mid < 0.5 ? "left" : "right"}`;
}

/** After a drag: the scrim leans toward the side and edge the text now sits on. */
export function withZone(doc: CardDoc, zone: string): CardDoc {
  const out = clone(doc);
  out.zone = zone;
  const scrim = out.layers.find((l): l is ScrimLayer => l.type === "scrim");
  if (scrim) scrim.anchor = zone;
  return out;
}

export function scrimOf(doc: CardDoc): ScrimLayer | undefined {
  return doc.layers.find((l): l is ScrimLayer => l.type === "scrim");
}

export function textLayer(doc: CardDoc, id: "title" | "label"): TextLayer | undefined {
  return doc.layers.find((l): l is TextLayer => l.type === "text" && l.id === id);
}

export function updateLayer<T extends Layer>(doc: CardDoc, pick: (l: Layer) => l is T, change: (l: T) => void): CardDoc {
  const out = clone(doc);
  const layer = out.layers.find(pick);
  if (layer) change(layer);
  return out;
}

export function sameDoc(a: CardDoc | null, b: CardDoc | null): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}
