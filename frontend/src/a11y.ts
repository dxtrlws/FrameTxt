// Settings → Appearance → Accessibility: text size, motion and contrast. Kept in this browser only (localStorage),
// like the theme. The script in index.html sets the data- attributes on <html> before the first paint; index.css
// does the rest (zoom for text size, token overrides for contrast, no transitions for less motion).
import { useSyncExternalStore } from "react";

export type TextSize = "default" | "larger" | "largest";
export type Motion = "system" | "less" | "full";
export type A11y = { textSize: TextSize; motion: Motion; contrast: boolean };

const KEYS = { textSize: "frametxt.textsize", motion: "frametxt.motion", contrast: "frametxt.contrast" } as const;
/** How much bigger each text size makes the page. Keep in step with index.css and index.html. */
export const ZOOM: Record<TextSize, number> = { default: 1, larger: 1.125, largest: 1.25 };

const reduceQuery = () => window.matchMedia("(prefers-reduced-motion: reduce)");
const listeners = new Set<() => void>();

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

let cached: A11y | null = null;
let cacheKey = "";
export function a11y(): A11y {
  const t = read(KEYS.textSize);
  const m = read(KEYS.motion);
  const c = read(KEYS.contrast);
  const key = `${t}|${m}|${c}`;
  if (!cached || key !== cacheKey) {
    cacheKey = key;
    cached = {
      textSize: t === "larger" || t === "largest" ? t : "default",
      motion: m === "less" || m === "full" ? m : "system",
      contrast: c === "more",
    };
  }
  return cached;
}

/** False when motion should be kept down: "Less motion", or "Match this device" with reduce motion on. */
export function motionOk(): boolean {
  const { motion } = a11y();
  if (motion === "system") return !reduceQuery().matches;
  return motion === "full";
}

/** The page's zoom from Text size (1 at Default). */
export function pageZoom(): number {
  return ZOOM[a11y().textSize];
}

function apply(): void {
  const { textSize, motion, contrast } = a11y();
  const root = document.documentElement;
  if (textSize === "default") delete root.dataset.textSize;
  else root.dataset.textSize = textSize;
  if (motion === "system") delete root.dataset.motion;
  else root.dataset.motion = motion;
  if (contrast) root.dataset.contrast = "more";
  else delete root.dataset.contrast;
  measureView();
  listeners.forEach((l) => l());
}

/** Safari leaves the zoom out of vh and vw, other browsers don't: compares them with what really fills the window. */
function measureView(): void {
  const probe = (style: string) => {
    const el = document.createElement("div");
    el.style.cssText = `position:fixed;visibility:hidden;top:0;width:0;${style}`;
    document.body.append(el);
    const { height } = el.getBoundingClientRect();
    el.remove();
    return height;
  };
  const root = document.documentElement.style;
  root.removeProperty("--view-zoom");
  if (pageZoom() === 1) return;
  const ratio = probe("height:100dvh") / probe("bottom:0");
  if (Math.abs(ratio - 1) < Math.abs(ratio - pageZoom())) root.setProperty("--view-zoom", "1");
}

export function setA11y(change: Partial<A11y>): void {
  try {
    if (change.textSize) localStorage.setItem(KEYS.textSize, change.textSize);
    if (change.motion) localStorage.setItem(KEYS.motion, change.motion);
    if (change.contrast !== undefined) localStorage.setItem(KEYS.contrast, change.contrast ? "more" : "normal");
  } catch {
    // private mode: it lasts until the page is reloaded
  }
  apply();
}

let started = false;
/** Called once at start-up: keeps other tabs and the device's reduce-motion setting in step. */
export function startA11y(): void {
  if (started) return;
  started = true;
  apply();
  reduceQuery().addEventListener("change", apply);
  window.addEventListener("storage", (e) => e.key?.startsWith("frametxt.") && apply());
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useA11y(): A11y {
  return useSyncExternalStore(subscribe, a11y);
}
