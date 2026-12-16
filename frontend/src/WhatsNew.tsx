import { Fragment, useEffect, useState, type ReactNode } from "react";
import { api, type ChangelogEntry, type UpdateState, type WhatsNew } from "./api";
import { Button, cx, Spinner } from "./ui";

/** `**bold**` and `code` inside a changelog line (the only markup changelog.md uses). */
export function Inline({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return (
    <>
      {parts.map((p, i) =>
        p.startsWith("**") && p.endsWith("**") && p.length > 4 ? (
          <strong key={i} className="font-semibold text-text">
            {/* `code` can sit inside a bold start ("**A safer `docker-compose.yml`.**"). */}
            <Inline text={p.slice(2, -2)} />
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

/** The bold start of a changelog line ("**Lead.** More…" → "Lead."), or the whole line when it has none. */
export function headline(item: string): string {
  const m = /^\*\*([^*]+)\*\*/.exec(item.trim());
  return m ? m[1] : item;
}

/** "New" in green; "Fixed", "Changed" and the rest in grey. */
export function sectionColor(title: string): string {
  return title.trim().toLowerCase() === "new" ? "text-approved" : "text-subtle";
}

export function YouHaveThis() {
  return <span className="rounded-full bg-raised px-2 py-0.5 text-[11px] leading-[15px] font-bold text-text">You have this</span>;
}

export function ChangelogEntries({ entries, current }: { entries: ChangelogEntry[]; current?: string }) {
  return (
    <div className="flex flex-col gap-7">
      {entries.map((e) => (
        <section key={e.version} className="flex flex-col gap-3">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h3 className="font-display text-xl font-extrabold tracking-[-0.02em]">{e.version}</h3>
            {e.date && <span className="text-xs text-subtle">{e.date}</span>}
            {e.version === current && <YouHaveThis />}
          </div>
          {e.sections.map((s, i) => (
            <div key={i} className="flex flex-col gap-2">
              {s.title && <span className={cx("text-[11px] font-bold tracking-[0.12em] uppercase", sectionColor(s.title))}>{s.title}</span>}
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

/** Every release's changes (Settings → About → Releases → See all). With the update check's answer, it marks
 * the version you have and says when a newer one is out (its notes are on GitHub until you update). */
export function ChangelogDialog({ onClose, update }: { onClose: () => void; update?: UpdateState }) {
  const [entries, setEntries] = useState<ChangelogEntry[] | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    api
      .get<{ entries: ChangelogEntry[] }>("/api/changelog")
      .then((r) => setEntries(r.entries))
      .catch(() => setError(true));
  }, []);
  return (
    <ChangesDialog
      title="What's new"
      subtitle={`What changed in each version of FrameTxt.${update ? ` You have ${update.current}.` : ""}`}
      onClose={onClose}
    >
      {update?.newer && update.latest && (
        <div className="mb-6 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 rounded-[10px] bg-stale/10 px-3.5 py-2.5 text-[13px] leading-[18px] text-stale">
          <span className="font-semibold">{update.latest} is out. Its notes are on GitHub until you update.</span>
          {update.url && (
            <a href={update.url} target="_blank" rel="noreferrer" className="shrink-0 font-bold hover:underline">
              Read on GitHub ↗
            </a>
          )}
        </div>
      )}
      {entries ? (
        <ChangelogEntries entries={entries} current={update?.current} />
      ) : error ? (
        <p className="text-sm text-muted">Couldn't load the list of changes.</p>
      ) : (
        <Spinner className="text-muted" />
      )}
    </ChangesDialog>
  );
}
