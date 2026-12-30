// Magic UI's Number Ticker without its motion library: a count that changes runs to its new value.
// It starts at the right value, and "Less motion" changes it at once.
import { useEffect, useRef, useState } from "react";
import { fmt } from "@/api";
import { motionOk } from "@/a11y";

const TIME = 600;

export function NumberTicker({ value }: { value: number }) {
  const [shown, setShown] = useState(value);
  const at = useRef(value);
  useEffect(() => {
    const from = at.current;
    const set = (n: number) => setShown((at.current = n));
    if (from === value) return;
    if (!motionOk()) return set(value);
    const start = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const t = Math.min(1, Math.max(0, (now - start) / TIME));
      set(t === 1 ? value : Math.round(from + (value - from) * (1 - (1 - t) ** 3)));
      if (t < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [value]);
  return <span className="tabular-nums">{fmt(shown)}</span>;
}
