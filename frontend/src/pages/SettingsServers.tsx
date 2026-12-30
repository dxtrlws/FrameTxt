import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, timeAgo, type MainPlan, type MediaServerRow, type MissingShow, type ServerLibrary, type ShowThere } from "../api";
import { confirm } from "../confirm";
import { Link } from "../router";
import { ServerLogo } from "../ServerLogo";
import { Button, cx, Spinner } from "../ui";
import { AddServer } from "./AddServer";
import { CheckBadge, EditServer } from "./EditServer";
import { MakeMain } from "./MakeMain";
import { Dot, input, textButton } from "./SettingsParts";

export function plural(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

/** "TV Shows, Kids TV and Anime": the libraries that are on, or all of them when none is. */
export function libraryNames(libraries: { title: string; enabled: boolean }[]): string {
  const on = libraries.filter((l) => l.enabled);
  return listed((on.length ? on : libraries).map((l) => l.title));
}

export function listed(names: string[], word = "and"): string {
  return names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} ${word} ${names[names.length - 1]}`;
}

/** Settings → Media servers, under the main server: the ones that get every card too. The main server stays the
 * only source of shows and stills; each other server keeps its own sent state, backup and change check. */
export function OtherServers({
  mainLabel,
  adding,
  setAdding,
  onChanged,
  onMadeMain,
}: {
  mainLabel: string;
  adding: boolean;
  setAdding: (on: boolean) => void;
  onChanged: () => Promise<void>;
  onMadeMain: () => Promise<void>;
}) {
  const [extras, setExtras] = useState<MediaServerRow[] | null>(null);
  const [main, setMain] = useState<MediaServerRow | null>(null);
  const [making, setMaking] = useState<{ server: MediaServerRow; plan: MainPlan } | null>(null);
  const mainLibraries: ServerLibrary[] = main?.libraries ?? [];
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  // The server whose missing shows are shown (`?missing=<id>`: from "Match by hand" on the show page)
  const [open, setOpen] = useState<number | null>(() => Number(new URLSearchParams(window.location.search).get("missing")) || null);

  const load = () =>
    api
      .get<{ main: MediaServerRow | null; extras: MediaServerRow[] }>("/api/servers")
      .then((r) => {
        setMain(r.main);
        setExtras(r.extras);
      })
      .catch(() => setExtras([]));

  useEffect(() => {
    load();
  }, []);

  const added = async () => {
    setAdding(false);
    setError(null);
    try {
      await api.post("/api/sync"); // finds its episodes
    } catch {
      // a sync already running reads it too
    }
    await onChanged();
    await load();
    window.setTimeout(load, 4000);
  };

  const saved = async (needsSync: boolean) => {
    setEditing(null);
    if (needsSync) await api.post("/api/sync").catch(() => undefined); // one already running reads it too
    await onChanged();
    await load();
  };

  const remove = async (s: MediaServerRow) => {
    if (!(await confirm({ title: `Remove ${s.name}?`, text: "FrameTxt stops sending cards to it. Cards already there stay there.", action: `Remove ${s.name}`, danger: true }))) return;
    setBusy(s.id);
    try {
      await api.del(`/api/servers/${s.id}`);
      await onChanged();
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't remove it.");
    }
    setBusy(null);
  };

  const askMain = async (s: MediaServerRow) => {
    setBusy(s.id);
    setError(null);
    try {
      setMaking({ server: s, plan: await api.post<MainPlan>(`/api/servers/${s.id}/main/preview`) });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : `Couldn't read ${s.name}.`);
    }
    setBusy(null);
  };

  const sendMissing = async (s: MediaServerRow) => {
    setBusy(s.id);
    try {
      await api.post(`/api/servers/${s.id}/send`);
      window.setTimeout(load, 3000);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't send them.");
    }
    setBusy(null);
  };

  return (
    <div id="other" className="flex scroll-mt-6 flex-col gap-6">
      {error && (
        <p role="alert" className="text-sm text-failed">
          {error}
        </p>
      )}
      {making && main && (
        <MakeMain
          server={making.server}
          plan={making.plan}
          main={main}
          others={(extras ?? []).filter((s) => s.id !== making.server.id)}
          onClose={() => setMaking(null)}
          onDone={async () => {
            setMaking(null);
            await onMadeMain();
          }}
        />
      )}
      {adding && <AddServer mainLabel={mainLabel} mainLibraries={mainLibraries} onAdded={added} onClose={() => setAdding(false)} />}
      {extras === null && <Spinner className="text-muted" />}
      {extras?.map((s) => {
        const c = s.counts;
        const replaced = c ? c.stale + c.taken_over : 0;
        if (editing === s.id)
          return (
            <div key={s.id} className="rounded-xl bg-surface">
              <EditServer
                server={s}
                mainLibraries={mainLibraries}
                onSaved={(_server, needsSync) => saved(needsSync)}
                onClose={() => setEditing(null)}
                footer={(changed) => (
                  <>
                    <Button
                      type="button"
                      onClick={() => askMain(s)}
                      busy={busy === s.id}
                      disabled={changed || s.held}
                      title={s.held ? "Check its library mapping first" : changed ? "Save your changes first" : undefined}
                    >
                      Make main
                    </Button>
                    <Button type="button" variant="danger" onClick={() => remove(s)} disabled={busy === s.id}>
                      Remove
                    </Button>
                  </>
                )}
              />
            </div>
          );
        return (
          <section key={s.id} aria-label={s.name} className="rounded-xl bg-surface">
            <ServerCard
              kind={s.kind}
              name={s.name}
              badge={s.held && <CheckBadge />}
              address={s.base_url}
              libraries={libraryNames(s.libraries)}
              about={`${s.label}${s.version ? ` ${s.version}` : ""} · ${s.last_sync_at ? `synced ${timeAgo(s.last_sync_at)}` : "not synced yet"}`}
              state={
                s.sync?.error ? (
                  <CardsState tone="bg-failed">
                    <span className="text-failed">Last sync couldn't read it: {s.sync.error}</span>
                  </CardsState>
                ) : (
                  c && (
                    <CardsState tone={c.failed ? "bg-failed" : replaced || s.sync?.missing ? "bg-stale" : "bg-approved"}>
                      {plural(c.sent + c.stale + c.taken_over, "card")} there
                      {s.sync?.of_shows ? ` · ${s.sync.shows} of ${plural(s.sync.of_shows, "show")} with cards found` : ""}
                      {replaced > 0 && <span className="text-stale"> · {replaced} replaced there</span>}
                      {c.kept > 0 && ` · keeping ${plural(c.kept, "picture")} of its own`}
                      {c.artist > 0 && ` · ${plural(c.artist, "artist card")}`}
                      {c.failed > 0 && <span className="text-failed"> · {c.failed} couldn't be sent</span>}
                      {!!s.sync?.missing && (
                        <button type="button" aria-expanded={open === s.id} className={cx(textButton, "ml-2")} onClick={() => setOpen(open === s.id ? null : s.id)}>
                          {open === s.id ? "Hide" : "See"} what's missing ({s.sync.missing})
                        </button>
                      )}
                      {c.failed > 0 && c.failed_why && <span className="block text-failed">{c.failed_why}</span>}
                    </CardsState>
                  )
                )
              }
            >
              {c && c.to_send > 0 && !s.held && (
                <Button type="button" onClick={() => sendMissing(s)} busy={busy === s.id} title={`Send cards already on ${mainLabel} to ${s.name}`}>
                  Send {plural(c.to_send, "card")}
                </Button>
              )}
              <Button type="button" onClick={() => setEditing(s.id)} disabled={busy === s.id} aria-label={`Edit ${s.name}`}>
                Edit
              </Button>
            </ServerCard>
            {open === s.id && <MissingShows server={s} onMatched={load} />}
          </section>
        );
      })}
    </div>
  );
}

