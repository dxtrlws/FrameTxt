import { Plus, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, fmt, type KometaSettings, type Status } from "../api";
import { cn } from "../lib/utils";
import { Button, copyText, cx, InfoDialog, Spinner, Toggle } from "../ui";
import { Block, ChoiceRow, FieldRow, input, Problem, Row, Section, Stats, textButton, Choices } from "./SettingsParts";

/** Settings → Media servers, "Kometa and labels" section (Plex only; docs/Kometa-Plan.md). */

const GUIDE = "https://kometa.wiki/en/latest/files/overlays/";

const Mono = ({ children }: { children: ReactNode }) => <span className="font-mono text-text">{children}</span>;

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

  const how = (
    <Button type="button" variant="ghost" onClick={() => setHowOpen(true)}>
      How it works
    </Button>
  );
  const note = "Change Plex labels when a card is sent, so Kometa puts its overlays on top of the card instead of over it.";
  const howWindow = howOpen && <HowItWorks onClose={() => setHowOpen(false)} />;

  if (!st)
    return (
      <Section id="kometa" title="Kometa and labels" note={note} action={how}>
        {error ? (
          <Problem text={error} />
        ) : (
          <Block>
            <Spinner className="text-muted" />
          </Block>
        )}
        {howWindow}
      </Section>
    );

  const tag = st.add[0] ?? "FrameTxt";
  const stats =
    st.mode === "on_top"
      ? [
          { n: st.stats.sent, label: "cards sent" },
          { n: st.stats.overlays_on_top, label: "with Kometa's overlays on top", tone: "text-approved" },
          { n: st.stats.waiting, label: "waiting for Kometa's next run", tone: "text-review" },
        ]
      : [
          { n: st.stats.sent, label: "cards sent" },
          { n: st.stats.labelled, label: `labelled ${tag}, Kometa skips them`, tone: "text-approved" },
          { n: st.stats.with_overlay, label: "still have Kometa's overlays", tone: "text-stale" },
        ];
  const plexExtras = (status?.extras ?? []).filter((e) => e.kind === "plex");

  return (
    <Section id="kometa" title="Kometa and labels" note={note} action={how}>
      <Row
        title="I use Kometa overlays"
        note={
          !st.main_is_plex ? (
            <>Labels change on {andList(plexExtras.map((e) => e.name))}, the Plex server that gets cards too.</>
          ) : st.stats.found_overlay ? (
            <>
              Found the <Mono>Overlay</Mono> label on {fmt(st.stats.found_overlay)} {st.stats.found_overlay === 1 ? "episode" : "episodes"}.
            </>
          ) : (
            <>
              No episode has Kometa's <Mono>Overlay</Mono> label yet.
            </>
          )
        }
      >
        <Toggle checked={st.on} onChange={(on) => void save({ on })} label="I use Kometa overlays" />
      </Row>
      <Problem text={error} />
      {st.on && (
        <>
          {st.main_is_plex && (
            <>
              <Stats stats={stats} />
              <div className="-mt-1 px-4 pb-4 @lg:px-5">
                <button type="button" onClick={checkNow} disabled={checking} className={textButton}>
                  {checking && <Spinner />}
                  {checking ? "Checking…" : "Check labels now"}
                </button>
              </div>
            </>
          )}
          <Block className="pb-2.5 text-sm text-soft">When a card is sent</Block>
          <Choices label="When a card is sent">
            <ChoiceRow picked={st.mode === "on_top"} onPick={() => pickMode("on_top")} title="Kometa's overlays go on top of the card" tag="Recommended">
              Removes the <Mono>Overlay</Mono> label, so Kometa's next run treats the card as the new picture and adds its badges over it.
            </ChoiceRow>
            <ChoiceRow picked={st.mode === "skip"} onPick={() => pickMode("skip")} title="Keep the card clean, no overlays">
              Adds a <Mono>{tag}</Mono> label. Tell Kometa to skip it with one line in your overlay file.
            </ChoiceRow>
          </Choices>
          {st.mode === "skip" && <Snippet label={tag} />}
          <FieldRow label="Add labels">
            <LabelList
              what="Add"
              names={st.add}
              max={st.max_labels}
              onChange={(add) => !sameList(add, st.add) && void save({ add, remove: st.remove.filter((r) => !has(add, r)) })}
            />
          </FieldRow>
          <FieldRow label="Remove labels">
            <LabelList
              what="Remove"
              names={st.remove}
              max={st.max_labels}
              onChange={(remove) => !sameList(remove, st.remove) && void save({ remove, add: st.add.filter((a) => !has(remove, a)) })}
            />
          </FieldRow>
          <Row
            title="Put labels back on Restore"
            note={
              st.add.length || st.remove.length ? (
                <>
                  Restore {st.add.length ? `takes ${andList(st.add)} off` : ""}
                  {st.add.length && st.remove.length ? " and " : ""}
                  {st.remove.length ? `adds ${andList(st.remove)} back` : ""}
                  {has(st.remove, "Overlay") ? ", so Kometa goes back to its own picture." : "."}
                </>
              ) : (
                "Restore undoes the labels a send changed."
              )
            }
          >
            <Toggle checked={st.undo_on_restore} onChange={(undo_on_restore) => void save({ undo_on_restore })} label="Put labels back on Restore" />
          </Row>
          <Block className="text-[13px] leading-[19px] text-muted">
            {st.mode === "skip"
              ? "Overlay is removed in both modes: if Kometa still saw it on a skipped episode, it would put its old picture back over the card."
              : "FrameTxt never runs Kometa. When Kometa redraws a card with its overlays, FrameTxt knows, and the card doesn't go back to Review."}
          </Block>
        </>
      )}
      {howWindow}
    </Section>
  );
}

