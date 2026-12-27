import { useEffect, useState, type ButtonHTMLAttributes, type ReactNode } from "react";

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

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  busy?: boolean;
};

export function Button({ variant = "secondary", busy, className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      {...rest}
      disabled={disabled || busy}
      className={cx(
        "inline-flex items-center justify-center gap-2 rounded-full px-4 py-2.5 text-sm font-semibold whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        variant === "primary" && "bg-accent font-bold text-on-accent hover:brightness-90",
        variant === "secondary" && "bg-raised text-text hover:bg-hover",
        variant === "danger" && "bg-failed/15 text-failed hover:bg-failed/25",
        variant === "ghost" && "text-muted hover:text-text",
        className,
      )}
    >
      {busy && <Spinner />}
      {children}
    </button>
  );
}

/** A centred window. Escape and a click outside close it unless `busy`. */
export function Dialog({ title, icon, onClose, busy, children, buttons }: { title: string; icon?: ReactNode; onClose: () => void; busy?: boolean; children: ReactNode; buttons: ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !busy && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, busy]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 sm:p-8" onClick={() => !busy && onClose()}>
      <div
        role="alertdialog"
        aria-modal
        aria-label={title}
        className="flex max-h-full w-[560px] max-w-full flex-col gap-4 overflow-y-auto rounded-2xl border border-line bg-surface p-7 shadow-[0_24px_64px_rgba(0,0,0,0.5)]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-3.5">
          {icon}
          <h2 className="min-w-0 font-display text-[26px] leading-8 font-extrabold tracking-[-0.02em]">{title}</h2>
        </div>
        {children}
        <div className="flex flex-wrap items-center justify-end gap-3 pt-2">{buttons}</div>
      </div>
    </div>
  );
}

export function Spinner({ className }: { className?: string }) {
  return (
    <span
      aria-hidden
      className={cx("inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-r-transparent", className)}
    />
  );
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
  const color = tone === "error" ? "var(--color-failed)" : tone === "progress" ? "var(--color-accent)" : "var(--color-review)";
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className="flex items-center gap-4 rounded-lg px-4 py-3.5"
      style={{
        background: `color-mix(in srgb, ${color} 9%, transparent)`,
        border: `1px solid color-mix(in srgb, ${color} 38%, transparent)`,
      }}
    >
      <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: color }} />
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="text-sm font-semibold text-text">{title}</span>
        {children && <span className="text-xs text-muted">{children}</span>}
      </div>
      {action}
    </div>
  );
}

export function Progress({ value }: { value: number }) {
  return (
    <div className="h-1 w-full overflow-hidden rounded bg-raised">
      <div className="h-1 rounded bg-accent transition-[width] duration-500" style={{ width: `${Math.max(3, value * 100)}%` }} />
    </div>
  );
}

export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={cx("relative h-6 w-11 shrink-0 rounded-full transition-colors", checked ? "bg-accent" : "bg-raised border border-line")}
    >
      <span
        className={cx(
          "absolute top-1/2 h-4 w-4 -translate-y-1/2 rounded-full transition-all",
          checked ? "left-6 bg-on-accent" : "left-1 bg-muted",
        )}
      />
    </button>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4">
      <div className="flex flex-col gap-2">
        <h1 className="font-display text-[34px] leading-[38px] font-extrabold tracking-[-0.035em] md:text-[44px] md:leading-[44px]">{title}</h1>
        {subtitle && <p className="text-sm text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
    </div>
  );
}

// Small line icons used in the sidebar (16px, currentColor).
export const Icons = {
  library: (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4">
      <rect x="2" y="2" width="5" height="5" rx="1" />
      <rect x="9" y="2" width="5" height="5" rx="1" />
      <rect x="2" y="9" width="5" height="5" rx="1" />
      <rect x="9" y="9" width="5" height="5" rx="1" />
    </svg>
  ),
  review: (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4">
      <rect x="2" y="3" width="12" height="10" rx="1.5" />
      <path d="M5 8.2l2 2 4-4.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  ),
  queue: (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round">
      <path d="M3 4h10M3 8h10M3 12h6" />
    </svg>
  ),
  history: (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round">
      <circle cx="8" cy="8" r="6" />
      <path d="M8 4.8V8l2.2 1.5" />
    </svg>
  ),
  logs: (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 2h5.5L12 4.5V14H4z" />
      <path d="M6 7h4M6 9.5h4M6 12h2.5" />
    </svg>
  ),
  fonts: (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round">
      <path d="M2.5 13L6 3h.5L10 13M3.7 9.6h5.1" />
      <path d="M10.5 6.5h3M12 6.5V13" />
    </svg>
  ),
  settings: (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round">
      <circle cx="8" cy="8" r="2.3" />
      <path d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M3.4 12.6l1.4-1.4M11.2 4.8l1.4-1.4" />
    </svg>
  ),
  search: (
    <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round">
      <circle cx="6" cy="6" r="4.3" />
      <path d="M9.3 9.3l3.2 3.2" />
    </svg>
  ),
  sync: (
    <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 6.5A5 5 0 0 0 3.2 3.7L2 5M2 7.5a5 5 0 0 0 8.8 2.8L12 9" />
      <path d="M2 2v3h3M12 12V9H9" />
    </svg>
  ),
};

/** A key to press. */
export function Key({ children }: { children: ReactNode }) {
  return <kbd className="rounded border border-line bg-raised px-1.5 py-0.5 font-mono text-[10px] text-text">{children}</kbd>;
}