/** A server that isn't open: its logo, what's on it, how its cards are doing, and its buttons. */
export function ServerCard({
  kind,
  name,
  badge,
  address,
  libraries,
  about,
  state,
  children,
}: {
  kind: string;
  name: string;
  badge?: ReactNode;
  address: string;
  libraries: string;
  about: string;
  state?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-start gap-4 px-4 py-4 @lg:px-5">
      <ServerLogo kind={kind} />
      <div className="flex min-w-0 flex-1 basis-60 flex-col gap-0.5 text-[13px] leading-[19px]">
        <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-base leading-[22px] font-semibold [overflow-wrap:anywhere]">
          {name}
          {badge}
        </span>
        <span className="font-mono text-xs leading-[18px] break-all text-muted">{address}</span>
        {libraries && <span className="text-soft">{libraries}</span>}
        <span className="text-muted">{about}</span>
        {state}
      </div>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}

/** How a server's cards are doing, after a dot. */
export function CardsState({ tone, children }: { tone: string; children: ReactNode }) {
  return (
    <span className="flex items-start gap-2 pt-1 text-soft">
      <Dot tone={tone} className="mt-[6px]" />
      <span className="min-w-0 [overflow-wrap:anywhere]">{children}</span>
    </span>
  );
}

const WHY: Record<MissingShow["reason"], (name: string) => string> = {
  no_match: (n) => `No show on ${n} has the same TMDB, TVDB or IMDb id, or the same title. Check it's in a library ${n} reads and matched to the right show there, then sync. Or match it here.`,
  title_shared: (n) => `More than one show on ${n} has this title, and none has the same id. Match it here.`,
  hand_gone: (n) => `The show you matched it to isn't on ${n} any more. Match it again.`,
  episodes: (n) => `Found, but these episodes with cards aren't on ${n}. It may not have them yet, or numbers them differently.`,
};

/** Shows with cards that weren't found on one of the other servers at the last sync, why, and a way to match
 * each by hand. */
function MissingShows({ server, onMatched }: { server: MediaServerRow; onMatched: () => Promise<void> }) {
  const [shows, setShows] = useState<MissingShow[] | null>(null);
  const [matching, setMatching] = useState<number | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = () =>
    api
      .get<{ shows: MissingShow[] }>(`/api/servers/${server.id}/missing`)
      .then((r) => setShows(r.shows))
      .catch(() => setShows([]));

  useEffect(() => {
    load();
  }, [server.id, server.sync?.at]);

  const matched = async (msg: string) => {
    setMatching(null);
    setNote(msg);
    await onMatched();
    window.setTimeout(async () => {
      await load();
      await onMatched();
    }, 4000);
  };

  if (shows === null)
    return (
      <div className="px-4 pb-4 @lg:px-5">
        <Spinner className="text-muted" />
      </div>
    );
  return (
    <div className="flex flex-col gap-2 border-t border-line px-4 py-3.5 @lg:px-5">
      {note && <p className="text-[13px] text-approved">{note}</p>}
      {shows.length === 0 ? (
        <p className="text-[13px] text-muted">Nothing missing at the last sync.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-line">
          {shows.map((m) => (
            <li key={m.show_id} className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0">
              <div className="flex items-center gap-3">
                <div className="flex min-w-0 flex-1 flex-col">
                  <span className="text-sm">
                    <Link href={`/shows/${m.show_id}`} className="font-semibold text-text hover:underline">
                      {m.title}
                    </Link>
                    <span className="text-muted">
                      {m.year ? ` (${m.year})` : ""}
                      {m.library ? ` · ${m.library}` : ""} · {plural(m.cards, "card")}
                      {m.by_hand ? " · matched by hand" : ""}
                    </span>
                  </span>
                  <span className="text-xs leading-5 text-muted">{WHY[m.reason](server.name)}</span>
                  {m.episodes && m.episodes.length > 0 && <span className="font-mono text-xs text-muted">{m.episodes.join(" · ")}</span>}
                </div>
                {m.reason !== "episodes" && matching !== m.show_id && (
                  <Button type="button" onClick={() => setMatching(m.show_id)}>
                    Match
                  </Button>
                )}
              </div>
              {matching === m.show_id && (
                <MatchSearch server={server} show={m} onDone={matched} onCancel={() => setMatching(null)} />
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function MatchSearch({
  server,
  show,
  onDone,
  onCancel,
}: {
  server: MediaServerRow;
  show: MissingShow;
  onDone: (msg: string) => Promise<void>;
  onCancel: () => void;
}) {
  const [q, setQ] = useState(show.title);
  const [found, setFound] = useState<ShowThere[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const search = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!q.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const r = await api.get<{ shows: ShowThere[] }>(`/api/servers/${server.id}/shows?${new URLSearchParams({ q: q.trim() })}`);
      setFound(r.shows);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't search.");
    }
    setBusy(false);
  };

  useEffect(() => {
    search();
  }, []);

  const pick = async (there: ShowThere) => {
    setBusy(true);
    try {
      await api.put(`/api/servers/${server.id}/match`, { show_id: show.show_id, remote_id: there.id });
      await onDone(`${show.title} is matched to ${there.title} on ${server.name}. Syncing now; its cards can then be sent.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't match it.");
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-2 rounded-lg border border-line p-3">
      <form onSubmit={search} className="flex flex-wrap items-center gap-2">
        <input className={cx(input, "flex-1 basis-40")} value={q} onChange={(e) => setQ(e.target.value)} aria-label={`Search ${server.name}`} placeholder={`Search ${server.name}`} />
        <Button type="submit" busy={busy}>
          Search
        </Button>
        <Button variant="ghost" type="button" onClick={onCancel}>
          Cancel
        </Button>
      </form>
      {error && <p className="text-xs text-failed">{error}</p>}
      {found && found.length === 0 && <p className="text-xs text-muted">No show on {server.name} has that in its title.</p>}
      {found && found.length > 0 && (
        <ul className="flex flex-col">
          {found.map((t) => (
            <li key={t.id}>
              <button
                className="flex w-full items-baseline gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-raised disabled:opacity-50"
                disabled={busy}
                onClick={() => pick(t)}
              >
                <span className="font-semibold">{t.title}</span>
                <span className="text-xs text-muted">
                  {t.year ?? ""} · {t.library}
                  {t.tmdb_id ? ` · TMDB ${t.tmdb_id}` : ""}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