function Snippet({ label }: { label: string }) {
  const [copied, setCopied] = useState(false);
  const text = `filters:\n  label.not: ${label}`;
  const copy = async () => {
    setCopied(await copyText(text));
    window.setTimeout(() => setCopied(false), 1500);
  };
  return (
    <div className="mx-4 mb-4 flex flex-col gap-2 rounded-lg bg-ground/60 p-3 @lg:mx-5 @lg:ml-[52px]">
      <div className="flex items-center justify-between gap-3">
        <span className="text-xs text-muted">Add under each overlay's filters in your Kometa overlay file</span>
        <button type="button" onClick={copy} className={textButton}>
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
function LabelList({ what, names, onChange, max }: { what: string; names: string[]; onChange: (n: string[]) => void; max: number }) {
  const [adding, setAdding] = useState(false);
  const [text, setText] = useState("");
  const add = () => {
    const name = text.trim().replace(/\s+/g, " ");
    if (name && !has(names, name)) onChange([...names, name]);
    setText("");
    setAdding(false);
  };
  return (
    <div className="flex min-h-9 flex-wrap items-center gap-2">
      {names.map((n) => (
        <span key={n} className="flex items-center gap-1.5 rounded-lg bg-raised py-1 pr-1.5 pl-3 font-mono text-[13px] leading-[22px]">
          {n}
          <button type="button" aria-label={`Remove ${n}`} onClick={() => onChange(names.filter((x) => x !== n))} className="rounded p-0.5 text-muted hover:text-text">
            <X className="size-3.5" aria-hidden />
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
          aria-label={`${what} a label`}
          placeholder="Label"
          className={cn(input, "h-[30px] w-36 font-mono text-[13px]")}
        />
      ) : (
        names.length < max && (
          <button
            type="button"
            onClick={() => setAdding(true)}
            aria-label={`${what}: another label`}
            className="flex items-center gap-1.5 rounded-lg border border-dashed border-edge-strong px-2.5 py-1 text-[13px] leading-5 font-medium text-muted hover:text-text"
          >
            <Plus className="size-3.5" aria-hidden /> Add a label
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

function HowItWorks({ onClose }: { onClose: () => void }) {
  return (
    <InfoDialog
      title="How FrameTxt and Kometa share the picture"
      subtitle={
        <>
          Kometa only draws on an episode without the <Mono>Overlay</Mono> label. FrameTxt removes it when a card is sent, so the card becomes Kometa's new starting picture.
        </>
      }
      onClose={onClose}
      className="w-[880px]"
      buttons={
        <>
          <a href={GUIDE} target="_blank" rel="noreferrer" className={cx(textButton, "mr-auto")}>
            Kometa's overlay guide ↗
          </a>
          <Button type="button" variant="primary" onClick={onClose}>
            Got it
          </Button>
        </>
      }
    >
      <ol className="flex flex-col gap-6 md:flex-row md:gap-5">
        {STEPS.map((s) => (
          <li key={s.when} className="flex flex-1 flex-col gap-3.5">
            <Still badges={s.badges} />
            <div className="flex flex-col gap-1">
              <span className="font-mono text-xs text-muted">{s.when}</span>
              <span className="text-base leading-[22px] font-semibold">{s.title}</span>
              <span className="text-[13px] leading-[19px] text-muted">{s.text}</span>
            </div>
            <div className="flex gap-2">{s.pills}</div>
          </li>
        ))}
      </ol>
    </InfoDialog>
  );
}
