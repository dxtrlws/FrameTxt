import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, epLabel, type CardOnServer, type EpisodeRow, type ShowServer } from "../api";
import { confirm } from "../confirm";
import { Link, navigate } from "../router";
import { cx, Spinner } from "../ui";
import { server } from "../server";

/** Where each card is, when cards go to other servers too (Concept B, "Named pills under the title"):
 * one pill per server under each episode, the main server first. A problem pill opens a small panel
 * that says what happened and gives one main button. With the main server alone none of this shows. */

type Tone = "sent" | "unsent" | "changed" | "failed" | "missing" | "kept" | "busy";

/** One pill: what it says and how it looks. `fix` is false for a pill that has nothing to fix. */
type Pill = { key: string; name: string; tone: Tone; words: string | null; fix: boolean; tag?: string };

/** The main server's pill. */
function mainPill(ep: EpisodeRow): Pill | null {
  const m = ep.main;
  if (!m || m.state === "none") return null;
  const name = server().label;
  switch (m.state) {
    case "sent":
      return { key: "main", name, tone: "sent", words: null, fix: false };
    case "busy":
      return { key: "main", name, tone: "busy", words: ep.status === "restoring" ? "restoring" : "sending", fix: false };
    case "artist":
      return { key: "main", name, tone: "kept", words: "artist's card", fix: false };
    case "no_artist":
    case "unchecked":
      return { key: "main", name, tone: "unsent", words: m.state === "unchecked" ? "not known yet" : "no artist's card", fix: false };
    case "stale":
      return { key: "main", name, tone: "changed", words: "changed there", fix: true };
    case "taken_over":
      return { key: "main", name, tone: "changed", words: "replaced again", fix: true };
    case "failed":
      return { key: "main", name, tone: "failed", words: "couldn't send", fix: true };
    case "old":
      return { key: "main", name, tone: "unsent", words: "older version", fix: true };
    default:
      return { key: "main", name, tone: "unsent", words: "not sent", fix: true };
  }
}

/** The card is on the main server as it is now, so the other servers can get it. */
function onMain(ep: EpisodeRow): boolean {
  return !!ep.version_id && ep.applied_version_id === ep.version_id && ["sent", "stale", "taken_over"].includes(ep.main?.state ?? "");
}

/** What another server has of this card, in the pill's words. */
function otherState(o: CardOnServer, ep: EpisodeRow): "covered" | "missing" | "unsent" | "old" | "sent" | "stale" | "taken_over" | "kept" | "artist" | "failed" {
  if (!o.found) return o.covered_by ? "covered" : "missing";
  if (o.state === "") return "unsent";
  if (o.state === "sent" && ep.version_id != null && o.sent_version_id !== ep.version_id) return "old";
  return o.state;
}

function otherPill(o: CardOnServer, ep: EpisodeRow): Pill {
  const ready = onMain(ep); // otherwise it goes there when it's sent to the main server
  const tag = o.copies > 1 ? `${o.copies} copies` : undefined;
  const base = { key: String(o.server_id), name: o.name, tag };
  const state = otherState(o, ep);
  // Nothing goes there until its library mapping is checked, so there's nothing to fix from here
  if (o.held && (state === "unsent" || state === "old" || state === "failed")) return { ...base, tone: "unsent", words: "waits for its mapping", fix: false };
  if (o.off) return { ...base, tone: "kept", words: "not updated there", fix: false };
  // The main server shows the artist's card and this one still has FrameTxt's: say whose it is
  if (ep.main?.state === "artist" && (state === "sent" || state === "old")) return { ...base, tone: "sent", words: "FrameTxt's card", fix: false };
  // Only an artist's card: there's nothing of FrameTxt's to send, so say what the server shows
  if (!ep.version_id && state !== "artist") {
    if (state === "missing") return { ...base, tone: "missing", words: "no episode", fix: false };
    if (state === "covered") return { ...base, tone: "missing", words: `see the ${o.covered_by} copy`, fix: false };
    if (o.artist_copies) return { ...base, tone: "kept", words: `artist's card on ${o.artist_copies} of ${o.copies}`, fix: false };
    return { ...base, tone: "unsent", words: o.artist_there === null ? "not known yet" : "no artist's card", fix: false };
  }
  switch (state) {
    case "artist":
      return { ...base, tone: "kept", words: "artist's card", fix: false };
    case "sent":
      return { ...base, tone: "sent", words: null, fix: false };
    case "covered":
      return { ...base, tone: "missing", words: `gets the ${o.covered_by} card`, fix: false };
    case "missing":
      return { ...base, tone: "missing", words: "no episode", fix: true };
    case "stale":
      return { ...base, tone: "changed", words: "changed there", fix: true };
    case "taken_over":
      return { ...base, tone: "changed", words: "replaced again", fix: true };
    case "kept":
      return { ...base, tone: "kept", words: "keeping theirs", fix: true };
    case "failed":
      return { ...base, tone: "failed", words: "couldn't send", fix: true };
    case "old":
      return { ...base, tone: "unsent", words: "older version", fix: ready };
    default:
      return { ...base, tone: "unsent", words: "not sent", fix: ready };
  }
}

