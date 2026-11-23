// The card layer document (see docs/FrameTxt-Plan.md "Layer model"). Positions and sizes
// are fractions of the canvas; the canvas is 1920×1080.

export type Shadow = { dx?: number; dy?: number; blur?: number; opacity?: number; color?: string };
export type Stroke = { width?: number; color?: string };
export type ScrimBox = { x: number; y: number; w: number; h: number };

export type ImageLayer = { id: string; type: "image"; still_id?: number; fit?: string; locked?: boolean; hidden?: boolean };
export type ScrimLayer = {
  id: string;
  type: "scrim";
  style?: string; // vignette / gradient / soft / band / none
  anchor?: string; // bottom_left / bottom_right / bottom_center / middle_left / middle_right
  opacity?: number;
  color?: string;
  extent?: number;
  box?: ScrimBox | null;
  hidden?: boolean;
};
export type TextLayer = {
  id: string;
  type: "text";
  text: string;
  lines?: string[];
  case?: string;
  font?: string;
  weight?: number | null;
  /** Letters [start, end) of the first line drawn at bold_weight (the season or episode number). */
  bold?: [number, number] | null;
  bold_weight?: number | null;
  /** A picture drawn in place of letters [start, end) of the first line (the S/E separator). w, h and
   *  mid (its centre above the baseline) are fractions of the text size; tint: drawn in the text colour. */
  icon?: { asset_id: number; start: number; end: number; w: number; h: number; mid: number; tint?: boolean } | null;
  size: number;
  tracking?: number;
  line_height?: number;
  color?: string;
  align?: "left" | "right" | "center";
  x: number;
  y: number;
  max_width?: number;
  max_lines?: number;
  shadow?: Shadow | null;
  stroke?: Stroke | null;
  hidden?: boolean;
};
export type ArtLayer = {
  id: string;
  type: "art";
  asset_id: number;
  text?: string;
  label?: string | null;
  align?: "left" | "right" | "center";
  x: number;
  y: number;
  w: number;
  h: number;
  shadow?: Shadow | null;
  sample_asset_id?: number | null;
  hidden?: boolean;
};
export type Layer = ImageLayer | ScrimLayer | TextLayer | ArtLayer;

export type CardDoc = {
  canvas?: { width: number; height: number };
  zone?: string;
  layers: Layer[];
  layout_source?: string;
};

export const CANVAS = { width: 1920, height: 1080 };

export function canvasSize(doc: CardDoc): [number, number] {
  return [doc.canvas?.width ?? CANVAS.width, doc.canvas?.height ?? CANVAS.height];
}

/** Python's round(): halves go to the even neighbour. The server uses it for pixel sizes. */
export function pyRound(x: number): number {
  const f = Math.floor(x);
  const diff = x - f;
  if (Math.abs(diff - 0.5) < 1e-9) return f % 2 === 0 ? f : f + 1;
  return Math.round(x);
}

export function textPx(size: number, height: number): number {
  return Math.max(1, pyRound(size * height));
}

export function visibleArt(doc: CardDoc): ArtLayer | null {
  return (doc.layers.find((l) => l.type === "art" && !l.hidden) as ArtLayer | undefined) ?? null;
}

/** Layers that get drawn, with the renderer's fallback: when the title art can't be drawn,
 *  the typed title and S/E line hidden behind it come back. */
export function drawnLayers(doc: CardDoc, artOk: boolean): Layer[] {
  const art = visibleArt(doc);
  return doc.layers.filter((l) => {
    if (l.type === "art") return l === art && artOk;
    if (l.hidden) return (l.id === "title" || l.id === "label") && art !== null && !artOk;
    return true;
  });
}
