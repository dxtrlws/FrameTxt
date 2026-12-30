// Settings → Notifications: where messages go (Discord, Telegram, ntfy… through Apprise) and which events send one.
import { House, Mail, MessageSquare, Smartphone, Webhook, type LucideIcon } from "lucide-react";
import { useCallback, useEffect, useId, useState, type ReactNode } from "react";
import { api, ApiError } from "../api";
import { formatWhen } from "../time";
import { Banner, Button, cx, InfoDialog, PageHeader, Spinner, Toggle } from "../ui";
import { Block, Dot, FieldRow, input, monoInput, Row, Section, Choices } from "./SettingsParts";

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
  { key: "replaced", title: "A sent card was replaced on your server", note: "Another app, or your server itself, put a different picture on an episode." },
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

  const header = <PageHeader title="Notifications" subtitle="Messages to your phone or chat when cards are ready or something stops working." />;
  if (!page)
    return (
      <>
        {header}
        {error ? <Banner tone="error" title={error} /> : <Spinner className="text-muted" />}
      </>
    );

  return (
    <>
      {header}
      {error && <Banner tone="error" title={error} />}
      {page.unreadable && (
        <Banner tone="error" title="The saved services can't be read">
          secret.key changed since they were added. Add them again.
        </Banner>
      )}
      <Section
        title="Send to"
        note="Where FrameTxt sends a message when something on the list below happens."
        action={
          <Button type="button" onClick={() => setEditing("new")}>
            Add a service
          </Button>
        }
      >
        {page.services.length === 0 && (
          <Block className="text-sm text-muted">No services yet. Add one and FrameTxt can tell you when new cards are ready, or when something stops working.</Block>
        )}
        {page.services.map((s) => (
          <ServiceRow key={s.id} service={s} onEdit={() => setEditing(s)} onTested={load} />
        ))}
        <LinkField value={page.link} suggested={page.link_suggested} onSave={(link) => change({ link })} />
      </Section>

      <Section title="When to send" note="Every service above gets each one that's on.">
        {EVENTS.map((e) => (
          <Row key={e.key} title={e.title} note={e.note}>
            <Toggle checked={page.events[e.key]} onChange={(v) => void change({ events: { [e.key]: v } })} label={e.title} />
          </Row>
        ))}
      </Section>

      <p className="px-0.5 text-[13px] leading-[19px] text-muted">
        Messages name the show and episode and link back here. Nothing else about your library leaves this server, and nothing is sent until you add a service.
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

function ServiceRow({ service: s, onEdit, onTested }: { service: Service; onEdit: () => void; onTested: () => Promise<void> }) {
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
  const Icon = ICONS[s.kind] ?? MessageSquare;
  return (
    <Row
      icon={
        <span aria-hidden className="hidden size-9 shrink-0 items-center justify-center rounded-lg bg-raised text-soft @lg:flex">
          <Icon className="size-4.5" />
        </span>
      }
      title={
        <>
          {s.label} <span className="font-normal text-muted">{s.name || s.where}</span>
        </>
      }
      note={
        <span className="flex items-start gap-2">
          <Dot tone={!last ? "bg-queued" : last.ok ? "bg-approved" : "bg-failed"} className="mt-[6px]" />
          {!last ? (
            "No messages yet"
          ) : last.ok ? (
            <span>
              Last message {whenLower(last.at)} · {last.title}
            </span>
          ) : (
            <span className="text-failed">
              Didn't send {whenLower(last.at)}: {last.error}
            </span>
          )}
        </span>
      }
    >
      <Button type="button" variant="ghost" busy={testing} onClick={() => void test()}>
        Send a test
      </Button>
      <Button type="button" onClick={onEdit}>
        Edit
      </Button>
    </Row>
  );
}

function LinkField({ value, suggested, onSave }: { value: string; suggested: string; onSave: (v: string) => void }) {
  const id = useId();
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const save = () => text.trim() !== value && onSave(text.trim());
  return (
    <FieldRow label="Links open" htmlFor={id} hint="FrameTxt's address in the links in messages.">
      <input id={id} value={text} placeholder={suggested} onChange={(e) => setText(e.target.value)} onBlur={save} onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()} spellCheck={false} className={monoInput} />
    </FieldRow>
  );
}

