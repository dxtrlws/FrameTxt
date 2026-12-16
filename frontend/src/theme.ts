// Settings → Appearance → Theme. Kept in this browser only (localStorage), so a phone and a laptop can differ.
// The script in index.html sets data-theme on <html> before the first paint; this keeps it in step after that.
import { useSyncExternalStore } from "react";

export type ThemeChoice = "dark" | "light" | "system";
export type Theme = "dark" | "light";

const KEY = "frametxt.theme";
const query = () => window.matchMedia("(prefers-color-scheme: light)");
const listeners = new Set<() => void>();

export function themeChoice(): ThemeChoice {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "system" ? v : "dark";
  } catch {
    return "dark";
  }
}

function resolve(choice: ThemeChoice): Theme {
  if (choice === "system") return query().matches ? "light" : "dark";
  return choice;
}

function apply(): void {
  const theme = resolve(themeChoice());
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "light" ? "#F4F4F5" : "#121214");
  listeners.forEach((l) => l());
}

export function setThemeChoice(choice: ThemeChoice): void {
  try {
    localStorage.setItem(KEY, choice);
  } catch {
    // private mode: it lasts until the page is reloaded
  }
  apply();
}

let started = false;
/** Called once at start-up: follows the device when "Match this device" is picked, and other tabs. */
export function startTheme(): void {
  if (started) return;
  started = true;
  apply();
  query().addEventListener("change", apply);
  window.addEventListener("storage", (e) => e.key === KEY && apply());
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

/** The theme showing now (a device setting already worked out). */
export function useTheme(): Theme {
  return useSyncExternalStore(subscribe, () => resolve(themeChoice()));
}

export function useThemeChoice(): ThemeChoice {
  return useSyncExternalStore(subscribe, themeChoice);
}
