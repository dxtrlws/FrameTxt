import { useEffect } from "react";
import type { Replacing } from "./api";
import { Button } from "./ui";

/** FrameTxt works with one media server at a time: say what connecting another one deletes, and ask. */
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
  const cards = replacing.cards;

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
        <ul className="flex flex-col gap-2.5 rounded-xl border border-failed/30 bg-failed/[0.08] p-4 text-sm leading-[21px]">
          <li className="flex gap-2.5">
            <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-failed" />
            {cards > 0 ? (
              <span>
                <b>
                  {cards} {cards === 1 ? "card is" : "cards are"} deleted from FrameTxt,
                </b>{" "}
                with each show's title style and the {old} originals FrameTxt backed up.
              </span>
            ) : (
              <span>
                <b>{old}'s shows are deleted from FrameTxt,</b> with each show's title style.
              </span>
            )}
          </li>
          <li className="flex gap-2.5 text-muted">
            <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-muted" />
            <span>
              {replacing.sent > 0 ? `The cards already in ${old} stay there. ` : ""}Your settings and Default title style are kept, and
              shows are read fresh from {newLabel}.
            </span>
          </li>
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
          <Button className="bg-failed! font-bold text-ground! hover:brightness-110" onClick={onReplace}>
            {cards > 0 ? `Replace and delete ${cards} ${cards === 1 ? "card" : "cards"}` : `Replace ${old}`}
          </Button>
        </div>
      </div>
    </div>
  );
}
