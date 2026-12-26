// Settings → Notifications: where messages go (Discord, Telegram, ntfy… through Apprise) and which events send one.
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, ApiError } from "../api";
import { formatWhen } from "../time";
import { Banner, Button, cx, Spinner, Toggle } from "../ui";
import { Card } from "./Settings";
import { Row } from "./SettingsAppearance";

type KindField = { key: string; label: string; secret: boolean; placeholder: string; default: string; optional: boolean; address: boolean };
type Kind = { key: string; label: string; help: string; fields: KindField[] };
type Last = { at: string; ok: boolean; error: string | null; title: string } | null;
type Service = {
  id: string;
  kind: string;
  label: string;
  name: string;
  where: string;
  fields: Record<string, string>;
  has: Record<string, boolean>;
  last: Last;
};
type Events = { ready: boolean; broke: boolean; new_browser: boolean; replaced: boolean; update: boolean };
type Page = {
  kinds: Kind[];
  services: Service[];
  events: Events;
  link: string;
  link_suggested: string;
  unreadable: boolean;
};

const URL = "/api/settings/notifications";

const EVENTS: { key: keyof Events; title: string; note: string }[] = [
  { key: "ready", title: "New cards are ready to review", note: "One message after a sync lays out new episodes, not one per card." },
  { key: "broke", title: "Something stopped working", note: "A sync or a backup fails, or Health finds a problem. Once per problem, and again when it's fixed." },
  { key: "new_browser", title: "A new browser signed in from outside your home", note: "The same heads-up as Sign-in and security, on your phone." },
  { key: "replaced", title: "A sent card was replaced on your server", note: "Another app or the agent put a different picture on an episode." },
  { key: "update", title: "A new FrameTxt version is out", note: "Once per version, with its headlines." },
];

function whenLower(at: string): string {
  const s = formatWhen(at);
  return s.charAt(0).toLowerCase() + s.slice(1);
}