const PILL: Record<Tone, { box: string; dot: string | null; text: string }> = {
  sent: { box: "border border-raised bg-surface", dot: "bg-approved", text: "text-text" },
  busy: { box: "border border-raised bg-surface", dot: null, text: "text-muted" },
  unsent: { box: "border-[1.5px] border-text", dot: "border-[1.5px] border-queued", text: "text-dim" },
  changed: { box: "border-[1.5px] border-stale bg-stale/[0.12]", dot: "bg-stale", text: "text-stale-soft" },
  failed: { box: "border-[1.5px] border-failed bg-failed/[0.12]", dot: "bg-failed", text: "text-failed-soft" },
  missing: { box: "border-[1.5px] border-dashed border-queued", dot: null, text: "text-queued" },
  kept: { box: "border border-raised bg-surface", dot: "bg-queued", text: "text-muted" },
};

function PillView({ pill, open, onClick }: { pill: Pill; open: boolean; onClick?: () => void }) {
  const look = PILL[pill.tone];
  // A pill with nothing to fix (waiting for the main server, or no card of FrameTxt's to send) is plain and quiet
  const quiet = pill.tone === "unsent" && !pill.fix;
  const body = (
    <>
      {pill.tone === "busy" ? <Spinner className="h-2.5 w-2.5" /> : look.dot && <span className={cx("h-1.5 w-1.5 shrink-0 rounded-full", look.dot)} />}
      <span className={cx("text-xs leading-4 font-semibold whitespace-nowrap", quiet ? "text-muted" : look.text)}>
        {pill.tone === "missing" && pill.fix ? <span className="line-through">{pill.name}</span> : pill.name}
        {pill.words && <span className={cx("font-normal", pill.tone === "unsent" && "text-queued")}> · {pill.words}</span>}
      </span>
      {pill.tag && <span className="font-mono text-[10px] leading-[14px] font-semibold text-dim">{pill.tag}</span>}
    </>
  );
  const cls = cx(
    "flex h-6 items-center gap-1.5 rounded-full px-2.5",
    quiet ? "border border-raised" : look.box,
    open && "ring-2 ring-text/40",
  );
  if (!onClick) return <span className={cls}>{body}</span>;
  return (
    <button type="button" onClick={onClick} className={cx(cls, "hover:brightness-125")} aria-expanded={open}>
      {body}
    </button>
  );
}

type Done = (message: string) => void;

/** Where a card is, in a few words, when the pills would only repeat themselves: every server has it ("Plex, Tofa"),
 *  or it's still in Review and none does (""). Null when the pills have something to say. */
export function everywhereText(ep: EpisodeRow): string | null {
  const main = mainPill(ep);
  if (!main) return "";
  const others = (ep.others ?? []).map((o) => otherPill(o, ep));
  if ([main, ...others].every((p) => p.tone === "sent" && !p.words)) return [main, ...others].map((p) => p.name).join(", ");
  if (ep.status === "needs_review" && main.words === "not sent" && others.every((p) => p.words === "not sent")) return "";
  return null;
}

