import { Fragment, useEffect, useState, type ReactNode } from "react";
import { api, type ChangelogEntry, type WhatsNew } from "./api";
import { Button, Spinner } from "./ui";

/** `**bold**` and `code` inside a changelog line (the only markup changelog.md uses). */
function Inline({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return (
    <>
      {parts.map((p, i) =>
        p.startsWith("**") && p.endsWith("**") && p.length > 4 ? (
          <strong key={i} className="font-semibold text-text">
            {p.slice(2, -2)}
          </strong>
        ) : p.startsWith("`") && p.endsWith("`") && p.length > 2 ? (
          <code key={i} className="rounded bg-raised px-1 py-0.5 font-mono text-[12px] text-text">
            {p.slice(1, -1)}
          </code>
        ) : (
          <Fragment key={i}>{p}</Fragment>
        ),
      )}
    </>
  );
}

export function ChangelogEntries({ entries }: { entries: ChangelogEntry[] }) {
  return (
    <div className="flex flex-col gap-7">
      {entries.map((e) => (
        <section key={e.version} className="flex flex-col gap-3">
          <div className="flex items-baseline gap-3">
            <h3 className="font-display text-xl font-extrabold tracking-[-0.02em]">{e.version}</h3>
            {e.date && <span className="text-xs text-subtle">{e.date}</span>}
          </div>
          {e.sections.map((s, i) => (
            <div key={i} className="flex flex-col gap-2">
              {s.title && <span className="label-caps">{s.title}</span>}
              <ul className="flex flex-col gap-2">
                {s.items.map((item, j) => (
                  <li key={j} className="flex gap-3 text-sm leading-6 text-muted">
                    <span className="mt-[9px] h-1.5 w-1.5 shrink-0 rounded-full bg-subtle" />
                    <span>
                      <Inline text={item} />
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}

export function ChangesDialog({ title, subtitle, onClose, children }: { title: string; subtitle?: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-8" onClick={onClose}>
      <div
        role="dialog"
        aria-modal
        aria-label={title}
        className="flex max-h-full w-[620px] max-w-full flex-col overflow-hidden rounded-2xl bg-surface"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-6 px-7 pt-7 pb-5">
          <div className="flex flex-col gap-1">
            <h2 className="font-display text-[28px] leading-8 font-extrabold tracking-[-0.03em]">{title}</h2>
            {subtitle && <p className="text-sm text-muted">{subtitle}</p>}
          </div>
          <button onClick={onClose} className="text-muted hover:text-text" aria-label="Close">
            ✕
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-auto px-7 pb-2">{children}</div>
        <div className="flex justify-end gap-2 border-t border-line px-7 py-4">
          <Button variant="primary" onClick={onClose}>
            Got it
          </Button>
        </div>
      </div>
    </div>
  );
}

/** After an update, the first visit shows what changed since the version this install last showed. */
export function WhatsNewPopup() {
  const [news, setNews] = useState<WhatsNew | null>(null);
  useEffect(() => {
    api
      .get<WhatsNew>("/api/whats-new")
      .then((n) => n.show && setNews(n))
      .catch(() => undefined);
  }, []);
  if (!news) return null;
  const close = () => {
    setNews(null);
    void api.post("/api/whats-new/seen").catch(() => undefined);
  };
  return (
    <ChangesDialog
      title={`What's new in ${news.version}`}
      subtitle={news.since ? `Changes since ${news.since}. You can find them again in Settings → About.` : "You can find this again in Settings → About."}
      onClose={close}
    >
      <ChangelogEntries entries={news.entries} />
    </ChangesDialog>
  );
}

/** Every release's changes (Settings → About → What's new). */
export function ChangelogDialog({ onClose }: { onClose: () => void }) {
  const [entries, setEntries] = useState<ChangelogEntry[] | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    api
      .get<{ entries: ChangelogEntry[] }>("/api/changelog")
      .then((r) => setEntries(r.entries))
      .catch(() => setError(true));
  }, []);
  return (
    <ChangesDialog title="What's new" subtitle="What changed in each version of FrameTxt." onClose={onClose}>
      {entries ? (
        <ChangelogEntries entries={entries} />
      ) : error ? (
        <p className="text-sm text-muted">Couldn't load the list of changes.</p>
      ) : (
        <Spinner className="text-muted" />
      )}
    </ChangesDialog>
  );
}
