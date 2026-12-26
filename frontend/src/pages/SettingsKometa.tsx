import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, fmt, type KometaSettings, type Status } from "../api";
import { Banner, cx, Spinner, Toggle } from "../ui";

/** Settings → Media servers, "Kometa and labels" section (Plex only; docs/Kometa-Plan.md). Designs: Paper, page "10 Kometa and labels". */

const GUIDE = "https://kometa.wiki/en/latest/files/overlays/";

const Mono = ({ children }: { children: ReactNode }) => <span className="font-mono text-text">{children}</span>;

function InfoIcon({ color = "currentColor" }: { color?: string }) {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden className="mt-px shrink-0">
      <circle cx="8" cy="8" r="6.5" fill="none" stroke={color} strokeWidth="1.5" />
      <path d="M8 7.2V11" fill="none" stroke={color} strokeWidth="1.5" strokeLinecap="round" />
      <circle cx="8" cy="5" r="0.9" fill={color} />
    </svg>
  );
}

const sameList = (a: string[], b: string[]) => a.length === b.length && a.every((x, i) => x === b[i]);
const has = (list: string[], name: string) => list.some((x) => x.toLowerCase() === name.toLowerCase());
const andList = (names: string[]) =>
  names.length <= 1 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;

export function KometaSection({ status }: { status: Status | null }) {
  const [st, setSt] = useState<KometaSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [howOpen, setHowOpen] = useState(false);
  const alive = useRef(true);

  const load = () => api.get<KometaSettings>("/api/kometa").then(setSt);
  useEffect(() => {
    alive.current = true;
    load().catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load these settings."));
    return () => {
      alive.current = false;
    };
  }, []);

  // Each change is saved at once; a refused one is put back as it was.
  const save = async (patch: Partial<KometaSettings>) => {
    if (!st) return;
    const before = st;
    const next = { ...st, ...patch };
    setSt(next);
    setError(null);
    try {
      setSt(
        await api.put<KometaSettings>("/api/kometa", {
          on: next.on,
          mode: next.mode,
          add: next.add,
          remove: next.remove,
          undo_on_restore: next.undo_on_restore,
        }),
      );
    } catch (e) {
      setSt(before);
      setError(e instanceof ApiError ? e.message : "Couldn't save that.");
    }
  };

  // "Check labels now": the same sync and change check as Media servers → Check now; the numbers come back after it.
  const checkNow = async () => {
    setChecking(true);
    setError(null);
    try {
      await api.post("/api/plex/check");
      for (let i = 0; i < 60 && alive.current; i++) {
        await new Promise((r) => window.setTimeout(r, 1500));
        const s = await api.get<Status>("/api/status");
        if (!s.sync || s.sync.status === "succeeded" || s.sync.status === "failed") break;
      }
      if (alive.current) await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't start the check.");
    }
    if (alive.current) setChecking(false);
  };

  const pickMode = (mode: KometaSettings["mode"]) => {
    if (!st || mode === st.mode) return;
    // Both modes take Overlay off; keeping the card clean needs a label for Kometa to skip.
    const remove = has(st.remove, "Overlay") ? st.remove : [...st.remove, "Overlay"];
    const add = mode === "skip" && !st.add.length ? ["FrameTxt"] : st.add;
    void save({ mode, add, remove: remove.filter((r) => !has(add, r)) });
  };

  const intro = (
    <div className="flex flex-col gap-1.5 px-1">
      <div className="flex items-center gap-3">
        <span className="label-caps flex-1">Kometa and labels</span>
        <button
          type="button"
          onClick={() => setHowOpen(true)}
          className="flex items-center gap-1.5 text-sm font-bold text-text hover:underline"
        >
          <InfoIcon />
          How it works
        </button>
      </div>
      <p className="text-xs text-muted">
        Change Plex labels when a card is sent, so Kometa puts its overlays on top of the card instead of over it.
      </p>
    </div>
  );

  if (!st)
    return (
      <section className="flex flex-col gap-3" aria-label="Kometa and labels">
        {intro}
        {error ? <Banner tone="error" title={error} /> : <Spinner className="text-muted" />}
        {howOpen && <HowItWorks onClose={() => setHowOpen(false)} />}
      </section>
    );

  const tag = st.add[0] ?? "FrameTxt";
  const stats =
    st.mode === "on_top"
      ? [
          { n: st.stats.sent, label: "cards sent", color: "text-text" },
          { n: st.stats.overlays_on_top, label: "with Kometa's overlays on top", color: "text-approved" },
          { n: st.stats.waiting, label: "waiting for Kometa's next run", color: "text-review" },
        ]
      : [
          { n: st.stats.sent, label: "cards sent", color: "text-text" },
          { n: st.stats.labelled, label: `labelled ${tag}, Kometa skips them`, color: "text-approved" },
          { n: st.stats.with_overlay, label: "still have Kometa's overlays", color: "text-stale" },
        ];
  const plexExtras = (status?.extras ?? []).filter((e) => e.kind === "plex");

  return (
    <section className="flex flex-col gap-3" aria-label="Kometa and labels">
      {intro}
      {error && <Banner tone="error" title={error} />}

      <div className="flex flex-col gap-2.5">
        <div className="flex items-center gap-4 rounded-[14px] bg-surface px-[18px] py-4">
          <div className="flex flex-1 flex-col gap-0.5">
            <span className="text-base leading-tight font-bold">I use Kometa overlays</span>
            <span className="text-sm leading-[18px] text-muted">
              {st.main_is_plex ? (
                st.stats.found_overlay ? (
                  <>
                    Found the <Mono>Overlay</Mono> label on {fmt(st.stats.found_overlay)}{" "}
                    {st.stats.found_overlay === 1 ? "episode" : "episodes"}.
                  </>
                ) : (
                  <>
                    No episode has Kometa's <Mono>Overlay</Mono> label yet.
                  </>
                )
              ) : (
                <>Labels change on {andList(plexExtras.map((e) => e.name))}, the Plex server that gets cards too.</>
              )}
            </span>
          </div>
          <Toggle checked={st.on} onChange={(on) => void save({ on })} label="I use Kometa overlays" />
        </div>

        {st.on && st.main_is_plex && (
          <div className="flex flex-col gap-3.5 rounded-[14px] bg-surface px-[18px] pt-4 pb-[18px]">
            <div className="flex items-center justify-between gap-3">
              <span className="label-caps">On Plex now</span>
              <button
                type="button"
                onClick={checkNow}
                disabled={checking}
                className="flex items-center gap-2 text-sm font-bold text-text hover:underline disabled:opacity-60"
              >
                {checking && <Spinner />}
                {checking ? "Checking…" : "Check labels now"}
              </button>
            </div>
            <div className="flex gap-3">
              {stats.map((s) => (
                <div key={s.label} className="flex flex-1 flex-col gap-0.5">
                  <span className={cx("text-[26px] leading-[30px] font-extrabold tracking-tight", s.color)}>{fmt(s.n)}</span>
                  <span className="text-xs text-muted">{s.label}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {st.on && (
        <div className="flex flex-col gap-3">
          <div className="flex flex-col rounded-[14px] bg-surface px-1.5 pb-1.5" role="radiogroup" aria-label="When a card is sent">
            <div className="px-3 pt-3.5 pb-2.5">
              <span className="label-caps">When a card is sent</span>
            </div>
            <ModeRow
              selected={st.mode === "on_top"}
              onPick={() => pickMode("on_top")}
              title="Kometa's overlays go on top of the card"
              tag="Recommended"
            >
              Removes the <Mono>Overlay</Mono> label, so Kometa's next run treats the card as the new picture and adds its badges
              over it.
            </ModeRow>
            <ModeRow selected={st.mode === "skip"} onPick={() => pickMode("skip")} title="Keep the card clean, no overlays">
              Adds a <Mono>{tag}</Mono> label. Tell Kometa to skip it with one line in your overlay file.
            </ModeRow>
            {st.mode === "skip" && <Snippet label={tag} />}
          </div>

          <div className="flex flex-col rounded-[14px] bg-surface">
            <div className="px-[18px] pt-3.5 pb-2.5">
              <span className="label-caps">Plex labels on the episode</span>
            </div>
            <div className="flex flex-col gap-2 border-b border-line px-[18px] pt-2.5 pb-3.5 sm:flex-row sm:items-center sm:gap-4">
              <span className="w-24 shrink-0 text-base leading-tight font-bold">Add</span>
              <LabelList
                names={st.add}
                max={st.max_labels}
                onChange={(add) => !sameList(add, st.add) && void save({ add, remove: st.remove.filter((r) => !has(add, r)) })}
              />
            </div>
            <div className="flex flex-col gap-2 border-b border-line px-[18px] py-3.5 sm:flex-row sm:items-center sm:gap-4">
              <span className="w-24 shrink-0 text-base leading-tight font-bold">Remove</span>
              <LabelList
                names={st.remove}
                max={st.max_labels}
                warm
                onChange={(remove) => !sameList(remove, st.remove) && void save({ remove, add: st.add.filter((a) => !has(remove, a)) })}
              />
            </div>
            <div className="flex items-center gap-4 px-[18px] pt-3.5 pb-4">
              <div className="flex flex-1 flex-col gap-0.5">
                <span className="text-base leading-tight font-bold">Put labels back on Restore</span>
                <span className="text-sm leading-[18px] text-muted">
                  {st.add.length || st.remove.length ? (
                    <>
                      Restore {st.add.length ? `takes ${andList(st.add)} off` : ""}
                      {st.add.length && st.remove.length ? " and " : ""}
                      {st.remove.length ? `adds ${andList(st.remove)} back` : ""}
                      {has(st.remove, "Overlay") ? ", so Kometa goes back to its own picture." : "."}
                    </>
                  ) : (
                    "Restore undoes the labels a send changed."
                  )}
                </span>
              </div>
              <Toggle checked={st.undo_on_restore} onChange={(undo_on_restore) => void save({ undo_on_restore })} label="Put labels back on Restore" />
            </div>
          </div>
        </div>
      )}

      {st.on && (
        <div className="flex items-start gap-3 rounded-lg border border-line px-4 py-3.5">
          <InfoIcon color="var(--color-muted)" />
          <p className="flex-1 text-sm leading-[19px] text-soft">
            {st.mode === "skip" && st.on
              ? "Overlay is removed in both modes: if Kometa still saw it on a skipped episode, it would put its old picture back over the card."
              : "FrameTxt never runs Kometa. When Kometa redraws a card with its overlays, FrameTxt knows, and the card doesn't go back to Review."}
          </p>
        </div>
      )}

      {howOpen && <HowItWorks onClose={() => setHowOpen(false)} />}
    </section>
  );
}

export function ModeRow({
  selected,
  onPick,
  title,
  tag,
  children,
}: {
  selected: boolean;
  onPick: () => void;
  title: string;
  tag?: string;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onPick}
      className={cx("flex gap-3.5 rounded-[10px] px-3 pt-3 pb-3.5 text-left", selected ? "bg-raised/70" : "hover:bg-raised/40")}
    >
      <span
        className={cx(
          "mt-px flex h-5 w-5 shrink-0 items-center justify-center rounded-full border-2",
          selected ? "border-accent" : "border-edge-strong",
        )}
      >
        {selected && <span className="h-2.5 w-2.5 rounded-full bg-accent" />}
      </span>
      <span className="flex flex-1 flex-col gap-0.5">
        <span className={cx("text-base leading-tight", selected ? "font-bold text-text" : "font-semibold text-soft")}>{title}</span>
        <span className="text-sm leading-[18px] text-muted">{children}</span>
      </span>
      {tag && (
        <span className="hidden shrink-0 self-start rounded-full border border-edge px-2 py-[3px] text-xs font-medium text-muted sm:block">
          {tag}
        </span>
      )}
    </button>
  );
}

function Snippet({ label }: { label: string }) {
  const [copied, setCopied] = useState(false);
  const text = `filters:\n  label.not: ${label}`;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div className="mx-3 mb-3 ml-[46px] flex flex-col gap-2 rounded-lg bg-ground p-3">
      <div className="flex items-center justify-between gap-3">
        <span className="text-xs text-muted">Add under each overlay's filters in your Kometa overlay file</span>
        <button type="button" onClick={copy} className="shrink-0 rounded-full bg-raised px-2.5 py-1 text-xs font-bold text-text hover:bg-hover">
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <pre className="font-mono text-xs leading-5 whitespace-pre-wrap">
        <span className="text-review">filters</span>:{"\n"}
        {"  "}
        <span className="text-review">label.not</span>: <span className="text-gold">{label}</span>
      </pre>
    </div>
  );
}

/** Label chips with "+ Add a label" (Enter adds, Escape cancels). */
function LabelList({ names, onChange, max, warm }: { names: string[]; onChange: (n: string[]) => void; max: number; warm?: boolean }) {
  const [adding, setAdding] = useState(false);
  const [text, setText] = useState("");
  const add = () => {
    const name = text.trim().replace(/\s+/g, " ");
    if (name && !has(names, name)) onChange([...names, name]);
    setText("");
    setAdding(false);
  };
  return (
    <div className="flex flex-1 flex-wrap items-center gap-2">
      {names.map((n) => (
        <span
          key={n}
          className={cx("flex items-center gap-2 rounded-full py-1.5 pr-2.5 pl-3", warm ? "bg-[rgb(224_168_106/14%)]" : "bg-raised")}
        >
          <span className={cx("font-mono text-sm leading-[18px]", warm ? "text-stale" : "text-text")}>{n}</span>
          <button
            type="button"
            aria-label={`Remove ${n}`}
            onClick={() => onChange(names.filter((x) => x !== n))}
            className={cx("text-sm leading-[18px] hover:text-text", warm ? "text-stale/80" : "text-subtle")}
          >
            ×
          </button>
        </span>
      ))}
      {adding ? (
        <input
          autoFocus
          value={text}
          maxLength={64}
          onChange={(e) => setText(e.target.value)}
          onBlur={add}
          onKeyDown={(e) => {
            if (e.key === "Enter") add();
            if (e.key === "Escape") {
              setText("");
              setAdding(false);
            }
          }}
          placeholder="Label"
          className="w-36 rounded-full border border-line bg-ground px-3 py-1.5 font-mono text-sm text-text outline-none focus:border-edge-strong"
        />
      ) : (
        names.length < max && (
          <button
            type="button"
            onClick={() => setAdding(true)}
            className="rounded-full border border-dashed border-edge-strong px-3 py-1.5 text-sm leading-[18px] font-semibold text-muted hover:text-text"
          >
            + Add a label
          </button>
        )
      )}
    </div>
  );
}

// -- How it works ---------------------------------------------------------------------

function Still({ badges }: { badges?: boolean }) {
  return (
    <div
      className="relative h-[112px] shrink-0 overflow-hidden rounded-[10px] md:h-[144px]"
      style={{ backgroundImage: "linear-gradient(135deg, #3b5c78 0%, #6e8fa6 45%, #d9b48a 100%)" }}
      aria-hidden
    >
      <div className="absolute inset-x-0 bottom-0 h-[84px]" style={{ backgroundImage: "linear-gradient(0deg, #0a0c108c 0%, #0a0c1000 100%)" }} />
      <div className="absolute bottom-3 left-3.5 flex flex-col gap-0.5 text-[#fff6e8]">
        <span className="text-[10px] leading-3 font-bold tracking-[0.14em]">S02 · E26</span>
        <span className="font-serif text-[22px] leading-6 font-bold">Sleepytime</span>
      </div>
      {badges && (
        <>
          <div className="absolute top-3 left-3 flex gap-1.5">
            <span className="rounded-sm bg-black/70 px-[7px] py-[3px] text-[11px] leading-[14px] font-extrabold text-white">4K</span>
            <span className="rounded-sm bg-black/70 px-[7px] py-[3px] text-[11px] leading-[14px] font-extrabold text-gold">DV · HDR</span>
          </div>
          <span className="absolute top-3 right-3 rounded-sm bg-black/70 px-[7px] py-[3px] text-[11px] leading-[14px] font-extrabold text-white">
            ★ 9.1
          </span>
        </>
      )}
    </div>
  );
}

const Pill = ({ children, className }: { children: ReactNode; className: string }) => (
  <span className={cx("rounded-full px-2.5 py-1 text-xs leading-4", className)}>{children}</span>
);

const STEPS: { when: string; title: string; text: string; badges?: boolean; pills: ReactNode }[] = [
  {
    when: "1 · Sending",
    title: "FrameTxt sends the card",
    text: "Uploads it, locks the picture, and changes the labels.",
    pills: (
      <>
        <Pill className="bg-[rgb(224_168_106/14%)] font-mono text-stale line-through">Overlay</Pill>
        <Pill className="bg-raised font-mono text-text">+ FrameTxt</Pill>
      </>
    ),
  },
  {
    when: "2 · Kometa's next run",
    title: "Kometa draws on top",
    text: "No Overlay label, so Kometa keeps the card as its new starting picture and adds its badges.",
    badges: true,
    pills: (
      <>
        <Pill className="bg-[rgb(224_168_106/14%)] font-mono text-stale">+ Overlay</Pill>
        <Pill className="bg-raised font-mono text-text">FrameTxt</Pill>
      </>
    ),
  },
  {
    when: "3 · FrameTxt's next sync",
    title: "FrameTxt sees it was Kometa",
    text: "The picture changed and Overlay is back, so the card stays sent instead of going back to Review.",
    badges: true,
    pills: (
      <>
        <Pill className="bg-[rgb(76_195_138/16%)] font-semibold text-approved">Sent</Pill>
        <Pill className="bg-raised font-semibold text-text">Kometa overlays</Pill>
      </>
    ),
  },
];

/** The "How it works" window: a centred window on wide screens, a sheet from the bottom on phones. */
export function HowItWorks({ onClose }: { onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/75 md:items-center md:p-6" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="kometa-how-title"
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-view-92 w-full flex-col gap-6 overflow-y-auto rounded-t-[20px] bg-surface px-5 pt-6 pb-[calc(1.5rem+env(safe-area-inset-bottom))] shadow-[0_24px_64px_#00000080] md:max-w-[880px] md:gap-7 md:rounded-[20px] md:px-8 md:pt-8 md:pb-7"
      >
        <div className="flex items-start gap-4">
          <div className="flex flex-1 flex-col gap-2">
            <h2 id="kometa-how-title" className="font-display text-[24px] leading-7 font-extrabold tracking-tight md:text-[28px] md:leading-8">
              How FrameTxt and Kometa share the picture
            </h2>
            <p className="text-sm text-muted">
              Kometa only draws on an episode without the <Mono>Overlay</Mono> label. FrameTxt removes it when a card is sent, so the
              card becomes Kometa's new starting picture.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-raised hover:bg-hover"
          >
            <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden>
              <path d="M2 2l8 8M10 2l-8 8" fill="none" stroke="var(--color-soft)" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
          </button>
        </div>
        <ol className="flex flex-col gap-6 md:flex-row md:gap-5">
          {STEPS.map((s) => (
            <li key={s.when} className="flex flex-1 flex-col gap-3.5">
              <Still badges={s.badges} />
              <div className="flex flex-col gap-1">
                <span className="font-mono text-xs text-muted">{s.when}</span>
                <span className="text-base font-bold">{s.title}</span>
                <span className="text-sm leading-[18px] text-muted">{s.text}</span>
              </div>
              <div className="flex gap-2">{s.pills}</div>
            </li>
          ))}
        </ol>
        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-line pt-5">
          <span className="text-sm text-muted">
            More in{" "}
            <a href={GUIDE} target="_blank" rel="noreferrer" className="font-bold text-text hover:underline">
              Kometa's overlay guide ↗
            </a>
          </span>
          <button
            type="button"
            onClick={onClose}
            className="rounded-full bg-accent px-[22px] py-[11px] text-sm font-bold text-on-accent hover:brightness-90"
          >
            Got it
          </button>
        </div>
      </div>
    </div>
  );
}
