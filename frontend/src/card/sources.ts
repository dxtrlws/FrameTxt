// What the browser renderer needs from the server: the fonts, the still at card size and
// the title art at its drawn size. Cached for the session (the font list is refetched when a new family turns up).

import { api } from "../api";
import { pyRound, visibleArt, type CardDoc } from "./doc";
import { FontBook, type FaceInfo } from "./fonts";

let book: Promise<FontBook> | null = null;

/** The server's fonts. Pass the families you're about to draw with: fonts can be added while the
 *  app is open (a title style matched to the poster installs its font), and a family the cached
 *  list doesn't know would silently fall back to the first font, so the list is fetched again. */
export async function fontBook(need: (string | undefined)[] = []): Promise<FontBook> {
  if (book) {
    const current = await book.catch(() => null);
    if (current && need.every((f) => !f || current.has(f))) return current;
    book = null;
  }
  if (!book) {
    book = api.get<{ faces: FaceInfo[] }>("/api/fonts/faces").then(
      (r) => new FontBook(r.faces, (f) => `/api/fonts/file?${new URLSearchParams({ family: f.family, key: f.key })}`),
    );
    book.catch(() => {
      book = null;
    });
  }
  return book;
}

const images = new Map<string, Promise<HTMLImageElement>>();

export function loadImage(url: string): Promise<HTMLImageElement> {
  let p = images.get(url);
  if (!p) {
    p = new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => reject(new Error(`Couldn't load ${url}`));
      img.src = url;
    });
    p.catch(() => images.delete(url));
    images.set(url, p);
  }
  return p;
}

export function stillOf(doc: CardDoc): number | null {
  const bg = doc.layers.find((l) => l.type === "image");
  return bg && bg.type === "image" ? (bg.still_id ?? null) : null;
}

export function stillCanvasUrl(stillId: number): string {
  return `/api/stills/${stillId}/canvas`;
}

/** The S/E line picture resized by the server to the size it's drawn at, or null (no picture, or it's missing). */
export async function loadIcon(doc: CardDoc): Promise<HTMLImageElement | null> {
  const layer = doc.layers.find((l) => l.type === "text" && l.icon);
  if (!layer || layer.type !== "text" || !layer.icon) return null;
  const H = doc.canvas?.height ?? 1080;
  const px = Math.max(1, pyRound(layer.size * H));
  const w = Math.max(1, pyRound(layer.icon.w * px));
  const h = Math.max(1, pyRound(layer.icon.h * px));
  try {
    return await loadImage(`/api/label-icons/${layer.icon.asset_id}?w=${w}&h=${h}`);
  } catch {
    return null;
  }
}

/** The title art resized by the server (same Lanczos resize as the JPG), or null if it's missing. */
export async function loadArt(doc: CardDoc): Promise<HTMLImageElement | null> {
  const art = visibleArt(doc);
  if (!art) return null;
  const W = doc.canvas?.width ?? 1920;
  const H = doc.canvas?.height ?? 1080;
  const w = Math.max(1, pyRound(art.w * W));
  const h = Math.max(1, pyRound(art.h * H));
  try {
    return await loadImage(`/api/art/${art.asset_id}?w=${w}&h=${h}`);
  } catch {
    return null;
  }
}
