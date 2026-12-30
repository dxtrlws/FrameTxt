// What each step of first-time setup is made of. Designs: Paper, page "28 shadcn rebuild", frames 16 to 25.
import { ChevronLeft } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "../ui";

export function StepHead({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-2">
      <h1 className="font-display text-[28px] leading-8 font-extrabold tracking-[-0.035em] lg:text-[34px] lg:leading-10">{title}</h1>
      <p className="text-[15px] leading-[22px] text-muted">{children}</p>
    </div>
  );
}

/** The rows of a step (SettingsParts.tsx), in one box. */
export function SetupSection({ children }: { children: ReactNode }) {
  return (
    <div className="@container">
      <section className="rounded-xl bg-surface [&>:first-child]:border-t-0 [&>:first-child>:first-child]:border-t-0">{children}</section>
    </div>
  );
}

/** Under the box: back on the left, going on at the right. `busy`: something is being saved, and goes on by itself. */
export function SetupFooter({ back = "Back", onBack, busy, children }: { back?: string; onBack?: () => void; busy?: boolean; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-end gap-x-1 gap-y-3 md:gap-x-2">
      {onBack && (
        <Button type="button" variant="ghost" className="mr-auto pl-1" disabled={busy} onClick={onBack}>
          <ChevronLeft className="size-4" aria-hidden />
          {back}
        </Button>
      )}
      {children}
    </div>
  );
}

/** Where a step that can wait goes from here. */
export type SetupNav = { onBack: () => void; onNext: () => void; last?: boolean; note?: ReactNode };

/** A step that can wait: a form, so Enter does what the white button does. That saves what was typed and goes on; the way
 * on without saving is Skip for now. With nothing to save (`unsaved` is false), it just goes on. */
export function OptionalStep({ nav, unsaved, ready, busy, onSave, children }: { nav: SetupNav; unsaved: boolean; ready: boolean; busy: boolean; onSave: () => void; children: ReactNode }) {
  const on = nav.last ? "finish" : "continue";
  return (
    <form
      className="flex flex-col gap-6"
      onSubmit={(e) => {
        e.preventDefault();
        if (busy) return;
        if (unsaved) onSave();
        else nav.onNext();
      }}
    >
      <SetupSection>{children}</SetupSection>
      {nav.note}
      <SetupFooter onBack={nav.onBack} busy={busy}>
        {unsaved ? (
          <>
            <Button type="button" variant="ghost" className="max-md:px-2.5" disabled={busy} onClick={nav.onNext}>
              Skip for now
            </Button>
            <Button variant="primary" busy={busy} disabled={!ready}>
              Save and {on}
            </Button>
          </>
        ) : (
          <Button variant="primary" disabled={busy}>
            {nav.last ? "Finish" : "Continue"}
          </Button>
        )}
      </SetupFooter>
    </form>
  );
}
