// "Are you sure?" in FrameTxt's own window, in place of the browser's: `if (!(await confirm({...}))) return;`.
// Cancel, Escape, a click outside, going to another page and being signed out all mean no. main.tsx shows <Confirmations />.
import { Sparkles, TriangleAlert } from "lucide-react";
import { useEffect, useRef, useSyncExternalStore, type KeyboardEvent, type ReactNode } from "react";
import { SIGNED_OUT_EVENT } from "./api";
import { DialogContent, DialogDescription, DialogFooter, DialogRoot, DialogTitle } from "./components/ui/dialog";
import { NAVIGATE_EVENT } from "./router";
import { Button } from "./ui";

export type Question = {
  title: string;
  text?: ReactNode;
  /** What to know before saying yes, e.g. that Kometa may replace the cards. */
  warning?: string | null;
  /** How many AI requests a yes sends (aiCostText). */
  cost?: string | null;
  /** The button that says yes, named for what it does: "Send 12 cards". */
  action: string;
  /** Something is lost with a yes, so Enter means Cancel. */
  loses?: boolean;
  /** `loses`, with a red button: it deletes or removes something. */
  danger?: boolean;
};

type Asked = { id: number; question: Question; answer: (yes: boolean) => void };

let asked: Asked[] = []; // the first one is shown
let count = 0;
const listeners = new Set<() => void>();

function keep(next: Asked[]) {
  asked = next;
  listeners.forEach((l) => l());
}

/** Resolves to true for yes. A second question waits for the first one's answer. */
export function confirm(question: Question): Promise<boolean> {
  return new Promise((resolve) => keep([...asked, { id: ++count, question, answer: resolve }]));
}

function reply(yes: boolean) {
  const [first, ...rest] = asked;
  keep(rest);
  first?.answer(yes);
}

function noToAll() {
  const all = asked;
  keep([]);
  all.forEach((a) => a.answer(false));
}

/** The second click of a double-click on the button that asked: neither a yes nor a no. */
const secondClick = (e: Event) => e instanceof MouseEvent && e.detail > 1;
const notHeld = (e: KeyboardEvent) => e.repeat && e.preventDefault();

const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};

export function Confirmations() {
  const open = useSyncExternalStore(subscribe, () => asked[0]);
  const cancel = useRef<HTMLButtonElement>(null);
  const go = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const events = ["popstate", NAVIGATE_EVENT, SIGNED_OUT_EVENT];
    events.forEach((e) => window.addEventListener(e, noToAll));
    return () => events.forEach((e) => window.removeEventListener(e, noToAll));
  }, []);
  if (!open) return null;
  const { title, text, warning, cost, action, loses, danger } = open.question;
  return (
    <DialogRoot key={open.id} open onOpenChange={(o, { event }) => !o && !secondClick(event) && reply(false)}>
      <DialogContent role="alertdialog" initialFocus={loses || danger ? cancel : go}>
        <DialogTitle>{title}</DialogTitle>
        {(text || warning || cost) && (
          // The warnings are part of what a screen reader says when the window opens.
          <DialogDescription render={<div />} className="flex flex-col gap-4">
            {text && <p>{text}</p>}
            {warning && <Note icon={<TriangleAlert size={16} className="text-stale" />}>{warning}</Note>}
            {cost && <Note icon={<Sparkles size={16} />}>{cost}</Note>}
          </DialogDescription>
        )}
        <DialogFooter>
          {/* Enter still held down from the button that asked is no answer */}
          <Button ref={cancel} variant="ghost" onKeyDown={notHeld} onClick={(e) => !secondClick(e.nativeEvent) && reply(false)}>
            Cancel
          </Button>
          <Button ref={go} variant={danger ? "danger" : "primary"} onKeyDown={notHeld} onClick={(e) => !secondClick(e.nativeEvent) && reply(true)}>
            {action}
          </Button>
        </DialogFooter>
      </DialogContent>
    </DialogRoot>
  );
}

function Note({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <div className="flex gap-2.5 rounded-lg bg-raised px-3 py-2.5 text-[13px] leading-[18px] text-text">
      <span className="mt-px shrink-0" aria-hidden>
        {icon}
      </span>
      <span className="min-w-0">{children}</span>
    </div>
  );
}
