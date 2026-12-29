// A short message at the bottom of the window, for something started away from the page it's about (quick search).
import { useEffect, useState } from "react";
import { cx } from "./ui";

const EVENT = "frametxt:say";
type Said = { text: string; failed: boolean; id: number };
let last = 0;

export function say(text: string, failed = false) {
  window.dispatchEvent(new CustomEvent<Said>(EVENT, { detail: { text, failed, id: ++last } }));
}

export function Said() {
  const [said, setSaid] = useState<Said | null>(null);
  useEffect(() => {
    const hear = (e: Event) => setSaid((e as CustomEvent<Said>).detail);
    window.addEventListener(EVENT, hear);
    return () => window.removeEventListener(EVENT, hear);
  }, []);
  useEffect(() => {
    if (!said) return;
    const t = window.setTimeout(() => setSaid(null), 7000);
    return () => window.clearTimeout(t);
  }, [said]);
  return (
    <div aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-[calc(var(--tabbar,61px)+env(safe-area-inset-bottom)+16px)] z-50 flex justify-center px-4 md:bottom-6">
      {said && <span className={cx("pointer-events-auto rounded-lg border bg-popover px-4 py-3 text-sm font-medium shadow-[0_16px_40px_rgba(0,0,0,0.45)]", said.failed ? "border-failed" : "border-edge")}>{said.text}</span>}
    </div>
  );
}
