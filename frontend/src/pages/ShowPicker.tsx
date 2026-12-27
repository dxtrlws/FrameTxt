import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, byHandText, fmt } from "../api";
import { Button, cx, Dialog } from "../ui";
import { server } from "../server";

/** What each action would do to the ticked shows (POST /api/shows/bulk/count). */
export type BulkCount = {
  shows: { id: number; title: string; episodes: number; layout: number; redo: number; ai: boolean; skipped: boolean }[];
  layout: number;
  redo: number;
  ai_layout: number;
  ai_redo: number;
  /** Cards changed by hand that "Lay out again" replaces. */
  by_hand: number;
  episodes: number;
  skipped: number;
  cards: number;
  approve: number;
  send: number;
  restore: number;
  /** Waiting for a pick: Restore leaves the artist's card there. */
  restore_kept: number;
};

type Action = "layout" | "redo" | "approve" | "send" | "restore" | "skip" | "unskip";

const plural = (n: number, one: string, many = `${one}s`) => `${fmt(n)} ${n === 1 ? one : many}`;

/** The shows ticked in Library: shift-click ticks a run, in the order shown. */
export function usePicks(order: number[]) {
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const last = useRef<number | null>(null);
  const pick = useCallback(
    (id: number, range: boolean) => {
      setPicked((p) => {
        const next = new Set(p);
        if (range && last.current != null && order.includes(last.current)) {
          const a = order.indexOf(last.current);
          const b = order.indexOf(id);
          for (const x of order.slice(Math.min(a, b), Math.max(a, b) + 1)) next.add(x);
        } else if (p.has(id)) next.delete(id);
        else next.add(id);
        return next;
      });
      last.current = id;
    },
    [order],
  );
  const pickAll = useCallback(() => {
    setPicked((p) => (order.length > 0 && order.every((id) => p.has(id)) ? new Set() : new Set(order)));
  }, [order]);
  const clear = useCallback(() => setPicked(new Set()), []);
  return { picked, pick, pickAll, clear };
}

/** The bar along the bottom while shows are ticked: counts, the actions, and a window that says what an action
 *  will do (AI requests included) before it does it. */