/** The pills under one episode, and the panel of the one that's open. */
export function ServerPills({ ep, servers, onDone }: { ep: EpisodeRow; servers: ShowServer[]; onDone: Done }) {
  const [open, setOpen] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(null);
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation(); // the page's own Escape lets go of the ticked cards
      setOpen(null);
    };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  const main = mainPill(ep);
  if (!main) return null;
  const others = (ep.others ?? []).map((o) => ({ o, pill: otherPill(o, ep), there: servers.find((s) => s.server_id === o.server_id) }));
  const done: Done = (m) => {
    setOpen(null);
    onDone(m);
  };

  return (
    <div ref={ref} className="relative flex flex-wrap gap-1.5 pt-1.5">
      <PillView pill={main} open={open === "main"} onClick={main.fix ? () => setOpen(open === "main" ? null : "main") : undefined} />
      {others.map(({ pill }) => (
        <PillView key={pill.key} pill={pill} open={open === pill.key} onClick={pill.fix ? () => setOpen(open === pill.key ? null : pill.key) : undefined} />
      ))}
      {open && (
        <div className="absolute top-full right-0 left-0 z-20 mt-2">
          {open === "main" ? (
            <MainPanel ep={ep} onDone={done} />
          ) : (
            (() => {
              const it = others.find((x) => x.pill.key === open);
              return it ? <OtherPanel ep={ep} o={it.o} showFound={it.there?.show_found ?? true} onDone={done} /> : null;
            })()
          )}
        </div>
      )}
    </div>
  );
}

// -- the panels ---------------------------------------------------------------------------

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 rounded-xl border border-edge bg-surface p-4 text-left shadow-[0_12px_32px_#00000080]">
      <span className="text-[15px] leading-5 font-bold text-text">{title}</span>
      {children}
    </div>
  );
}

function Words({ children }: { children: ReactNode }) {
  return <p className="text-[13px] leading-[19px] text-dim">{children}</p>;
}

function Why({ error }: { error: string | null }) {
  if (!error) return null;
  return <div className="rounded-md bg-failed/[0.08] px-2.5 py-2 font-mono text-xs leading-[17px] break-words text-failed-soft">{error}</div>;
}

function Note({ children }: { children: ReactNode }) {
  return <p className="text-xs leading-[17px] text-subtle">{children}</p>;
}

const MAIN_BTN = "flex items-center gap-2 rounded-lg bg-text px-4 py-2 text-[13px] leading-4 font-semibold text-ground hover:brightness-90 disabled:opacity-50";
const SECOND_BTN = "rounded-lg border border-edge-strong px-3.5 py-[7px] text-[13px] leading-4 font-semibold text-text hover:bg-raised disabled:opacity-50";
const LINK_BTN = "px-1.5 py-2 text-[13px] leading-4 font-semibold text-dim hover:text-text";

/** Runs one action from a panel: a spinner while it runs, its error under the buttons if it fails. */
function useAction(onDone: Done) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = async (key: string, fn: () => Promise<string>) => {
    setBusy(key);
    setError(null);
    try {
      onDone(await fn());
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That didn't work. Try again.");
      setBusy(null);
    }
  };
  return { busy, error, run };
}

function Buttons({ children, error }: { children: ReactNode; error: string | null }) {
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
      {error && <p className="text-xs text-failed">{error}</p>}
    </>
  );
}

