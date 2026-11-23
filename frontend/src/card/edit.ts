// Small, pure edits to a layer document for the editor (the server checks the rules on save).

import type { CardDoc, Layer, ScrimLayer, TextLayer } from "./doc";
import type { Rect } from "./render";

export const MARGIN = 0.05;
export const TOP_LIMIT = 0.3;

export const ZONES = ["bottom_left", "bottom_center", "bottom_right", "middle_left", "middle_right"] as const;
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