export function ShowPickBar({ picked, onClear, onDone }: { picked: Set<number>; onClear: () => void; onDone: (message: string) => void }) {
  const [count, setCount] = useState<BulkCount | null>(null);
  const [ask, setAsk] = useState<Action | null>(null);
  const [menu, setMenu] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ids = [...picked];
  const key = ids.join(",");

  useEffect(() => {
    if (!key) {
      setCount(null);
      return;
    }
    let live = true;
    const t = setTimeout(() => {
      api
        .post<BulkCount>("/api/shows/bulk/count", { show_ids: key.split(",").map(Number) })
        .then((c) => live && setCount(c))
        .catch(() => live && setCount(null));
    }, 150);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [key]);

  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(false);
    window.addEventListener("click", close);
    return () => window.removeEventListener("click", close);
  }, [menu]);

  if (!picked.size) return null;

  const run = async (action: Action) => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.post<{ queued?: number; approved?: number; cancelled?: number }>("/api/shows/bulk", { show_ids: ids, action });
      const shows = plural(ids.length, "show");
      const msg: Record<Action, string> = {
        layout: `${plural(r.queued ?? 0, "card")} queued for ${shows}. They wait in Review.`,
        redo: `${plural(r.queued ?? 0, "card")} queued to lay out again for ${shows}. They wait in Review.`,
        approve: `${plural(r.approved ?? 0, "card")} approved.`,
        send: `Sending ${plural(r.queued ?? 0, "card")} to ${server().label}.`,
        restore: `Putting the originals back for ${plural(r.queued ?? 0, "episode")} in ${server().label}.`,
        skip: `${shows} skipped.${r.cancelled ? ` ${plural(r.cancelled, "waiting layout")} cancelled.` : ""}`,
        unskip: `${shows} not skipped any more.`,
      };
      setAsk(null);
      onClear();
      onDone(msg[action]);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That didn't work. Try again.");
    }
    setBusy(false);
  };

  const c = count;
  const allSkipped = !!c && c.skipped === c.shows.length;
  return (
    <>
      <div className="sticky bottom-[calc(var(--tabbar,60px)+env(safe-area-inset-bottom)+16px)] z-30 flex justify-center md:bottom-6">
        <div role="status" className="flex max-w-full flex-wrap items-center justify-center gap-x-4 gap-y-2 rounded-2xl bg-raised py-2 pr-2 pl-5 shadow-[0_16px_40px_rgba(0,0,0,0.45)]">
          <span className="flex flex-col leading-tight">
            <span className="text-sm font-semibold whitespace-nowrap">{plural(picked.size, "show")}</span>
            {c && (
              <span className="text-xs whitespace-nowrap text-muted">
                {plural(c.episodes, "episode")} · {fmt(c.cards)} laid out
              </span>
            )}
          </span>
          <div className="flex flex-wrap items-center gap-1.5">
            <Button variant="primary" className="px-4 py-2" disabled={!c || c.layout === 0} onClick={() => setAsk("layout")}>
              Lay out {c && c.layout > 0 ? fmt(c.layout) : ""}
            </Button>
            <Button className="px-4 py-2" disabled={!c || c.approve === 0 || busy} busy={busy && ask === null} onClick={() => run("approve")}>
              Approve {c && c.approve > 0 ? fmt(c.approve) : ""}
            </Button>
            <Button className="px-4 py-2" disabled={!c || c.send === 0} onClick={() => setAsk("send")}>
              Send {c && c.send > 0 ? fmt(c.send) : ""} to {server().label}
            </Button>
            <div className="relative">
              <Button
                className="px-4 py-2"
                disabled={!c}
                aria-expanded={menu}
                aria-haspopup="menu"
                onClick={(e) => {
                  e.stopPropagation();
                  setMenu((m) => !m);
                }}
              >
                More
              </Button>
              {menu && c && (
                <div role="menu" className="absolute right-0 bottom-full mb-2 flex w-72 flex-col rounded-xl border border-line bg-raised p-1.5 shadow-[0_16px_40px_rgba(0,0,0,0.45)]">
                  <MenuItem title="Lay out again" note={c.redo ? `Every episode: ${plural(c.redo, "card")}` : "Nothing to lay out"} disabled={!c.redo} onClick={() => setAsk("redo")} />
                  <MenuItem
                    title={allSkipped ? "Stop skipping these shows" : "Skip these shows"}
                    note={allSkipped ? "New episodes get cards again" : "Left out of layouts; cards already made stay"}
                    onClick={() => (allSkipped ? run("unskip") : setAsk("skip"))}
                  />
                  <div className="my-1 h-px bg-line" />
                  <MenuItem
                    title={`Put ${server().label}'s pictures back`}
                    note={c.restore ? `Restores ${plural(c.restore, "original")}` : "None of these cards were sent"}
                    disabled={!c.restore}
                    danger
                    onClick={() => setAsk("restore")}
                  />
                </div>
              )}
            </div>
            <Button variant="ghost" className="px-3.5 py-2" onClick={onClear} disabled={busy}>
              Clear
            </Button>
          </div>
        </div>
      </div>
      {ask && c && <Confirm action={ask} count={c} busy={busy} error={error} onClose={() => !busy && (setAsk(null), setError(null))} onGo={() => run(ask)} />}
    </>
  );
}

function MenuItem({ title, note, disabled, danger, onClick }: { title: string; note: string; disabled?: boolean; danger?: boolean; onClick: () => void }) {
  return (
    <button role="menuitem" disabled={disabled} onClick={onClick} className="flex flex-col items-start gap-0.5 rounded-lg px-3 py-2 text-left hover:bg-hover disabled:opacity-45 disabled:hover:bg-transparent">
      <span className={cx("text-[13px] font-semibold", danger ? "text-failed" : "text-text")}>{title}</span>
      <span className="text-xs text-muted">{note}</span>
    </button>
  );
}

