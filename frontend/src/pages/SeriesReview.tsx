// Series review: every episode of a show on one page, one row per season, like a contact sheet.
// Look at the whole show at once, compare with what Plex has, and approve or send a season at a time.

import { useCallback, useEffect, useState } from "react";
import { api, ApiError, cardImage, checkFlags, epLabel, flagText, plexImage, type EpisodeRow, type ShowDetailResponse } from "../api";
import { Link, navigate } from "../router";
import { Banner, Button, cx, Spinner } from "../ui";
import { server, sendNote } from "../server";

const BUSY = ["queued", "generating", "applying", "restoring"];
const DOT: Record<string, string> = {
  needs_review: "bg-review",
  stale: "bg-stale",
  taken_over: "bg-stale",
  approved: "bg-approved",
  applied: "bg-approved",
  failed: "bg-failed",
};
const STATUS_TEXT: Record<string, string> = {
  needs_review: "Ready to review",
  get stale() { return `Changed in ${server().label}`; },
  taken_over: "Replaced by another app",
  approved: "Approved",
  get applied() { return `On ${server().label}`; },
  failed: "Failed",
  queued: "Queued",
  generating: "Laying out",
  get applying() { return `Sending to ${server().label}`; },
  restoring: "Restoring",
};

/** Something to look at: a flag worth checking on a card not yet approved, a card changed in Plex, or a failure.
 *  Approving a card counts as having checked it. */
function needsCheck(ep: EpisodeRow): boolean {
  if (ep.status === "stale" || ep.status === "failed") return true;
  return ep.status === "needs_review" && checkFlags(ep.flags).length > 0;
}

function Tile({ ep, width, view }: { ep: EpisodeRow; width: number; view: "new" | "plex" }) {
  const busy = BUSY.includes(ep.status);
  const src =
    view === "new" && ep.card_id && ep.version_id
      ? cardImage(ep.card_id, ep.version_id, width)
      : ep.has_original
        ? `/api/episodes/${ep.id}/original?w=${Math.min(1920, width * 2)}`
        : plexImage(ep.thumb, width, Math.round((width * 9) / 16));
  const flags = checkFlags(ep.flags);
  const done = ep.status === "approved" || ep.status === "applied";
  return (
    <button
      onClick={() => ep.card_id && navigate(`/cards/${ep.card_id}`)}
      disabled={!ep.card_id}
      title={[`${epLabel(ep.season, ep.number)} ${ep.title}`, STATUS_TEXT[ep.status], ...flags.map(flagText)].filter(Boolean).join("\n")}
      className="group flex shrink-0 flex-col gap-1 text-left disabled:cursor-default"
      style={{ width }}
    >
      <div className="relative overflow-hidden rounded">
        {src ? (
          <img src={src} alt="" loading="lazy" className="aspect-video w-full bg-raised object-cover group-hover:outline-2 group-hover:outline-accent" />
        ) : (
          <div className="flex aspect-video w-full items-center justify-center bg-raised text-[10px] text-muted">No picture</div>
        )}
        {busy && (
          <span className="absolute inset-0 flex items-center justify-center bg-ground/55">
            <Spinner />
          </span>
        )}
        <span className={cx("absolute top-1.5 left-1.5 h-2 w-2 rounded-full ring-1 ring-ground/60", DOT[ep.status] ?? "bg-queued")} />
        {flags.length > 0 && !done && (
          <span className="absolute top-1 right-1 rounded bg-stale px-1 font-mono text-[9px] font-semibold text-ground">!</span>
        )}
      </div>
      <span className="w-full truncate font-mono text-[10px] text-muted">
        {epLabel(ep.season, ep.number)} · {ep.title}
      </span>
      {!done && (flags.length > 0 || ep.status === "stale" || ep.status === "failed") && (
        <span className={cx("w-full truncate text-[11px]", ep.status === "failed" ? "text-failed" : "text-stale")}>
          {ep.status === "stale" ? `Changed in ${server().label}` : ep.status === "failed" ? "Layout failed" : flags.map(flagText).join(" · ")}
        </span>
      )}
    </button>
  );
}

