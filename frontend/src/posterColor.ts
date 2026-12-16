// The main colour of a show's poster, read in the browser from the same-origin poster image.
// The show page tints its top-left corner with it and uses a lighter version for its buttons.
import { useEffect, useState } from "react";

export type PosterColor = {
  /** For the glow behind the page (used at about 55% opacity). */
  glow: string;
  /** Light enough to read on the dark page: buttons, rings, links. */
  accent: string;
  /** The same two for the light theme: a pale glow, and a darker colour that reads on white. */
  glowLight: string;
  accentLight: string;
};

const cache = new Map<string, PosterColor | null>();

function hsl(r: number, g: number, b: number): [number, number, number] {
  r /= 255;
  g /= 255;
  b /= 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  let h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  h /= 6;
  return [h, s, l];
}

function hex(h: number, s: number, l: number): string {
  const f = (n: number) => {
    const k = (n + h * 12) % 12;
    const a = s * Math.min(l, 1 - l);
    const c = l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1));
    return Math.round(c * 255)
      .toString(16)
      .padStart(2, "0");
  };
  return `#${f(0)}${f(8)}${f(4)}`;
}

/** Average the colourful pixels (greys, near-black and near-white count for little). */
export function readPosterColor(img: HTMLImageElement): PosterColor | null {
  const w = 24;
  const h = 36;
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;
  ctx.drawImage(img, 0, 0, w, h);
  let data: Uint8ClampedArray;
  try {
    data = ctx.getImageData(0, 0, w, h).data;
  } catch {
    return null; // a cross-origin image taints the canvas
  }
  let r = 0;
  let g = 0;
  let b = 0;
  let total = 0;
  for (let i = 0; i < data.length; i += 4) {
    const [, s, l] = hsl(data[i], data[i + 1], data[i + 2]);
    const weight = s * s * (1 - Math.abs(l - 0.5) * 1.6);
    if (weight <= 0) continue;
    r += data[i] * weight;
    g += data[i + 1] * weight;
    b += data[i + 2] * weight;
    total += weight;
  }
  if (total < 0.5) return null; // a grey poster: keep the page neutral
  const [hue, sat] = hsl(r / total, g / total, b / total);
  const s = Math.max(0.45, Math.min(0.8, sat));
  return {
    glow: hex(hue, s, 0.34),
    accent: hex(hue, Math.min(0.7, s), 0.63),
    glowLight: hex(hue, s, 0.82),
    accentLight: hex(hue, Math.min(0.7, s), 0.36),
  };
}

export function usePosterColor(src: string | undefined): PosterColor | null {
  const [color, setColor] = useState<PosterColor | null>(() => (src ? (cache.get(src) ?? null) : null));
  useEffect(() => {
    if (!src) {
      setColor(null);
      return;
    }
    if (cache.has(src)) {
      setColor(cache.get(src) ?? null);
      return;
    }
    let live = true;
    const img = new Image();
    img.onload = () => {
      const c = readPosterColor(img);
      cache.set(src, c);
      if (live) setColor(c);
    };
    img.onerror = () => cache.set(src, null);
    img.src = src;
    return () => {
      live = false;
    };
  }, [src]);
  return color;
}
