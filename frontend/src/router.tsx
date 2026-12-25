// A very small client-side router (enough for five screens, no dependency).
import { useEffect, useState, type AnchorHTMLAttributes, type MouseEvent } from "react";

const EVENT = "frametxt:navigate";

export function navigate(to: string, replace = false, keepScroll = false) {
  if (to === window.location.pathname + window.location.search) return;
  if (replace) window.history.replaceState(null, "", to);
  else window.history.pushState(null, "", to);
  window.dispatchEvent(new Event(EVENT));
  if (!keepScroll) window.scrollTo(0, 0);
}

export function usePath(): string {
  const [path, setPath] = useState(window.location.pathname);
  useEffect(() => {
    const update = () => setPath(window.location.pathname);
    window.addEventListener("popstate", update);
    window.addEventListener(EVENT, update);
    return () => {
      window.removeEventListener("popstate", update);
      window.removeEventListener(EVENT, update);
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
    window.addEventListener(EVENT, update);
    return () => {
      window.removeEventListener("popstate", update);
      window.removeEventListener(EVENT, update);
    };
  }, []);
  return new URLSearchParams(search);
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
    navigate(href);
  };
  return <a href={href} onClick={handle} {...rest} />;
}
