// shadcn/ui's dialog on Base UI, in FrameTxt's colors: focus stays inside and goes back where it was, and the page
// behind can't be reached. Pages use Dialog in ui.tsx or confirm() in confirm.tsx.
import { Dialog as DialogPrimitive } from "@base-ui/react/dialog";
import { useLayoutEffect, useState } from "react";
import { cn } from "@/lib/utils";

type Styled<P> = Omit<P, "className"> & { className?: string };

export const DialogRoot = DialogPrimitive.Root;

// What was last clicked or had the keyboard; null after a click on nothing. Base UI looks at what has it when a window
// opens, but by then a button that's busy has lost it, a field in the window may have it already, and Safari never gives
// it to a clicked button.
let last: HTMLElement | null = null;
/** What opened the window that closed last, for one that opens in its place. */
let before: HTMLElement | null = null;
/** The button, link or field an event is about; for something in a menu, what opened the menu (the menu is gone by then). */
function control(e: Event): HTMLElement | null {
  if (!(e.target instanceof Element)) return null;
  const opener = e.target.closest("[role=menu]")?.getAttribute("aria-labelledby");
  return (opener && document.getElementById(opener)) || e.target.closest<HTMLElement>("button, a[href], input, select, textarea, [tabindex]");
}
document.addEventListener("focusin", (e) => (last = control(e) ?? last));
document.addEventListener("click", (e) => (last = control(e)), true);

/** Gives the keyboard back, once the window closes, to what opened it. */
function useGiveBack() {
  const [used] = useState(() => last);
  useLayoutEffect(() => {
    const opener = used && !used.isConnected ? before : used; // it was in the window this one replaces
    return () => {
      before = opener;
      let tries = 30; // frames: a busy button can't have it until it's done
      const give = () => {
        const has = document.activeElement;
        if (!opener?.isConnected || (has && has !== document.body)) return;
        opener.focus({ preventScroll: true });
        if (document.activeElement !== opener && tries-- > 0) requestAnimationFrame(give);
      };
      requestAnimationFrame(give);
    };
  }, [used]);
}

/** The window and the shade behind it. */
export function DialogContent({ className, children, ...props }: Styled<DialogPrimitive.Popup.Props>) {
  useGiveBack();
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Backdrop className="fixed inset-0 z-50 bg-black/75 transition-opacity duration-150 data-starting-style:opacity-0" />
      <DialogPrimitive.Viewport className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-8">
        <DialogPrimitive.Popup
          data-slot="dialog"
          finalFocus={false}
          className={cn(
            "flex max-h-full w-[440px] max-w-full flex-col gap-4 overflow-y-auto rounded-xl border border-edge bg-popover p-6 text-popover-foreground shadow-[0_24px_64px_rgba(0,0,0,0.5)] outline-none",
            className,
          )}
          {...props}
        >
          {children}
        </DialogPrimitive.Popup>
      </DialogPrimitive.Viewport>
    </DialogPrimitive.Portal>
  );
}

export function DialogTitle({ className, ...props }: Styled<DialogPrimitive.Title.Props>) {
  return <DialogPrimitive.Title className={cn("min-w-0 font-display text-[22px] leading-7 font-extrabold tracking-[-0.02em] [overflow-wrap:anywhere]", className)} {...props} />;
}

export function DialogDescription({ className, ...props }: Styled<DialogPrimitive.Description.Props>) {
  return <DialogPrimitive.Description className={cn("text-sm leading-[21px] text-dim", className)} {...props} />;
}

export function DialogFooter({ className, ...props }: React.ComponentProps<"div">) {
  return <div className={cn("flex flex-wrap items-center justify-end gap-2 pt-2", className)} {...props} />;
}
