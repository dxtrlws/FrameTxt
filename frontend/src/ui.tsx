// The set every page uses. The parts underneath are shadcn/ui's, in components/ui.
import { useEffect, useState, type ComponentProps, type ReactNode } from "react";
import { Alert } from "./components/ui/alert";
import { Button as BaseButton } from "./components/ui/button";
import { DialogContent, DialogFooter, DialogRoot, DialogTitle } from "./components/ui/dialog";
import { ProgressBar } from "./components/ui/progress";
import { Spinner } from "./components/ui/spinner";
import { Switch } from "./components/ui/switch";

export { Spinner };

/** True while the media query matches, e.g. useMedia("(min-width: 1024px)"). */
export function useMedia(query: string): boolean {
  const [on, setOn] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const m = window.matchMedia(query);
    const h = () => setOn(m.matches);
    h();
    m.addEventListener("change", h);
    return () => m.removeEventListener("change", h);
  }, [query]);
  return on;
}

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

/** The small capitals above a section in Settings. */
export const caps = "font-sans text-[11px] font-semibold tracking-[0.12em] uppercase text-muted";

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Over plain http (most home setups) the clipboard API isn't there; the old way still works.
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    return ok;
  }
}

export function LogoMark({ size = 30 }: { size?: number }) {
  return (
    <svg width={size} height={size * 0.74} viewBox="0 0 30 22" fill="none" aria-hidden>
      <rect x="1.25" y="1.25" width="27.5" height="19.5" rx="3.5" stroke="var(--color-text)" strokeWidth="2.5" />
      <rect x="5" y="13" width="12" height="4" rx="2" fill="var(--color-text)" />
    </svg>
  );
}

export function Logo({ size = 22 }: { size?: number }) {
  return (
    <div className="flex items-center gap-2.5">
      <LogoMark size={size + 2} />
      <span className="font-display font-extrabold tracking-[-0.035em] text-text" style={{ fontSize: size }}>
        FrameTxt
      </span>
    </div>
  );
}

type ButtonProps = ComponentProps<"button"> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  busy?: boolean;
};

/** Submits the form it's in unless `type` says otherwise, like a plain button (Base UI's doesn't). */
export function Button({ busy, children, disabled, type = "submit", ...rest }: ButtonProps) {
  return (
    <BaseButton {...rest} type={type} disabled={disabled || busy}>
      {busy && <Spinner />}
      {children}
    </BaseButton>
  );
}

/** A centred window. Escape and a click outside close it unless `busy`. For a yes or no, use confirm() in confirm.tsx. */
export function Dialog({ title, icon, onClose, busy, children, buttons }: { title: string; icon?: ReactNode; onClose: () => void; busy?: boolean; children: ReactNode; buttons: ReactNode }) {
  return (
    <DialogRoot open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent role="alertdialog" className="w-[560px]" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-3.5">
          {icon}
          <DialogTitle>{title}</DialogTitle>
        </div>
        {children}
        <DialogFooter>{buttons}</DialogFooter>
      </DialogContent>
    </DialogRoot>
  );
}

/** Whether a window that asks something, quick search, or a menu is open: a page's own keys wait until it's closed. */
export function asking(): boolean {
  // A select's list stays in the page, hidden, once it's been open.
  return !!document.querySelector(":is([role=alertdialog], [data-quick-search], [role=menu], [role=listbox]):not([hidden] *)");
}

/** Whether anything is over the page, the windows with their own keys included (Title style): Escape and G aren't for the page then. */
export function windowOpen(): boolean {
  return asking() || !!document.querySelector("[role=dialog][aria-modal=true]");
}

export function Banner({
  tone,
  title,
  children,
  action,
}: {
  tone: "error" | "info" | "progress";
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <Alert variant={tone} role={tone === "error" ? "alert" : "status"}>
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="text-sm font-semibold text-text">{title}</span>
        {children && <span className="text-xs text-muted">{children}</span>}
      </div>
      {action}
    </Alert>
  );
}

/** `value`: 0 to 1. */
export function Progress({ value }: { value: number }) {
  return <ProgressBar value={Math.min(100, Math.max(0, value * 100))} aria-label="Progress" />;
}

export function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return <Switch checked={checked} disabled={disabled} onCheckedChange={onChange} aria-label={label} />;
}

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4">
      <div className="flex flex-col gap-2">
        <h1 className="font-display text-[30px] leading-9 font-extrabold tracking-[-0.035em] md:text-[36px] md:leading-10">{title}</h1>
        {subtitle && <p className="text-sm text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
    </div>
  );
}

/** A key to press. */
export function Key({ children }: { children: ReactNode }) {
  return <kbd className="rounded border border-line bg-raised px-1.5 py-0.5 font-mono text-[10px] text-text">{children}</kbd>;
}