export function SeriesReview({ id }: { id: number }) {
  const [data, setData] = useState<ShowDetailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [width, setWidth] = useState(() => Number(localStorage.getItem("frametxt.series.width")) || 220);
  const [view, setView] = useState<"new" | "plex">("new");
  const [flaggedOnly, setFlaggedOnly] = useState(false);

  const load = useCallback(
    () =>
      api
        .get<ShowDetailResponse>(`/api/shows/${id}`)
        .then(setData)
        .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load this show.")),
    [id],
  );
  useEffect(() => {
    load();
  }, [load]);

  const all = data?.seasons.flatMap((s) => s.episodes) ?? [];
  const working = all.some((e) => BUSY.includes(e.status));
  useEffect(() => {
    if (!working) return;
    const t = window.setTimeout(load, 2500);
    return () => window.clearTimeout(t);
  }, [data, working, load]);

  useEffect(() => {
    try {
      localStorage.setItem("frametxt.series.width", String(width));
    } catch {
      /* private mode */
    }
  }, [width]);

  const act = async (key: string, url: string, body: object, confirm: string | null, done: (n: number) => string) => {
    if (confirm && !window.confirm(confirm)) return;
    setBusy(key);
    setNotice(null);
    try {
      const r = await api.post<{ approved?: number; queued?: number }>(url, body);
      setNotice(done(r.approved ?? r.queued ?? 0));
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Something went wrong.");
    }
    setBusy(null);
  };

  if (error) return <div className="px-4 py-5 md:px-8 md:py-8 xl:px-10 xl:py-9"><Banner tone="error" title={error} /></div>;
  if (!data) return <div className="flex items-center gap-3 px-4 py-16 md:px-8 xl:px-10 text-sm text-muted"><Spinner /> Loading…</div>;

  const { show, seasons } = data;
  const count = (eps: EpisodeRow[], ...st: string[]) => eps.filter((e) => st.includes(e.status) && !e.waiting_title).length;
  const kometa = (eps: EpisodeRow[]) => eps.filter((e) => e.kometa_overlay && e.status === "approved").length;
  const sendText = (eps: EpisodeRow[], what: string) =>
    `Send ${count(eps, "approved")} approved cards in ${what} to ${server().label}?${sendNote(true)}` +
    (kometa(eps) ? `\n\n${kometa(eps)} carry Kometa's "Overlay" label; Kometa may replace them.` : "");

  return (
    <div className="flex flex-col gap-6 px-4 py-5 md:px-8 md:py-8 xl:px-10">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-1.5">
          <Link href={`/shows/${show.id}`} className="text-xs text-muted hover:text-text">
            ← {show.title}
          </Link>
          <h1 className="font-display text-[30px] leading-9 font-extrabold tracking-[-0.03em] md:text-[36px] md:leading-10">Series review</h1>
          <span className="text-sm text-muted">
            {count(all, "needs_review", "stale")} to review · {count(all, "approved")} approved · {count(all, "applied")} on {server().label}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            onClick={() =>
              act("approve", `/api/shows/${show.id}/approve`, {}, `Approve every card that's ready to review in ${show.title}?`, (n) => `${n} cards approved.`)
            }
            busy={busy === "approve"}
            disabled={!count(all, "needs_review", "stale") || working}
          >
            Approve whole show
          </Button>
          <Button
            variant="primary"
            onClick={() => act("send", `/api/shows/${show.id}/apply`, {}, sendText(all, show.title), (n) => `${n} cards are being sent to ${server().label}.`)}
            busy={busy === "send"}
            disabled={!count(all, "approved") || working}
          >
            Send {count(all, "approved") || ""} to {server().label}
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-5 rounded-2xl bg-surface px-4 py-3 text-xs text-muted">
        <div className="flex items-center gap-1" role="group" aria-label="Show">
          {(["new", "plex"] as const).map((v) => (
            <button
              key={v}
              onClick={() => setView(v)}
              className={cx("rounded-md px-2.5 py-1.5", view === v ? "bg-text font-semibold text-ground" : "border border-line text-text hover:bg-raised")}
            >
              {v === "new" ? "New cards" : "Original"}
            </button>
          ))}
        </div>
        <label className="hidden items-center gap-2 md:flex">
          Size
          <input type="range" min={140} max={480} step={10} value={width} onChange={(e) => setWidth(Number(e.target.value))} className="w-36 accent-[var(--color-accent)]" />
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={flaggedOnly} onChange={(e) => setFlaggedOnly(e.target.checked)} className="accent-[var(--color-accent)]" />
          Only cards with something to check ({all.filter(needsCheck).length})
        </label>
        <span className="flex items-center gap-3">
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-review" /> to review</span>
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-approved" /> approved / on {server().label}</span>
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-stale" /> changed in {server().label}</span>
        </span>
      </div>

      {notice && <Banner tone="info" title={notice} />}
      {flaggedOnly && !all.some(needsCheck) && (
        <p className="text-sm text-muted">
          Nothing to check. Cards you've approved or sent to {server().label} count as checked.
        </p>
      )}

      {seasons.map(({ season, episodes }) => {
        const shown = episodes.filter((e) => !flaggedOnly || needsCheck(e));
        if (!shown.length) return null;
        const name = season === 0 ? "Specials" : `Season ${season}`;
        return (
          <section key={season} className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-3">
              <span className="label-caps">{name}</span>
              <span className="text-xs text-muted">
                {count(episodes, "approved", "applied")} of {episodes.filter((e) => e.card_id).length} approved
              </span>
              <span className="flex-1" />
              <Button
                variant="ghost"
                onClick={() =>
                  act(`a${season}`, `/api/shows/${show.id}/approve`, { season }, null, (n) => `${n} cards in ${name} approved.`)
                }
                busy={busy === `a${season}`}
                disabled={!count(episodes, "needs_review", "stale") || working}
                className="px-2.5 py-1 text-xs"
              >
                Approve {name.toLowerCase()}
              </Button>
              <Button
                variant="ghost"
                onClick={() =>
                  act(`s${season}`, `/api/shows/${show.id}/apply`, { season }, sendText(episodes, name), (n) => `${n} cards in ${name} are being sent to ${server().label}.`)
                }
                busy={busy === `s${season}`}
                disabled={!count(episodes, "approved") || working}
                className="px-2.5 py-1 text-xs"
              >
                Send {name.toLowerCase()} to {server().label}
              </Button>
            </div>
            <div className="flex flex-wrap gap-3">
              {shown.map((ep) => (
                <Tile key={ep.id} ep={ep} width={width} view={view} />
              ))}
            </div>
          </section>
        );
      })}
    </div>
  );
}
