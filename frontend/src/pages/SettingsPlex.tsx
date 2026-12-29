import { useEffect, useState } from "react";
import { api, ApiError, fmt, hasPlex, timeAgo, type FinishSwitching as Left, type LibraryInfo, type MediaServerRow, type Status } from "../api";
import { Link, navigate } from "../router";
import { Banner, Button, PageHeader } from "../ui";
import { EditServer, MainBadge } from "./EditServer";
import { FinishSwitching } from "./FinishSwitching";
import { KometaSection } from "./SettingsKometa";
import { LocalThumbsSection } from "./SettingsLocalThumbs";
import { Block, Row } from "./SettingsParts";
import { libraryNames, OtherServers, ServerCard, CardsState } from "./SettingsServers";

type Summary = { on_plex: number; locked: number; changed: number; taken_over?: number };
/** Settings → Media servers: the connected server, the others that get cards, Kometa (Plex only), and files next to the video. */
export function PlexSettings({ status, onChanged }: { status: Status | null; onChanged: () => Promise<void> }) {
  const label = status?.server?.label ?? "the server";
  const canLock = status?.server?.can_lock ?? true;
  const [libs, setLibs] = useState<LibraryInfo[] | null>(null);
  const [main, setMain] = useState<MediaServerRow | null>(null);
  const [left, setLeft] = useState<Left | null>(null);
  const [editing, setEditing] = useState(() => new URLSearchParams(window.location.search).get("edit") === "main");
  const [adding, setAdding] = useState(false);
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

  const others = !!status?.extras?.length;

  return (
    <>
      <PageHeader
        title="Media servers"
        subtitle="FrameTxt reads its library from your main server and sends cards to all of them."
        actions={
          server && (
            <Button type="button" onClick={() => setAdding(true)} disabled={adding}>
              Add a server
            </Button>
          )
        }
      />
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

      {!server ? (
        <section aria-label="Main server" className="rounded-xl bg-surface [&>:first-child]:border-t-0">
          <Row title="Not connected" note="FrameTxt reads your episodes from a media server and sends finished cards back.">
            <Button type="button" variant="primary" onClick={() => navigate("/setup?step=server")}>
              Connect
            </Button>
          </Row>
        </section>
      ) : main && editing ? (
        <div className="rounded-xl bg-surface">
          <EditServer server={main} libraries={libs} onSaved={saved} onClose={() => setEditing(false)} />
        </div>
      ) : (
        <section aria-label="Main server" className="rounded-xl bg-surface">
          <ServerCard
            kind={server.kind}
            name={server.name}
            badge={<MainBadge />}
            address={server.base_url}
            libraries={libs ? libraryNames(libs) : ""}
            about={`${server.label}${server.version ? ` ${server.version}` : ""} · ${server.last_sync_at ? `synced ${timeAgo(server.last_sync_at)}` : "not synced yet"}`}
            state={
              plex && (
                <CardsState tone={plex.changed || plex.taken_over || (canLock && plex.locked !== plex.on_plex) ? "bg-stale" : "bg-approved"}>
                  {fmt(plex.on_plex)} {plex.on_plex === 1 ? "card" : "cards"}
                  {canLock && plex.on_plex > 0 && (plex.locked === plex.on_plex ? ", all locked" : <span className="text-stale">, {fmt(plex.locked)} locked</span>)}
                  {plex.changed > 0 && (
                    <span className="text-stale">
                      {" "}
                      · {fmt(plex.changed)} {canLock ? "changed" : "replaced"} in {label}
                    </span>
                  )}
                  {!!plex.taken_over && <span className="text-stale"> · {fmt(plex.taken_over)} replaced by another app</span>}
                </CardsState>
              )
            }
          >
            <Button type="button" variant="ghost" onClick={checkPlex} busy={checking}>
              Check {label} now
            </Button>
            <Button type="button" onClick={() => setEditing(true)} disabled={!main} aria-label={`Edit ${server.name}`}>
              Edit
            </Button>
          </ServerCard>
          <Block className="text-[13px] leading-[19px] text-muted">
            {canLock
              ? `Every sync checks whether something else replaced a card in ${label}. `
              : `${label} can't lock just the episode picture. FrameTxt checks after each sync and tells you if a card was replaced, for example by a metadata refresh. `}
            The originals are backed up and can be put back from each show.
          </Block>
        </section>
      )}

      {server && <OtherServers key={round} mainLabel={label} adding={adding} setAdding={setAdding} onChanged={onChanged} onMadeMain={madeMain} />}

      {server && (
        <div className="flex flex-col gap-2 px-0.5 text-[13px] leading-[19px] text-muted">
          <p>
            {others
              ? `Shows, posters and stills come from ${label}. Each sync finds the same episodes on the other servers, by TMDB, TVDB or IMDb id, then by title, season and number. Sending a card sends it to all of them; each keeps its own backup of the original. To use another server as main, open it with Edit and choose Make main.`
              : "You can add another Plex, Jellyfin, Emby or Tofa. It gets every card you send."}
          </p>
          <p>
            When FrameTxt syncs, and whether new episodes' cards go out without review, is in{" "}
            <Link href="/settings/new-episodes" className="font-semibold text-text hover:underline">
              New episodes and schedules
            </Link>
            .
          </p>
        </div>
      )}

      {/* Kometa only works with Plex: shown when a Plex server gets cards (the main one or another). */}
      {hasPlex(status) && <KometaSection status={status} />}
      <LocalThumbsSection />
    </>
  );
}
