// A very small client-side router (enough for five screens, no dependency).
import { useEffect, useState, type AnchorHTMLAttributes, type MouseEvent } from "react";

/** Sent on every move to another page inside FrameTxt. */
export const NAVIGATE_EVENT = "frametxt:navigate";

export function navigate(to: string, replace = false, keepScroll = false) {
  if (to === window.location.pathname + window.location.search) return;
  if (replace) window.history.replaceState(null, "", to);
  else window.history.pushState(null, "", to);
  window.dispatchEvent(new Event(NAVIGATE_EVENT));
  if (!keepScroll) window.scrollTo(0, 0);
}

let leaving: (() => Promise<boolean>) | null = null;

/** Asks before links and quick search leave this page: `ask` answers whether to go (null: nothing to lose). */
export function useAskBeforeLeaving(ask: (() => Promise<boolean>) | null) {
  useEffect(() => {
    leaving = ask;
    return () => {
      leaving = null;
    };
  });
}

/** Goes to another page, unless this one has something to lose and you'd rather stay. */
export async function leaveTo(to: string, replace = false) {
  if (!leaving || (await leaving())) navigate(to, replace);
}

export function usePath(): string {
  const [path, setPath] = useState(window.location.pathname);
  useEffect(() => {
    const update = () => setPath(window.location.pathname);
    window.addEventListener("popstate", update);
    window.addEventListener(NAVIGATE_EVENT, update);
    return () => {
      window.removeEventListener("popstate", update);
      window.removeEventListener(NAVIGATE_EVENT, update);
    };
  }, []);
  return path;
}

/** The query string, kept up to date like `usePath`. */
export function useSearch(): URLSearchParams {
  const [search, setSearch] = useState(window.location.search);
  useEffect(() => {
    const update = () => setSearch(window.location.search);
    window.addEventListener("popstate", update);
    window.addEventListener(NAVIGATE_EVENT, update);
    return () => {
      window.removeEventListener("popstate", update);
      window.removeEventListener(NAVIGATE_EVENT, update);
    };
  }, []);
  return new URLSearchParams(search);
}

/** Shows the part of the page an address points at (`/settings/tmdb#media-folder`). What's above it may still be loading and
 *  push it down, so it's kept in view for a moment, until you scroll, press or type. */
export function useShowPart() {
  useEffect(() => {
    let frame = 0;
    const stop = () => cancelAnimationFrame(frame);
    const show = () => {
      stop();
      const id = window.location.hash.slice(1);
      if (!id) return;
      const until = performance.now() + 2500;
      const step = () => {
        document.getElementById(id)?.scrollIntoView();
        if (performance.now() < until) frame = requestAnimationFrame(step);
      };
      frame = requestAnimationFrame(step);
    };
    show();
    const mine = ["wheel", "touchstart", "pointerdown", "keydown"];
    window.addEventListener(NAVIGATE_EVENT, show);
    for (const e of mine) window.addEventListener(e, stop, { passive: true });
    return () => {
      stop();
      window.removeEventListener(NAVIGATE_EVENT, show);
      for (const e of mine) window.removeEventListener(e, stop);
    };
  }, []);
}

/** Whether a full address (https://frametxt.example.com) is another one than FrameTxt is open at now. */
export function isElsewhere(address: string): boolean {
  try {
    return new URL(address).origin !== window.location.origin;
  } catch {
    return false; // not an address, or not yet
  }
}

/** Runs when the browser shows this page again as it was left (Back from another site). */
export function useShownAgain(run: () => void) {
  useEffect(() => {
    const shown = (e: PageTransitionEvent) => e.persisted && run();
    window.addEventListener("pageshow", shown);
    return () => window.removeEventListener("pageshow", shown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
}

export function Link({ href, onClick, ...rest }: AnchorHTMLAttributes<HTMLAnchorElement> & { href: string }) {
  const handle = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    void leaveTo(href);
  };
  return <a href={href} onClick={handle} {...rest} />;
}
