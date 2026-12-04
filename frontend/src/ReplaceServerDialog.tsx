import { useEffect } from "react";
import type { Replacing } from "./api";
import { Button, cx } from "./ui";

/** "Show A, Show B and 3 more". */
export function lostList(keep: { lost_shows: string[]; lost_show_count: number }): string {
  const more = keep.lost_show_count - keep.lost_shows.length;
  return more > 0 ? `${keep.lost_shows.join(", ")} and ${more} more` : keep.lost_shows.join(", ");
}

const cards = (n: number) => `${n} ${n === 1 ? "card" : "cards"}`;

function Point({ tone, children }: { tone: "keep" | "lose" | "muted"; children: React.ReactNode }) {
  return (
    <li className={cx("flex gap-2.5", tone === "muted" && "text-muted")}>
      <span
        className={cx("mt-2 h-1.5 w-1.5 shrink-0 rounded-full", tone === "keep" ? "bg-approved" : tone === "lose" ? "bg-failed" : "bg-muted")}
      />
      <span>{children}</span>
    </li>
  );
}

/** FrameTxt works with one media server at a time: say what connecting another one keeps and deletes, and ask.
 * `replacing.keep` is there once FrameTxt has read the new server; before that (Quick Connect, a password not
 * sent yet) the dialog says the rule instead of the numbers. */
export function ReplaceServerDialog({
  replacing,
  newLabel,
  onKeep,
  onReplace,
}: {
  replacing: Replacing;
  newLabel: string;
  onKeep: () => void;
  onReplace: () => void;
}) {
  const old = replacing.label;
  const sameKind = old === newLabel;
  const title = sameKind ? `Replace ${replacing.name}?` : `Replace ${old} with ${newLabel}?`;
  const keep = replacing.keep;
  const lost = keep ? keep.lost_cards : 0;
  const risky = keep ? lost > 0 : replacing.cards > 0;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onKeep();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onKeep]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-8" onClick={onKeep}>
      <div
        role="alertdialog"
        aria-modal
        aria-label={title}
        className="flex w-[520px] max-w-full flex-col gap-[18px] rounded-2xl border border-line bg-surface p-7 shadow-[0_24px_64px_rgba(0,0,0,0.5)]"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 className="text-[22px] leading-7 font-bold tracking-[-0.01em]">{title}</h2>
        <p className="text-[15px] leading-[22px] text-muted">
          FrameTxt works with one media server at a time. Connecting this {newLabel} server takes the place of{" "}
          <span className="text-text">{replacing.name}</span>.
        </p>
        <ul className="flex flex-col gap-2.5 rounded-xl border border-line bg-raised/40 p-4 text-sm leading-[21px]">
          {keep ? (
            <>
              {keep.cards > 0 && (
                <Point tone="keep">
                  <b>
                    {cards(keep.cards)} in {keep.shows} {keep.shows === 1 ? "show" : "shows"} are kept,
                  </b>{" "}
                  with their title styles: {newLabel} has those shows. They need sending to {newLabel} again.
                </Point>
              )}
              {keep.cards === 0 && keep.shows > 0 && (
                <Point tone="keep">Title styles of the shows {newLabel} has are kept.</Point>
              )}
              {lost > 0 && (
                <Point tone="lose">
                  <b>{cards(lost)} are deleted</b> from FrameTxt: {newLabel} doesn't have {lostList(keep)}
                  {keep.lost_show_count === 0 && "those episodes"}.
                </Point>
              )}
            </>
          ) : replacing.cards > 0 ? (
            <Point tone="keep">
              Cards for shows FrameTxt finds on {newLabel} are kept, with their title styles, and need sending again. Cards
              for shows it can't find there are deleted. FrameTxt says how many once it's connected.
            </Point>
          ) : (
            <Point tone="keep">Title styles of the shows {newLabel} has are kept.</Point>
          )}
          <Point tone="muted">
            {replacing.sent > 0 ? `The cards already in ${old} stay there, and the ${old} originals FrameTxt backed up are dropped. ` : ""}
            Your settings and Default title style are kept.
          </Point>
        </ul>
        {replacing.sent > 0 && (
          <p className="text-sm leading-[21px] text-muted">
            Want {old}'s own pictures back? Keep {old} and use <span className="text-text">Restore originals</span> on each show first,
            then connect {newLabel}.
          </p>
        )}
        <div className="flex justify-end gap-2.5 pt-1.5">
          <Button onClick={onKeep} autoFocus>
            Keep {sameKind ? replacing.name : old}
          </Button>
          <Button
            variant={risky ? undefined : "primary"}
            className={cx(risky && "bg-failed! font-bold text-ground! hover:brightness-110")}
            onClick={onReplace}
          >
            {lost > 0 ? `Replace and delete ${cards(lost)}` : `Replace ${old}`}
          </Button>
        </div>
      </div>
    </div>
  );
}
