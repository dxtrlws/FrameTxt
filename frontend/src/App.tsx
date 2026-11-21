import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type Status } from "./api";
import { About } from "./pages/About";
import { EditorPage } from "./pages/CardEditor";
import { Fonts } from "./pages/Fonts";
import { History } from "./pages/History";
import { Library } from "./pages/Library";
import { Queue } from "./pages/Queue";
import { ReviewPage } from "./pages/Review";
import { SeriesReview } from "./pages/SeriesReview";
import { Settings } from "./pages/Settings";
import { Setup } from "./pages/Setup";
import { ShowDetail } from "./pages/ShowDetail";
import { navigate, usePath } from "./router";
import { Banner, Button, Spinner } from "./ui";
import { Sidebar } from "./Sidebar";

export function App() {
  const path = usePath();
  const [status, setStatus] = useState<Status | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);

  const refresh = useCallback(async () => {
    try {
      const s = await api.get<Status>("/api/status");
      setStatus(s);
      setLoadError(null);
    } catch (e) {
      setLoadError(e instanceof ApiError ? e.message : "Can't reach FrameTxt.");
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Poll quickly while a sync runs (progress bar), slowly otherwise (scheduled syncs).
  const running =
    status?.sync?.status === "running" ||
    status?.sync?.status === "queued" ||
    (!!status && !status.queue.paused && status.queue.running + status.queue.queued > 0);
  useEffect(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(refresh, running ? 2500 : 30000);
    return () => window.clearTimeout(timer.current);
  }, [status, running, refresh]);

  // First run: send people to setup until a server and at least one library are chosen.
  useEffect(() => {
    if (status && !status.setup_complete && path !== "/setup") navigate("/setup", true);
  }, [status, path]);

  if (!status) {
    return (
      <div className="flex h-full items-center justify-center p-10">
        {loadError ? (
          <div className="w-[520px]">
            <Banner tone="error" title="FrameTxt isn't answering" action={<Button onClick={refresh}>Retry</Button>}>
              {loadError}
            </Banner>
          </div>
        ) : (
          <Spinner className="text-muted" />
        )}
      </div>
    );
  }

  if (path === "/setup") return <Setup status={status} onChanged={refresh} />;

  const showMatch = path.match(/^\/shows\/(\d+)/);
  const cardMatch = path.match(/^\/cards\/(\d+)/);
  let page;
  const seriesMatch = path.match(/^\/shows\/(\d+)\/series/);
  if (seriesMatch) page = <SeriesReview id={Number(seriesMatch[1])} />;
  else if (showMatch) page = <ShowDetail id={Number(showMatch[1])} status={status} />;
  else if (path.startsWith("/about")) page = <About status={status} />;
  else if (path.startsWith("/fonts")) page = <Fonts />;
  else if (cardMatch) page = <EditorPage key="editor" cardId={Number(cardMatch[1])} />;
  else if (path.startsWith("/review")) page = <ReviewPage onChanged={refresh} />;
  else if (path.startsWith("/history")) page = <History />;
  else if (path.startsWith("/queue")) page = <Queue onChanged={refresh} />;
  else if (path.startsWith("/settings")) page = <Settings status={status} onChanged={refresh} />;
  else page = <Library status={status} onSync={refresh} />;

  return (
    <div className="flex min-h-full">
      <Sidebar path={path} status={status} />
      <main className="min-w-0 flex-1">{page}</main>
    </div>
  );
}
