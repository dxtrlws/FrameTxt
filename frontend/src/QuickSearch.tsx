// Quick search (Ctrl+K, ⌘K, or a Search button): finds shows, pages, settings and things to do from anywhere.
// What it starts always asks first when it changes something: a show's actions run on the show's page (`?do=` in
// pages/ShowDetail.tsx), which knows what can be approved, sent or laid out right now.
import { Autocomplete } from "@base-ui/react/autocomplete";
import { Activity, Clapperboard, CornerDownLeft, History, LayoutGrid, RefreshCw, Search, Send, Settings2, Sparkles, SquareCheck, Type, type LucideIcon } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { aiCostText, api, ApiError, fmt, type NewEpisodesSummary, type ShowRow, type ShowsResponse, type Status } from "./api";
import { DialogContent, DialogRoot, DialogTitle } from "./components/ui/dialog";
import { confirm } from "./confirm";
import { Poster } from "./pages/Library";
import { sendAllReady } from "./pages/ReadyToSend";
import { SETTINGS } from "./pages/Settings";
import { leaveTo, NAVIGATE_EVENT } from "./router";
import { server } from "./server";
import { say } from "./say";
import { isSearchKey, OPEN_SEARCH_EVENT } from "./search";
import { windowOpen } from "./ui";

type Found = { id: string; label: string; note?: string; icon?: LucideIcon; poster?: ShowRow; run: () => void };
type Group = { value: string; items: Found[] };

const PAGES: { label: string; href: string; icon: LucideIcon; also?: string }[] = [
  { label: "Library", href: "/", icon: LayoutGrid, also: "shows home" },
  { label: "Review", href: "/review", icon: SquareCheck, also: "approve waiting" },
  { label: "Activity", href: "/queue", icon: Activity, also: "queue now failed running waiting" },
  { label: "History", href: "/history", icon: History, also: "activity log" },
  { label: "Settings", href: "/settings", icon: Settings2 },
];
const SHOWS = 6;

/** Every word typed is in the text, whatever the accents or capitals. */
function has(text: string, typed: string) {
  const plain = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f’']/g, "").toLowerCase();
  const t = plain(text);
  return plain(typed).split(/\s+/).every((w) => t.includes(w));
}