function Confirm({ action, count: c, busy, error, onClose, onGo }: { action: Action; count: BulkCount; busy: boolean; error: string | null; onClose: () => void; onGo: () => void }) {
  const n = plural(c.shows.length, "show");
  const label = server().label;
  const redo = action === "redo";
  const layout = action === "layout" || redo;
  const per = (s: BulkCount["shows"][number]) => (redo ? s.redo : s.layout);
  const ai = redo ? c.ai_redo : c.ai_layout;
  const aiShows = c.shows.filter((s) => s.ai && per(s) > 0);
  const title = {
    layout: `Lay out ${n}?`,
    redo: `Lay out ${n} again?`,
    send: `Send ${plural(c.send, "card")} to ${label}?`,
    restore: `Put back ${plural(c.restore, "original picture")}?`,
    skip: `Skip ${n}?`,
    approve: "",
    unskip: "",
  }[action];
  const go = {
    layout: `Lay out ${fmt(c.layout)}`,
    redo: `Lay out ${fmt(c.redo)} again`,
    send: `Send ${fmt(c.send)}`,
    restore: `Put back ${fmt(c.restore)}`,
    skip: `Skip ${n}`,
    approve: "",
    unskip: "",
  }[action];
  const rows = layout ? c.shows.filter((s) => per(s) > 0) : c.shows;
  return (
    <Dialog
      title={title}
      onClose={onClose}
      busy={busy}
      buttons={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button
            variant={action === "restore" ? "secondary" : "primary"}
            onClick={onGo}
            busy={busy}
            className={action === "restore" ? "bg-failed! font-bold text-ground! hover:brightness-110" : undefined}
          >
            {go}
          </Button>
        </>
      }
    >
      {layout && (
        <ul className="flex max-h-56 flex-col gap-1.5 overflow-y-auto text-sm">
          {rows.map((s) => (
            <li key={s.id} className="flex justify-between gap-4">
              <span className="truncate">{s.title}</span>
              <span className="shrink-0 text-muted">{plural(per(s), "episode")}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-col gap-1.5 rounded-xl bg-ground/70 p-4 text-sm leading-[21px]">
        {layout && <span>{plural(redo ? c.redo : c.layout, "card")}. They wait in Review.</span>}
        {layout && ai > 0 && (
          <span className="text-stale">
            {aiShows.length === 1 ? aiShows[0].title : plural(aiShows.length, "show")} {aiShows.length === 1 ? "uses" : "use"} AI placement:{" "}
            {plural(ai, "AI request")}.
          </span>
        )}
        {redo && c.by_hand > 0 && <span className="text-stale">{byHandText(c.by_hand)}</span>}
        {action === "layout" && <span className="text-subtle">Skipped shows and seasons, and episodes that already have a card, are left alone.</span>}
        {redo && <span className="text-subtle">Hand edits to the title style are kept. Skipped shows and seasons are left alone.</span>}
        {action === "send" && <span>Only approved cards are sent. Cards still waiting for review stay here.</span>}
        {action === "restore" && <span>The pictures {label} had before FrameTxt go back. The cards stay approved, so you can send them again.</span>}
        {action === "restore" && c.restore_kept > 0 && (
          <span className="text-subtle">
            {plural(c.restore_kept, "episode")} waiting for you to pick a card {c.restore_kept === 1 ? "keeps" : "keep"} the artist's.
          </span>
        )}
        {action === "skip" && <span>New episodes of these shows won't get cards, and they're left out of Lay out all. Cards already made, in {label} too, stay as they are.</span>}
      </div>
      {error && <p className="text-sm text-failed">{error}</p>}
    </Dialog>
  );
}
