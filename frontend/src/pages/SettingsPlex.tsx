import { useEffect, useState } from "react";
import { api, ApiError, hasPlex, timeAgo, type FinishSwitching as Left, type LibraryInfo, type MediaServerRow, type Status } from "../api";
import { Link, navigate } from "../router";
import { ServerLogo } from "../ServerLogo";
import { Banner, Button, Spinner } from "../ui";
import { EditServer, MainBadge } from "./EditServer";
import { FinishSwitching } from "./FinishSwitching";
import { KometaSection } from "./SettingsKometa";
import { libraryNames, OtherServers } from "./SettingsServers";

type Summary = { on_plex: number; locked: number; changed: number; taken_over?: number };
/** Settings → Media servers: the connected server, the others that get cards, its TV libraries, and Kometa (Plex only). */
export function PlexSettings({ status, onChanged }: { status: Status | null; onChanged: () => Promise<void> }) {
  const label = status?.server?.label ?? "the server";
  const canLock = status?.server?.can_lock ?? true;
  const [libs, setLibs] = useState<LibraryInfo[] | null>(null);
  const [main, setMain] = useState<MediaServerRow | null>(null);
  const [left, setLeft] = useState<Left | null>(null);
  const [editing, setEditing] = useState(() => new URLSearchParams(window.location.search).get("edit") === "main");
  const [round, setRound] = useState(0); // the other servers are read again when another one is made main
  const [message, setMessage] = useState<{ tone: "error" | "info"; text: string } | null>(null);
  const [plex, setPlex] = useState<Summary | null>(null);
  const [checking, setChecking] = useState(false);

  const loadPlex = () =>
    api
      .get<Summary>("/api/plex/summary")
      .then(setPlex)
      .catch(() => undefined);

  const loadMain = () =>
    api
      .get<{ main: MediaServerRow | null; finish: Left | null }>("/api/servers")
      .then((r) => {
        setMain(r.main);
        setLeft(r.finish);
      })
      .catch(() => undefined);

  const loadLibraries = (refresh: boolean) =>
    api
      .get<{ libraries: LibraryInfo[]; plex_error: { message: string } | null }>(`/api/libraries${refresh ? "?refresh=true" : ""}`)
      .then((r) => {
        setLibs(r.libraries);
        if (r.plex_error) setMessage({ tone: "error", text: `Couldn't refresh the list from the server: ${r.plex_error.message}` });
      })
      .catch((e) => setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Couldn't load libraries." }));

  useEffect(() => {
    loadPlex();
    loadLibraries(true);
  }, []);

  // Also when a server's mapping was checked, or a sync has read the main server (it looks for the videos too).
  const heldNow = status?.extras.map((s) => `${s.id}${s.held}`).join();
  useEffect(() => {
    loadMain();
  }, [heldNow, status?.server?.last_sync_at, status?.finish_switching]);

  const checkPlex = async () => {
    setChecking(true);
    try {
      await api.post("/api/plex/check");
      await onChanged();
      setMessage({ tone: "info", text: `Syncing with ${label}. Cards changed in ${label} go back to review.` });
      window.setTimeout(loadPlex, 4000);
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Couldn't start the check." });
    }
    setChecking(false);
  };

  const saved = async (_server: MediaServerRow, needsSync: boolean) => {
    setEditing(false);
    setMessage(null);
    if (needsSync) await api.post("/api/sync").catch(() => undefined); // one already running picks the change up
    await Promise.all([onChanged(), loadMain(), loadLibraries(false)]);
  };

  const madeMain = async () => {
    setEditing(false);
    setMessage(null);
    setPlex(null);
    await Promise.all([onChanged(), loadMain(), loadPlex(), loadLibraries(false)]);
    setRound((n) => n + 1);
  };

  const server = status?.server;

  return (
    <>
      {message && <Banner tone={message.tone} title={message.text} />}

      {left && main && (
        <FinishSwitching
          left={left}
          main={main}
          onDismissed={async (now) => {
            setLeft(now);
            await onChanged();
          }}
        />
      )}

      <div className="flex flex-col gap-3">
        <span className="label-caps">Main server</span>
        {server && main && editing ? (
          <div className="overflow-hidden rounded-2xl bg-surface">
            <EditServer
              server={main}
              libraries={libs}
              onSaved={saved}
              onClose={() => setEditing(false)}
            />
          </div>
        ) : (
        <div className="flex flex-wrap items-center gap-4 rounded-2xl bg-surface px-5 py-4">
          {server ? (
            <>
              <ServerLogo kind={server.kind} />
              <div className="flex min-w-[min(100%,200px)] flex-1 flex-col gap-[3px]">
                <span className="flex items-center gap-2.5 text-[15px] leading-5 font-semibold">
                  <span className="truncate">{server.name}</span>
                  <MainBadge />
                </span>
                <span className="truncate font-mono text-xs text-muted">{server.base_url}</span>
                {libs && libs.length > 0 && <span className="text-[13px] leading-[18px]">{libraryNames(libs)}</span>}
                <span className="text-[13px] leading-[18px] text-muted">
                  {server.label}
                  {server.version && ` ${server.version}`} · {server.last_sync_at ? `synced ${timeAgo(server.last_sync_at)}` : "not synced yet"}
                </span>
              </div>
              <Button onClick={() => setEditing(true)} disabled={!main} aria-label={`Edit ${server.name}`}>
                Edit
              </Button>
            </>
          ) : (
            <>
              <span className="h-2 w-2 shrink-0 rounded-full bg-queued" />
              <span className="flex-1 text-sm text-muted">Not connected.</span>
              <Button variant="primary" onClick={() => navigate("/setup?step=server")}>
                Connect
              </Button>
            </>
          )}
        </div>
        )}
        {server && plex && (
          <div className="flex items-center gap-4 px-1 text-sm">
            <span className="flex-1">
              {plex.on_plex} {plex.on_plex === 1 ? "card" : "cards"} on {label}
              {canLock && plex.on_plex > 0 && (
                <span className={plex.locked === plex.on_plex ? "text-approved" : "text-stale"}>
                  {" "}
                  · {plex.locked === plex.on_plex ? "all locked" : `${plex.locked} locked`}
                </span>
              )}
              {plex.changed > 0 && (
                <span className="text-stale">
                  {" "}
                  · {plex.changed} {canLock ? "changed" : "replaced"} in {label}
                </span>
              )}
              {!!plex.taken_over && <span className="text-stale"> · {plex.taken_over} replaced by another app</span>}
            </span>
            <button onClick={checkPlex} disabled={checking} className="flex items-center gap-2 font-semibold text-accent hover:brightness-110 disabled:opacity-50">
              {checking && <Spinner />}
              Check {label} now
            </button>
          </div>
        )}
        {server && canLock && (
          <p className="px-1 text-xs text-muted">
            Every sync checks whether something else replaced a card in {label}. The originals are backed up and can be put back from
            each show.
          </p>
        )}
        {server && !canLock && (
          <p className="flex gap-2.5 rounded-xl border border-line px-3.5 py-3 text-[13px] leading-[19px] text-muted">
            <span className="font-mono text-accent">i</span>
            <span>
              {label} can't lock just the episode picture. FrameTxt checks after each sync and tells you if a card was replaced, for
              example by a metadata refresh. The originals are backed up and can be put back from each show.
            </span>
          </p>
        )}
        {!!status?.extras?.length && <p className="px-1 text-xs text-muted">To use another server as main, open it and choose Make main.</p>}
      </div>

      {server && <OtherServers key={round} mainLabel={label} onChanged={onChanged} onMadeMain={madeMain} />}

      <p className="px-1 text-xs text-muted">
        FrameTxt syncs on its own (every 6 hours unless you change it in Settings → Schedules). To send new episodes' cards to {label}{" "}
        without review, see{" "}
        <Link href="/settings/new-episodes" className="font-semibold text-text hover:underline">
          New episodes
        </Link>
        .
      </p>

      {/* Kometa only works with Plex: shown when a Plex server gets cards (the main one or another). */}
      {hasPlex(status) && <KometaSection status={status} />}
    </>
  );
}