// -- adding or changing a service -------------------------------------------------------

function ServiceDialog({ kinds, service, onClose, onSaved }: { kinds: Kind[]; service: Service | null; onClose: () => void; onSaved: (p: Page) => void }) {
  const formId = useId();
  const [kindKey, setKindKey] = useState(service?.kind ?? kinds[0].key);
  const kind = kinds.find((k) => k.key === kindKey)!;
  const blank = (k: Kind) => Object.fromEntries(k.fields.map((f) => [f.key, f.default]));
  const [fields, setFields] = useState<Record<string, string>>(service ? { ...service.fields } : blank(kind));
  const [name, setName] = useState(service?.name ?? "");
  const [busy, setBusy] = useState<"test" | "save" | "remove" | null>(null);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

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
    <InfoDialog
      title={service ? `Change ${service.label}` : "Add a service"}
      subtitle={
        !service
          ? "Pick where messages should go."
          : kind.fields.some((f) => f.secret)
            ? moved
              ? "The address is different, so type the hidden fields again."
              : "Leave a hidden field blank to keep what's saved."
            : `Where ${service.name || "it"} sends messages.`
      }
      onClose={onClose}
      busy={!!busy}
      className="w-[600px]"
      buttons={
        <>
          {service && (
            <Button type="button" variant="danger" className="mr-auto" busy={busy === "remove"} disabled={!!busy} onClick={() => void run("remove")}>
              Remove
            </Button>
          )}
          <Button type="button" busy={busy === "test"} disabled={!!busy} onClick={() => void run("test")}>
            Send a test
          </Button>
          <Button type="submit" form={formId} variant="primary" busy={busy === "save"} disabled={!!busy}>
            {service ? "Save" : `Add ${kind.label.replace(/ \(.*\)$/, "")}`}
          </Button>
        </>
      }
    >
      {!service && (
        <Choices label="Service" className="flex flex-wrap gap-2 pb-5">
          {kinds.map((k) => {
            const on = k.key === kindKey;
            return (
              <button
                key={k.key}
                type="button"
                role="radio"
                aria-checked={on}
                onClick={() => !on && pick(k)}
                className={cx("rounded-lg border px-3 py-1.5 text-[13px] leading-[18px] font-medium", on ? "border-text bg-raised text-text" : "border-edge text-soft hover:text-text")}
              >
                {k.label}
              </button>
            );
          })}
        </Choices>
      )}
      <form
        id={formId}
        onSubmit={(e) => {
          e.preventDefault();
          void run("save");
        }}
        className="flex flex-col gap-4"
      >
        {kind.fields.map((f, i) => (
          <Field key={f.key} label={f.label} optional={f.optional} help={i === 0 ? kind.help : undefined}>
            <input
              type={f.secret ? "password" : "text"}
              autoComplete="off"
              spellCheck={false}
              value={fields[f.key] ?? ""}
              placeholder={f.secret && service?.has[f.key] && !moved ? "Saved: leave blank to keep it" : f.placeholder}
              onChange={(e) => setFields({ ...fields, [f.key]: e.target.value })}
              className={monoInput}
            />
          </Field>
        ))}
        <Field label="Name" optional note="shown on the Notifications page">
          <input value={name} maxLength={60} placeholder={kind.key === "discord" ? "#plex-alerts" : "My phone"} onChange={(e) => setName(e.target.value)} className={input} />
        </Field>
        <div role="status" className="text-[13px] leading-[19px] empty:hidden">
          {result && (
            <span className="flex items-start gap-2">
              <Dot tone={result.ok ? "bg-approved" : "bg-failed"} className="mt-[6px]" />
              <span className={cx("min-w-0 [overflow-wrap:anywhere]", result.ok ? "text-soft" : "text-failed")}>{result.text}</span>
            </span>
          )}
        </div>
      </form>
    </InfoDialog>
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

const ICONS: Record<string, LucideIcon> = {
  ntfy: Smartphone,
  pushover: Smartphone,
  gotify: Smartphone,
  email: Mail,
  homeassistant: House,
  webhook: Webhook,
};