function MainPanel({ ep, onDone }: { ep: EpisodeRow; onDone: Done }) {
  const { busy, error, run } = useAction(onDone);
  const label = server().label;
  const m = ep.main!;
  const send = (ok: string) => () =>
    run("send", async () => {
      await api.post(`/api/cards/${ep.card_id}/apply`);
      return ok;
    });
  const open = (
    <button type="button" className={LINK_BTN} onClick={() => navigate(`/cards/${ep.card_id}`)}>
      Open the card →
    </button>
  );

  if (m.state === "stale" || m.state === "taken_over")
    return (
      <Panel title={`${label} shows another picture`}>
        <Words>
          {m.state === "taken_over"
            ? `Something on ${label} replaced the card again after it was sent back. FrameTxt only sends it there when you ask.`
            : `Something on ${label} replaced the card, probably a metadata refresh.`}
        </Words>
        <Buttons error={error}>
          <button type="button" className={MAIN_BTN} disabled={!!busy} onClick={send(`Sending it to ${label} again.`)}>
            {busy === "send" && <Spinner />} Send ours again
          </button>
          {open}
        </Buttons>
      </Panel>
    );
  if (m.state === "failed")
    return (
      <Panel title={`Couldn't send to ${label}`}>
        <Words>The last send didn't work. Nothing changed there.</Words>
        <Why error={m.error} />
        <Buttons error={error}>
          <button type="button" className={MAIN_BTN} disabled={!!busy} onClick={send(`Trying ${label} again.`)}>
            {busy === "send" && <Spinner />} Try again
          </button>
          <Link href="/settings/server" className={LINK_BTN}>
            {label} settings →
          </Link>
        </Buttons>
      </Panel>
    );
  const approved = ep.status === "approved" || ep.status === "applied";
  return (
    <Panel title={m.state === "old" ? `${label} has an older version` : `Not on ${label} yet`}>
      <Words>
        {approved
          ? m.state === "old"
            ? `This card was changed since it was sent. Send it to put the new one there.`
            : `This card is approved. Sending it backs up the picture there first.`
          : `Approve this card first, then send it.`}
      </Words>
      <Buttons error={error}>
        {approved ? (
          <button type="button" className={MAIN_BTN} disabled={!!busy} onClick={send(`Sending it to ${label}.`)}>
            {busy === "send" && <Spinner />} Send to {label}
          </button>
        ) : (
          <button type="button" className={MAIN_BTN} onClick={() => navigate(`/cards/${ep.card_id}`)}>
            Review it
          </button>
        )}
      </Buttons>
    </Panel>
  );
}

