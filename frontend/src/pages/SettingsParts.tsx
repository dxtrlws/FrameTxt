// What every Settings page is made of: sections with rows in them, form rows, and the look of a field.
// Designs: Paper, page "28 shadcn rebuild", frames "05" to "05g".
import { useId, type KeyboardEvent, type ReactNode } from "react";
import { ApiError } from "../api";
import { NumberTicker } from "../components/magicui/number-ticker";
import { cn } from "../lib/utils";
import { cx } from "../ui";

/** A field to type in. */
export const input =
  "h-9 w-full min-w-0 rounded-lg border border-edge bg-transparent px-3 text-sm text-text outline-none placeholder:text-muted focus:border-text disabled:opacity-50";
/** The same, for addresses, keys and other things a computer reads. */
export const monoInput = cx(input, "font-mono text-[13px]");
/** A quiet button that's only words ("Replace", "Copy"). */
export const textButton = "inline-flex shrink-0 items-center gap-2 text-[13px] font-semibold text-text hover:underline disabled:opacity-50 disabled:hover:no-underline";

/** `id`: where a link to this part of the page goes (`/settings/tmdb#media-folder`). */
export function Section({ id, title, note, action, children }: { id?: string; title: ReactNode; note?: ReactNode; action?: ReactNode; children?: ReactNode }) {
  const heading = useId();
  return (
    <section id={id} aria-labelledby={heading} className="scroll-mt-6 rounded-xl bg-surface">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3 px-4 py-4 @lg:px-5">
        <div className="flex min-w-0 flex-1 basis-60 flex-col gap-0.5">
          <h2 id={heading} className="text-base leading-[22px] font-semibold">
            {title}
          </h2>
          {note && <p className="text-[13px] leading-[19px] text-muted [overflow-wrap:anywhere]">{note}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

const rowClass = "border-t border-line px-4 py-3.5 @lg:px-5";

/** Anything in a section that isn't a setting with its control beside it. */
export function Block({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn(rowClass, className)}>{children}</div>;
}

/** What a setting does, and its control. The control goes under the words when there's no room beside them. */
export function Row({ title, note, icon, children }: { title: ReactNode; note?: ReactNode; icon?: ReactNode; children?: ReactNode }) {
  return (
    <div className={cx(rowClass, "flex flex-wrap items-center gap-x-4 gap-y-3")}>
      {icon}
      <div className="flex min-w-0 flex-1 basis-48 flex-col gap-0.5">
        <span className="text-sm leading-5 font-semibold [overflow-wrap:anywhere]">{title}</span>
        {note && <span className="text-[13px] leading-[19px] text-muted [overflow-wrap:anywhere]">{note}</span>}
      </div>
      {children && <div className="flex max-w-full flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}

/** A name on the left and a field on the right (above each other when it's narrow). `bare`: inside something with its own edges. */
export function FieldRow({ label, htmlFor, hint, bare, children }: { label: string; htmlFor?: string; hint?: ReactNode; bare?: boolean; children: ReactNode }) {
  const name = "text-sm text-soft @lg:pt-2";
  return (
    <div className={cx(!bare && rowClass, "flex flex-col gap-2 @lg:grid @lg:grid-cols-[132px_minmax(0,1fr)] @lg:gap-x-4")}>
      {htmlFor ? (
        <label htmlFor={htmlFor} className={name}>
          {label}
        </label>
      ) : (
        <span className={name}>{label}</span>
      )}
      <div className="flex min-w-0 flex-col gap-2">
        {children}
        {hint && <span className="text-xs leading-[18px] text-muted [overflow-wrap:anywhere]">{hint}</span>}
      </div>
    </div>
  );
}

/** Something that's shown, not typed, in the shape of a field, with what can be done to it at the end. */
export function Shown({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex min-h-9 min-w-0 flex-1 items-center gap-3 rounded-lg border border-edge px-3 py-1.5 font-mono text-[13px]">
      <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{children}</span>
      {action}
    </div>
  );
}

export function Dot({ tone, className }: { tone: string; className?: string }) {
  return <span aria-hidden className={cx("size-2 shrink-0 rounded-full", tone, className)} />;
}

/** One line that says how something is ("FrameTxt can read your TV folders at /media"). */
export function State({ tone, children }: { tone: string; children: ReactNode }) {
  return (
    <Block className="flex items-start gap-4 text-sm leading-5">
      <Dot tone={tone} className="mt-1.5" />
      <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{children}</span>
    </Block>
  );
}

/** `text`: something that isn't a count ("2.4 s"). */
export type Stat = { n?: number | null; text?: string; label: string; tone?: string };

/** Counts side by side; one that changes runs to its new number. */
export function Stats({ stats }: { stats: Stat[] }) {
  return (
    <Block className="grid grid-cols-[repeat(auto-fit,minmax(130px,1fr))] gap-x-4 gap-y-4 pt-4 pb-4.5">
      {stats.map((s) => (
        <div key={s.label} className="flex flex-col gap-0.5">
          <span className={cx("font-display text-2xl leading-7 font-extrabold tracking-[-0.02em]", s.tone)}>
            {s.text ?? (s.n == null ? "–" : <NumberTicker value={s.n} />)}
          </span>
          <span className="text-[13px] leading-[18px] text-muted">{s.label}</span>
        </div>
      ))}
    </Block>
  );
}

/** A few choices of which one is picked (`ChoiceRow`, `ChoiceBox`, or buttons with `role="radio"`). The arrow keys pick the next one. */
export function Choices({ label, className, children }: { label: string; className?: string; children: ReactNode }) {
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
    if (!step || e.ctrlKey || e.metaKey || e.altKey) return;
    const all = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="radio"]:not(:disabled)')];
    const at = all.indexOf(document.activeElement as HTMLButtonElement);
    if (at < 0) return;
    e.preventDefault();
    const next = all[(at + step + all.length) % all.length];
    next.focus();
    next.click();
  };
  return (
    <div role="radiogroup" aria-label={label} className={className} onKeyDown={onKeyDown}>
      {children}
    </div>
  );
}

/** One of a few choices, each a row with what it means. Goes in `Choices`. */
export function ChoiceRow({ picked, onPick, title, tag, disabled, children }: { picked: boolean; onPick: () => void; title: string; tag?: string; disabled?: boolean; children: ReactNode }) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={picked}
      disabled={disabled}
      onClick={() => !picked && onPick()}
      className={cx(rowClass, "flex w-full items-start gap-4 text-left outline-offset-[-2px] disabled:opacity-50 hover:not-disabled:bg-raised/40")}
    >
      <span className={cx("mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border-[1.5px]", picked ? "border-text bg-text" : "border-edge-strong")}>
        {picked && <span className="size-1.5 rounded-full bg-ground" />}
      </span>
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="text-sm leading-5 font-semibold">{title}</span>
        <span className="text-[13px] leading-[19px] text-muted">{children}</span>
      </span>
      {tag && <span className="hidden shrink-0 rounded-full border border-edge px-2 py-0.5 text-xs font-medium text-muted @lg:block">{tag}</span>}
    </button>
  );
}

/** One of a few choices side by side, each a box with what it means. Goes in `Choices`. */
export function ChoiceBox({ picked, onPick, title, disabled, children }: { picked: boolean; onPick: () => void; title: string; disabled?: boolean; children?: ReactNode }) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={picked}
      disabled={disabled}
      onClick={() => !picked && onPick()}
      className={cx("flex flex-col items-start gap-1 rounded-lg border px-3.5 py-3 text-left disabled:cursor-not-allowed disabled:opacity-50", picked ? "border-text bg-raised" : "border-edge hover:not-disabled:bg-raised/50")}
    >
      <span className="text-sm leading-5 font-semibold">{title}</span>
      {children && <span className="text-[13px] leading-[18px] text-muted [overflow-wrap:anywhere]">{children}</span>}
    </button>
  );
}

/** What the server said went wrong, or `fallback` when it said nothing. */
export const message = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

/** What went wrong with something in this section. */
export function Problem({ text }: { text: string | null | undefined }) {
  if (!text) return null;
  return (
    <p role="alert" className={cx(rowClass, "text-sm text-failed [overflow-wrap:anywhere]")}>
      {text}
    </p>
  );
}