export function QuickSearch({ status, onChanged }: { status: Status; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  useEffect(() => {
    const show = () => !windowOpen() && setOpen(true);
    const onKey = (e: KeyboardEvent) => {
      if (isSearchKey(e)) {
        e.preventDefault(); // Firefox and Chrome go to their own search with it
        show();
      }
    };
    window.addEventListener(OPEN_SEARCH_EVENT, show);
    window.addEventListener("keydown", onKey);
    window.addEventListener("popstate", close);
    window.addEventListener(NAVIGATE_EVENT, close);
    return () => {
      window.removeEventListener(OPEN_SEARCH_EVENT, show);
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("popstate", close);
      window.removeEventListener(NAVIGATE_EVENT, close);
    };
  }, [close]);
  return (
    <DialogRoot open={open} onOpenChange={setOpen}>
      {open && <Palette status={status} onClose={close} onChanged={onChanged} />}
    </DialogRoot>
  );
}

function Palette({ status: now, onClose, onChanged }: { status: Status; onClose: () => void; onChanged: () => void }) {
  const [status] = useState(now); // as it was when this opened: a list drawn again would move the highlight
  const [typed, setTyped] = useState("");
  const [shows, setShows] = useState<ShowRow[] | null>(null);
  useEffect(() => {
    let live = true;
    api
      .get<ShowsResponse>("/api/shows")
      .then((d) => live && setShows(d.shows))
      .catch(() => live && setShows([])); // pages and settings can still be found
    return () => {
      live = false;
    };
  }, []);

  const groups = useMemo<Group[]>(() => {
    const q = typed.trim();
    const go = (to: string) => () => {
      onClose();
      // An action on the show you're on adds no step to Back.
      void leaveTo(to, to.startsWith(`${window.location.pathname}?do=`));
    };
    const act = (run: () => Promise<string | null>) => async () => {
      onClose();
      try {
        const done = await run();
        if (done) say(done);
      } catch (e) {
        say(e instanceof ApiError ? e.message : "That didn't work. Try again.", true);
      }
      onChanged();
    };
    const label = server().label;
    const rank = (s: ShowRow) => (s.title.toLowerCase().startsWith(q.toLowerCase()) ? 0 : 1);
    const review = (s: ShowRow) => (s.status_counts.needs_review ?? 0) + (s.status_counts.stale ?? 0);
    const waits = (s: ShowRow) => (review(s) ? `${fmt(review(s))} to review` : s.skipped ? "Skipped" : (s.library_title ?? ""));
    const match = q ? (shows ?? []).filter((s) => has(`${s.title} ${s.year ?? ""}`, q)).sort((a, b) => rank(a) - rank(b)) : [];

    const everywhere: Found[] = [
      { id: "sync", label: `Sync with ${label}`, note: "Starts now", icon: RefreshCw, run: act(async () => (await api.post("/api/sync"), `Syncing with ${label}.`)) },
    ];
    if (status.ready_to_send > 0)
      everywhere.push({
        id: "send",
        label: `Send all approved cards to ${label}`,
        note: `${fmt(status.ready_to_send)} · asks first`,
        icon: Send,
        run: act(sendAllReady),
      });
    if (status.new_episodes.episodes > 0)
      everywhere.push({
        id: "new",
        label: "Lay out new episodes",
        note: `${fmt(status.new_episodes.episodes)} · asks first`,
        icon: Sparkles,
        run: act(async () => {
          const n = await api.get<NewEpisodesSummary>("/api/new-episodes");
          if (!n.episodes) return "No new episodes are waiting.";
          const eps = `${fmt(n.episodes)} new ${n.episodes === 1 ? "episode" : "episodes"}`;
          if (!(await confirm({ title: `Lay out ${eps}?`, text: "The cards wait in Review.", cost: aiCostText(n.ai_requests, null), action: `Lay out ${fmt(n.episodes)}` }))) return null;
          const r = await api.post<{ queued: number }>("/api/new-episodes/layout");
          return `${fmt(r.queued)} ${r.queued === 1 ? "layout" : "layouts"} queued. The cards wait in Review.`;
        }),
      });
    // What can be done with the show that fits best
    const best = match[0];
    const forShow: Found[] = [];
    if (best) {
      const on = (what: string) => go(`/shows/${best.id}?do=${what}`);
      const n = review(best);
      // With artists' cards about, some of these may be a pick between two cards, so no number is promised.
      const cards = best.coverage ? "cards" : `${fmt(n)} ${n === 1 ? "card" : "cards"}`;
      if (n) forShow.push({ id: "approve", label: `Approve ${cards} in ${best.title}`, note: "Asks first", icon: SquareCheck, run: on("approve") });
      if (best.status_counts.approved) forShow.push({ id: "send-show", label: `Send approved cards in ${best.title}`, note: "Asks first", icon: Send, run: on("send") });
      if (!best.skipped && (best.status_counts.none ?? 0) + (best.status_counts.failed ?? 0) > 0)
        forShow.push({ id: "layout", label: `Lay out ${best.title}`, note: "Asks first", icon: Clapperboard, run: on("layout") });
      forShow.push({ id: "style", label: `Title style for ${best.title}`, note: "Show", icon: Type, run: on("style") });
    }

    const settings = SETTINGS.flatMap((s) => [
      ...(has(`${s.label} ${s.group}`, q) ? [{ id: s.slug, label: s.label, note: "Settings", icon: s.icon, run: go(`/settings/${s.slug}`) }] : []),
      ...(q.length > 1 ? s.find.filter((f) => f.label !== s.label && has(f.label, q)).map((f) => ({ id: `${s.slug} ${f.label}`, label: f.label, note: s.label, icon: s.icon, run: go(f.href) })) : []),
    ]);
    return [
      { value: "Shows", items: match.slice(0, SHOWS).map((s) => ({ id: `show ${s.id}`, label: s.title, note: waits(s), poster: s, run: go(`/shows/${s.id}`) })) },
      { value: "Pages", items: PAGES.filter((p) => has(`${p.label} ${p.also ?? ""}`, q)).map((p) => ({ id: p.href, label: p.label, icon: p.icon, run: go(p.href) })) },
      { value: "Actions", items: [...forShow, ...everywhere.filter((a) => has(a.label, q))] },
      { value: "Settings", items: q ? settings.slice(0, 7) : [] },
    ].filter((g) => g.items.length);
  }, [typed, shows, status, onClose, onChanged]);

  return (
    <DialogContent
      data-quick-search=""
      className="mb-auto w-[640px] gap-0 overflow-hidden p-0 sm:mt-[8vh]"
    >
      <DialogTitle className="sr-only">Quick search</DialogTitle>
      <Autocomplete.Root
        inline
        open
        items={groups}
        filter={null}
        value={typed}
        onValueChange={(v, e) => e.reason !== "item-press" && setTyped(v)}
        itemToStringValue={(f: Found) => f.label}
        autoHighlight="always"
        keepHighlight
      >
        <div className="flex h-14 shrink-0 items-center gap-3 border-b border-line px-5">
          <Search className="size-[18px] text-muted" aria-hidden />
          <Autocomplete.Input autoFocus aria-label="Search shows, settings and actions" placeholder="Search shows, settings and actions" className="min-w-0 flex-1 bg-transparent text-base text-text outline-none placeholder:text-subtle" />
          <button type="button" onClick={onClose} aria-label="Close" className="rounded border border-edge bg-raised px-1.5 font-mono text-[11px] leading-[18px] text-muted hover:text-text">
            esc
          </button>
        </div>
        <Autocomplete.Empty className="px-5 py-8 text-sm text-muted empty:hidden">{shows ? "Nothing found. Try another word." : "Looking…"}</Autocomplete.Empty>
        <Autocomplete.List className="max-h-[calc(60dvh/var(--view-zoom))] scroll-py-2 overflow-y-auto p-2 data-empty:p-0">
          {(g: Group) => (
            <Autocomplete.Group key={g.value} items={g.items} className="pb-1.5">
              <Autocomplete.GroupLabel className="px-3 pt-2 pb-1.5 text-[13px] text-muted">{g.value}</Autocomplete.GroupLabel>
              <Autocomplete.Collection>
                {(f: Found) => (
                  <Autocomplete.Item key={f.id} value={f} onClick={f.run} className="group flex min-h-11 cursor-default items-center gap-3 rounded-lg px-3 py-1 text-[15px] outline-none select-none data-highlighted:bg-hover">
                    <span className="flex w-7 shrink-0 justify-center">
                      {f.poster ? <Poster path={f.poster.poster} title={f.label} w={28} h={40} /> : f.icon && <f.icon className="size-4 text-muted" aria-hidden />}
                    </span>
                    <span className="min-w-0 flex-1 truncate font-medium">{f.label}</span>
                    {f.note && <span className="max-w-[45%] shrink-0 truncate text-[13px] text-muted">{f.note}</span>}
                    <span className="hidden rounded border border-edge bg-raised p-1 group-data-highlighted:block max-md:group-data-highlighted:hidden" aria-hidden>
                      <CornerDownLeft className="size-3" />
                    </span>
                  </Autocomplete.Item>
                )}
              </Autocomplete.Collection>
            </Autocomplete.Group>
          )}
        </Autocomplete.List>
      </Autocomplete.Root>
    </DialogContent>
  );
}