function OtherPanel({ ep, o, showFound, onDone }: { ep: EpisodeRow; o: CardOnServer; showFound: boolean; onDone: Done }) {
  const { busy, error, run } = useAction(onDone);
  const label = server().label;
  const name = o.name;
  const sendHere = (key: string, ok: string, undoKeep = false) => () =>
    run(key, async () => {
      if (undoKeep) await api.post(`/api/servers/${o.server_id}/keep`, { episode_id: ep.id, keep: false });
      await api.post(`/api/servers/${o.server_id}/send`, { episode_id: ep.id });
      return ok;
    });
  const state = otherState(o, ep);

  if (state === "missing")
    return showFound ? (
      <Panel title={`${name} doesn't have ${epLabel(ep.season, ep.number)}`}>
        <Words>{name} has the show but not this episode. When it shows up there, the next sync sends the card by itself.</Words>
        <Buttons error={error}>
          <button
            type="button"
            className={SECOND_BTN}
            disabled={!!busy}
            onClick={() =>
              run("sync", async () => {
                await api.post("/api/sync");
                return `Syncing ${label} and ${name}.`;
              })
            }
          >
            {busy === "sync" && <Spinner />} Sync {name} now
          </button>
        </Buttons>
      </Panel>
    ) : (
      <Panel title={`${name} doesn't have this show`}>
        <Words>FrameTxt couldn't find this show on {name}. If it's there under another name, match it by hand.</Words>
        <Buttons error={error}>
          <button type="button" className={SECOND_BTN} onClick={() => navigate(`/settings/server?missing=${o.server_id}`)}>
            Match by hand
          </button>
        </Buttons>
      </Panel>
    );
  if (state === "stale" || state === "taken_over")
    return (
      <Panel title={`${name} shows another picture`}>
        <Words>
          {state === "taken_over"
            ? `Something on ${name} replaced the card again after it was sent back. FrameTxt only sends it there when you ask.`
            : `Something on ${name} replaced the card, probably a metadata refresh.`}
        </Words>
        <Buttons error={error}>
          <button type="button" className={MAIN_BTN} disabled={!!busy || o.held || !onMain(ep)} onClick={sendHere("send", `Sending it to ${name} again.`)}>
            {busy === "send" && <Spinner />} Send ours again
          </button>
          <button
            type="button"
            className={SECOND_BTN}
            disabled={!!busy}
            onClick={() =>
              run("keep", async () => {
                await api.post(`/api/servers/${o.server_id}/keep`, { episode_id: ep.id, keep: true });
                return `Keeping ${name}'s picture for ${epLabel(ep.season, ep.number)}.`;
              })
            }
          >
            Keep theirs
          </button>
        </Buttons>
        {o.held && <Note>To send ours again, check {name}'s library mapping in Settings first.</Note>}
        <Note>
          Keep theirs: FrameTxt stops checking and sending this episode to {name}, and the pill turns grey. Send ours again undoes it.
        </Note>
      </Panel>
    );
  if (state === "kept")
    return (
      <Panel title={`Keeping ${name}'s picture`}>
        <Words>FrameTxt doesn't check or send this episode to {name}.</Words>
        <Buttons error={error}>
          <button type="button" className={MAIN_BTN} disabled={!!busy || o.held || !onMain(ep)} onClick={sendHere("send", `Sending it to ${name} again.`, true)}>
            {busy === "send" && <Spinner />} Send ours again
          </button>
        </Buttons>
        {!onMain(ep) && <Note>Send it to {label} first.</Note>}
        {o.held && <Note>Check {name}'s library mapping in Settings first.</Note>}
      </Panel>
    );
  if (state === "failed")
    return (
      <Panel title={`Couldn't send to ${name}`}>
        <Words>
          {o.sent_version_id != null
            ? `The card got there, but ${name} had a problem right after. Try again to finish.`
            : `Nothing changed there. ${name} may have been restarting or out of reach.`}
        </Words>
        <Why error={o.error} />
        <Buttons error={error}>
          <button type="button" className={MAIN_BTN} disabled={!!busy || !onMain(ep)} onClick={sendHere("send", `Trying ${name} again.`)}>
            {busy === "send" && <Spinner />} Try again
          </button>
          <Link href={`/settings/server`} className={LINK_BTN}>
            {name} settings →
          </Link>
        </Buttons>
      </Panel>
    );
  // not sent, or an older version there
  return (
    <Panel title={state === "old" ? `${name} has an older version` : `Not on ${name} yet`}>
      <Words>
        {state === "old"
          ? `${label} has the newer card. Send it to put it on ${name} too.`
          : o.sent_at
            ? `${label} has this card. It isn't on ${name} any more.`
            : `${label} has this card. It hasn't been sent to ${name} yet.`}
      </Words>
      <Buttons error={error}>
        <button type="button" className={MAIN_BTN} disabled={!!busy} onClick={sendHere("send", `Sending it to ${name}.`)}>
          {busy === "send" && <Spinner />} Send to {name}
        </button>
      </Buttons>
    </Panel>
  );
}

// -- the show header ------------------------------------------------------------------------

/** One box per other server with problems in this show (B2, "in the show header"). */
export function ServerBoxes({ episodes, servers, showId, showTitle, onDone }: { episodes: EpisodeRow[]; servers: ShowServer[]; showId: number; showTitle: string; onDone: Done }) {
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const carded = episodes.filter((e) => e.version_id && e.main && e.main.state !== "none");
  const boxes = servers
    .map((s) => {
      let unsent = 0, changed = 0, again = 0, failed = 0, missing = 0;
      let why: string | null = null;
      for (const ep of carded) {
        const o = ep.others?.find((x) => x.server_id === s.server_id);
        if (!o || o.off || o.held) continue;
        const st = otherState(o, ep);
        if (st === "missing") missing += 1;
        if (!onMain(ep)) continue;
        if (st === "unsent" || st === "old") unsent += 1;
        else if (st === "stale") changed += 1;
        else if (st === "taken_over") again += 1;
        else if (st === "failed") {
          failed += 1;
          why = why ?? o.error;
        }
      }
      return { s, unsent, changed, again, failed, missing, why };
    })
    .filter((b) => b.unsent + b.changed + b.again + b.failed + b.missing > 0);
  if (!boxes.length) return null;

  const send = async (s: ShowServer, n: number) => {
    if (n > 1 && !(await confirm({ title: `Send ${n} cards to ${s.name}?`, text: `Cards of ${showTitle}. Each picture there is backed up first.`, action: `Send ${n} cards` }))) return;
    setBusy(s.server_id);
    setError(null);
    try {
      const r = await api.post<{ queued: number }>(`/api/servers/${s.server_id}/send`, { show_id: showId });
      onDone(r.queued ? `${r.queued} ${r.queued === 1 ? "card is" : "cards are"} being sent to ${s.name}.` : `Nothing to send to ${s.name}.`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : `Couldn't send to ${s.name}.`);
    }
    setBusy(null);
  };

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-4">
        {boxes.map(({ s, unsent, changed, again, failed, missing, why }) => {
          const behind = unsent + changed;
          const parts = [
            unsent && `${unsent} not sent`,
            changed && `${changed} changed there`,
            again && `${again} replaced again (send ${again === 1 ? "it" : "them"} from the pill)`,
          ].filter(Boolean);
          return (
            <div key={s.server_id} className="contents">
              {failed > 0 ? (
                <Box tone="failed" title={`${s.name}: ${failed} couldn't send`} sub={[why ?? "", behind ? `${behind} behind` : ""].filter(Boolean).join(" · ")}>
                  <button type="button" className={SECOND_BTN} disabled={busy === s.server_id} onClick={() => send(s, failed + behind)}>
                    Try again
                  </button>
                </Box>
              ) : behind + again > 0 ? (
                <Box tone="behind" title={behind ? `${s.name} is ${behind} behind` : `${s.name}: ${again} replaced again`} sub={parts.join(" · ")}>
                  {behind > 0 && (
                    <button type="button" className={SECOND_BTN} disabled={busy === s.server_id} onClick={() => send(s, behind)}>
                      {busy === s.server_id && <Spinner />} Send {behind} to {s.name}
                    </button>
                  )}
                </Box>
              ) : null}
              {missing > 0 &&
                (s.show_found ? (
                  <Box tone="missing" title={`${missing} ${missing === 1 ? "episode isn't" : "episodes aren't"} on ${s.name}`} sub="Nothing to fix here" />
                ) : (
                  <Box tone="missing" title={`${showTitle} isn't on ${s.name}`} sub="Not found there at the last sync">
                    <Link href={`/settings/server?missing=${s.server_id}`} className={SECOND_BTN}>
                      Match by hand
                    </Link>
                  </Box>
                ))}
            </div>
          );
        })}
      </div>
      {error && <p className="text-xs text-failed">{error}</p>}
    </div>
  );
}

function Box({ tone, title, sub, children }: { tone: "behind" | "failed" | "missing"; title: string; sub: string; children?: ReactNode }) {
  return (
    <div
      className={cx(
        "flex items-center gap-4 rounded-lg border py-2.5 pr-3 pl-4",
        tone === "behind" && "border-raised bg-surface",
        tone === "failed" && "border-failed/25 bg-failed/[0.08]",
        tone === "missing" && "border-dashed border-edge",
      )}
    >
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className={cx("text-sm leading-[18px] font-semibold", tone === "failed" ? "text-failed-soft" : tone === "missing" ? "text-dim" : "text-text")}>
          {title}
        </span>
        {sub && <span className={cx("max-w-[320px] truncate text-[13px] leading-4", tone === "missing" ? "text-subtle" : "text-muted")}>{sub}</span>}
      </div>
      {children}
    </div>
  );
}