export function NotificationsSettings() {
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Service | "new" | null>(null);

  const load = useCallback(async () => {
    try {
      setPage(await api.get<Page>(URL));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't load this page.");
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const change = async (body: Partial<{ events: Partial<Events>; link: string }>) => {
    setError(null);
    try {
      setPage(await api.put<Page>(URL, body));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save that.");
    }
  };

  if (!page) {
    return error ? <Banner tone="error" title={error} /> : <p className="flex items-center gap-2 text-sm text-muted"><Spinner /> Loading…</p>;
  }

  return (
    <>
      {error && <Banner tone="error" title={error} />}
      {page.unreadable && (
        <Banner tone="error" title="The saved services can't be read">
          secret.key changed since they were added. Add them again.
        </Banner>
      )}
      <Card label="Send to">
        <p className="-mt-2 text-xs text-muted">Where FrameTxt sends a message when something on the list below happens.</p>
        {page.services.length === 0 ? (
          <p className="rounded-xl bg-ground/60 px-4 py-3.5 text-sm text-soft">
            No services yet. Add one and FrameTxt can tell you when new cards are ready, or when something stops working.
          </p>
        ) : (
          <div className="flex flex-col">
            {page.services.map((s, i) => (
              <ServiceRow key={s.id} service={s} first={i === 0} onEdit={() => setEditing(s)} onTested={load} />
            ))}
          </div>
        )}
        <div className="flex flex-col gap-3 border-t border-line pt-4 sm:flex-row sm:items-center sm:justify-between">
          <Button variant="primary" className="self-start" onClick={() => setEditing("new")}>
            <PlusIcon /> Add a service
          </Button>
          <LinkField value={page.link} suggested={page.link_suggested} onSave={(link) => change({ link })} />
        </div>
      </Card>

      <Card label="When to send">
        <p className="-mt-2 text-xs text-muted">Every service above gets each one that's on.</p>
        {EVENTS.map((e, i) => (
          <Row key={e.key} first={i === 0} title={e.title} note={e.note}>
            <span className="self-start sm:self-auto">
              <Toggle checked={page.events[e.key]} onChange={(v) => void change({ events: { [e.key]: v } })} label={e.title} />
            </span>
          </Row>
        ))}
      </Card>

      <p className="px-1 text-xs leading-5 text-muted">
        Messages name the show and episode and link back here. Nothing else about your library leaves this server, and nothing is
        sent until you add a service.
      </p>

      {editing && (
        <ServiceDialog
          kinds={page.kinds}
          service={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={(p) => {
            setPage(p);
            setEditing(null);
          }}
        />
      )}
    </>
  );
}

// -- a service on the page -------------------------------------------------------------

function ServiceRow({ service: s, first, onEdit, onTested }: { service: Service; first: boolean; onEdit: () => void; onTested: () => Promise<void> }) {
  const [testing, setTesting] = useState(false);
  const test = async () => {
    setTesting(true);
    try {
      await api.post(`${URL}/test`, { kind: s.kind, id: s.id, fields: {} });
    } catch {
      // the result is shown on the row from the saved status
    } finally {
      setTesting(false);
      await onTested();
    }
  };
  const last = s.last;
  return (
    <div className={cx("flex flex-wrap items-center gap-x-3.5 gap-y-2.5 py-3.5", !first && "border-t border-line")}>
      <span className="hidden h-10 w-10 shrink-0 items-center justify-center rounded-[10px] bg-raised text-soft sm:flex" aria-hidden>
        <KindIcon kind={s.kind} />
      </span>
      <div className="flex min-w-0 flex-1 basis-60 flex-col gap-0.5">
        <span className="flex flex-wrap items-baseline gap-x-2">
          <span className="text-[15px] font-semibold">{s.label}</span>
          <span className="truncate text-[13px] text-muted">{s.name || s.where}</span>
        </span>
        <span className="flex items-start gap-2 text-[13px]">
          <span className={cx("mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full", !last ? "bg-queued" : last.ok ? "bg-approved" : "bg-failed")} />
          {!last ? (
            <span className="text-muted">No messages yet</span>
          ) : last.ok ? (
            <span className="text-soft">Last message {whenLower(last.at)} · {last.title}</span>
          ) : (
            <span className="text-failed-soft">Didn't send {whenLower(last.at)}: {last.error}</span>
          )}
        </span>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        <Button variant="ghost" className="px-3 py-2 text-[13px] text-text" busy={testing} onClick={() => void test()}>
          Send a test
        </Button>
        <Button className="px-3.5 py-2 text-[13px]" onClick={onEdit}>
          Edit
        </Button>
      </div>
    </div>
  );
}

function LinkField({ value, suggested, onSave }: { value: string; suggested: string; onSave: (v: string) => void }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const save = () => text.trim() !== value && onSave(text.trim());
  return (
    <label className="flex flex-col gap-1.5 sm:flex-row sm:items-center sm:gap-2.5">
      <span className="text-[13px] text-muted">Links in messages open</span>
      <input
        value={text}
        placeholder={suggested}
        onChange={(e) => setText(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
        className="w-full rounded-full border border-line bg-raised px-3 py-1.5 font-mono text-xs text-text outline-none focus:border-edge-strong sm:w-60"
      />
    </label>
  );
}

// -- adding or changing a service -------------------------------------------------------

function ServiceDialog({ kinds, service, onClose, onSaved }: { kinds: Kind[]; service: Service | null; onClose: () => void; onSaved: (p: Page) => void }) {
  const [kindKey, setKindKey] = useState(service?.kind ?? kinds[0].key);
  const kind = kinds.find((k) => k.key === kindKey)!;
  const blank = (k: Kind) => Object.fromEntries(k.fields.map((f) => [f.key, f.default]));
  const [fields, setFields] = useState<Record<string, string>>(service ? { ...service.fields } : blank(kind));
  const [name, setName] = useState(service?.name ?? "");
  const [busy, setBusy] = useState<"test" | "save" | "remove" | null>(null);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !busy && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, busy]);

  // What's saved in a hidden field only goes to the address it was saved for.
  const tidy = (v: string | undefined) => (v ?? "").trim().replace(/\/+$/, "");
  const moved = !!service && kind.fields.some((f) => f.address && tidy(fields[f.key] || f.default) !== tidy(service.fields[f.key]));

  const pick = (k: Kind) => {
    setKindKey(k.key);
    setFields(blank(k));
    setResult(null);
  };

  const run = async (what: "test" | "save" | "remove") => {
    setBusy(what);
    setResult(null);
    try {
      if (what === "test") {
        const r = await api.post<{ ok: boolean; error: string | null }>(`${URL}/test`, { kind: kindKey, id: service?.id, fields });
        setResult(r.ok ? { ok: true, text: `Test sent. Check ${name || "the service"}.` } : { ok: false, text: r.error ?? "It didn't send." });
      } else if (what === "remove") {
        onSaved(await api.del<Page>(`${URL}/services/${service!.id}`));
      } else if (service) {
        onSaved(await api.put<Page>(`${URL}/services/${service.id}`, { kind: kindKey, name, fields }));
      } else {
        onSaved(await api.post<Page>(`${URL}/services`, { kind: kindKey, name, fields }));
      }
    } catch (e) {
      setResult({ ok: false, text: e instanceof ApiError ? e.message : "Something went wrong." });
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/75 sm:items-center sm:p-8" onClick={() => !busy && onClose()}>
      <div
        role="dialog"
        aria-modal
        aria-label={service ? `Change ${service.label}` : "Add a service"}
        className="flex max-h-full w-[600px] max-w-full flex-col gap-5 overflow-y-auto rounded-t-[20px] border border-line bg-surface px-5 pt-6 pb-[calc(1.5rem+env(safe-area-inset-bottom))] shadow-[0_24px_64px_rgba(0,0,0,0.5)] sm:rounded-[20px] sm:p-7"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4">
          <div className="flex flex-col gap-1">
            <h2 className="font-display text-[26px] leading-[30px] font-extrabold tracking-[-0.02em]">{service ? service.label : "Add a service"}</h2>
            <p className="text-[13px] text-muted">{!service
                ? "Pick where messages should go."
                : kind.fields.some((f) => f.secret)
                  ? moved
                    ? "The address is different, so type the hidden fields again."
                    : "Leave a hidden field blank to keep what's saved."
                  : `Where ${service.name || "it"} sends messages.`}</p>
          </div>
          <button type="button" aria-label="Close" className="rounded-full p-1 text-muted hover:text-text" onClick={onClose}>
            <svg width="22" height="22" viewBox="0 0 22 22" fill="none" aria-hidden>
              <path d="M6 6l10 10M16 6L6 16" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
          </button>
        </div>

        {!service && (
          <div role="radiogroup" aria-label="Service" className="flex flex-wrap gap-2">
            {kinds.map((k) => {
              const on = k.key === kindKey;
              return (
                <button
                  key={k.key}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  onClick={() => !on && pick(k)}
                  className={cx(
                    "rounded-full px-3.5 py-2 text-[13px] transition-colors",
                    on ? "bg-accent font-semibold text-on-accent" : "font-medium text-soft ring-1 ring-line ring-inset hover:text-text",
                  )}
                >
                  {k.label}
                </button>
              );
            })}
          </div>
        )}

        <div className={cx("flex flex-col gap-4", !service && "border-t border-line pt-5")}>
          {kind.fields.map((f, i) => (
            <Field
              key={f.key}
              label={f.label}
              optional={f.optional}
              help={i === 0 ? kind.help : undefined}
            >
              <input
                type={f.secret ? "password" : "text"}
                autoComplete="off"
                spellCheck={false}
                value={fields[f.key] ?? ""}
                placeholder={f.secret && service?.has[f.key] && !moved ? "Saved: leave blank to keep it" : f.placeholder}
                onChange={(e) => setFields({ ...fields, [f.key]: e.target.value })}
                className="w-full rounded-[10px] border border-line bg-raised px-3 py-2.5 font-mono text-[13px] text-text outline-none placeholder:font-sans placeholder:text-muted focus:border-edge-strong"
              />
            </Field>
          ))}
          <Field label="Name" optional note="shown on the Notifications page">
            <input
              value={name}
              maxLength={60}
              placeholder={kind.key === "discord" ? "#plex-alerts" : "My phone"}
              onChange={(e) => setName(e.target.value)}
              className="w-full rounded-[10px] border border-line bg-raised px-3 py-2.5 text-sm text-text outline-none placeholder:text-muted focus:border-edge-strong"
            />
          </Field>
        </div>

        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex min-h-5 items-start gap-2 text-[13px]">
            {result && (
              <>
                <span className={cx("mt-1.5 h-[7px] w-[7px] shrink-0 rounded-full", result.ok ? "bg-approved" : "bg-failed")} />
                <span className={result.ok ? "text-soft" : "text-failed-soft"}>{result.text}</span>
              </>
            )}
            {!result && service && (
              <button type="button" className="text-failed hover:underline" disabled={!!busy} onClick={() => void run("remove")}>
                {busy === "remove" ? "Removing…" : `Remove ${service.label}`}
              </button>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-2 self-end">
            <Button busy={busy === "test"} disabled={!!busy} onClick={() => void run("test")}>
              Send a test
            </Button>
            <Button variant="primary" busy={busy === "save"} disabled={!!busy} onClick={() => void run("save")}>
              {service ? "Save" : `Add ${kind.label.replace(/ \(.*\)$/, "")}`}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function Field({ label, optional, note, help, children }: { label: string; optional?: boolean; note?: string; help?: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="flex items-baseline gap-1.5">
        <span className="text-[13px] font-semibold text-text">{label}</span>
        {(optional || note) && <span className="text-xs text-muted">{[optional && "optional", note].filter(Boolean).join(", ")}</span>}
      </span>
      {children}
      {help && <span className="text-xs leading-[17px] text-muted">{help}</span>}
    </label>
  );
}

// -- icons --------------------------------------------------------------------------------

function PlusIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden>
      <path d="M7 2.5v9M2.5 7h9" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}

function KindIcon({ kind }: { kind: string }) {
  const p = { stroke: "currentColor", strokeWidth: 1.5, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  let path: ReactNode;
  if (["ntfy", "pushover", "gotify"].includes(kind)) {
    path = (
      <>
        <rect x="5.5" y="2.5" width="9" height="15" rx="2" {...p} />
        <path d="M8.5 14.5h3" {...p} />
      </>
    );
  } else if (kind === "email") {
    path = (
      <>
        <rect x="2.5" y="4.5" width="15" height="11" rx="2" {...p} />
        <path d="M3 5.5l7 5.5 7-5.5" {...p} />
      </>
    );
  } else if (kind === "homeassistant") {
    path = <path d="M3 9.5L10 3.5l7 6V16a1 1 0 0 1-1 1h-3.5v-4.5h-5V17H4a1 1 0 0 1-1-1z" {...p} />;
  } else if (kind === "webhook") {
    path = (
      <>
        <path d="M8.5 11.5l3-3" {...p} />
        <path d="M7 9l-1.8 1.8a2.6 2.6 0 0 0 3.7 3.7L10.7 13M13 11l1.8-1.8a2.6 2.6 0 0 0-3.7-3.7L9.3 7" {...p} />
      </>
    );
  } else {
    path = <path d="M3 5.5A2.5 2.5 0 0 1 5.5 3h9A2.5 2.5 0 0 1 17 5.5v6a2.5 2.5 0 0 1-2.5 2.5H9l-4 3v-3h.5A2.5 2.5 0 0 1 3 11.5z" {...p} />;
  }
  return (
    <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden>
      {path}
    </svg>
  );
}
