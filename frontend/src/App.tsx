import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, SIGNED_OUT_EVENT, type AuthStatus, type Status } from "./api";
import { EditorPage } from "./pages/CardEditor";
import { useWideEditor } from "./pages/CardShell";
import { Activity } from "./pages/Activity";
import { MatchArtist } from "./pages/MatchArtist";
import { Library } from "./pages/Library";
import { ReviewPage } from "./pages/Review";
import { Settings, SettingsNav } from "./pages/Settings";
import { Setup } from "./pages/Setup";
import { SignIn } from "./pages/SignIn";
import { ShowDetail } from "./pages/ShowDetail";
import { navigate, usePath, useSearch } from "./router";
import { QuickSearch } from "./QuickSearch";
import { Banner, Button, cx, Spinner, useMedia } from "./ui";
import { setServer } from "./server";
import { setDisplay } from "./time";
import { Sidebar, TabBar } from "./Sidebar";
import { WhatsNewPopup } from "./WhatsNew";

export function App() {
  const path = usePath();
  const [status, setStatus] = useState<Status | null>(null);
  const [authState, setAuthState] = useState<AuthStatus | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const signedIn = !!authState?.signed_in;
  const roomForList = useMedia("(min-width: 1024px)");
  const wideEditor = useWideEditor();

  const checkAuth = useCallback(async () => {
    try {
      const a = await api.get<AuthStatus>("/api/auth/status");
      setAuthState(a);
      setLoadError(null);
      if (!a.signed_in) setStatus(null);
    } catch (e) {
      setLoadError(e instanceof ApiError ? e.message : "Can't reach FrameTxt.");
    }
  }, []);

  useEffect(() => {
    checkAuth();
    const out = () => {
      setAuthState((a) => (a ? { ...a, signed_in: false } : a));
      void checkAuth(); // the provider may have been connected, or changed, since the page opened
    };
    window.addEventListener(SIGNED_OUT_EVENT, out);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, out);
  }, [checkAuth]);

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
    if (signedIn) refresh();
  }, [signedIn, refresh]);

  // Poll quickly while a sync runs (progress bar), slowly otherwise (scheduled syncs).
  const running =
    status?.sync?.status === "running" ||
    status?.sync?.status === "queued" ||
    !!status?.aura?.progress ||
    (!!status && !status.queue.paused && status.queue.running + status.queue.queued > 0);
  useEffect(() => {
    window.clearTimeout(timer.current);
    if (!signedIn) return;
    timer.current = window.setTimeout(refresh, running ? 2500 : 30000);
    return () => window.clearTimeout(timer.current);
  }, [status, running, refresh, signedIn]);

  // What went wrong at the sign-in provider, or going there, is for the sign-in page; someone who's in anyway doesn't need it.
  const search = useSearch();
  useEffect(() => {
    if (signedIn && search.has("sign-in")) navigate(path, true);
  }, [signedIn, search, path]);

  // Fonts, About and Logs moved into Settings, and Series review into the show's page; old links still work.
  useEffect(() => {
    const series = path.match(/^\/shows\/\d+(?=\/series)/);
    if (series) navigate(series[0] + window.location.search, true);
    if (path.startsWith("/fonts")) navigate("/settings/title-style/fonts", true);
    else if (path.startsWith("/about")) navigate("/settings/about", true);
    else if (path.startsWith("/logs")) navigate("/settings/health/logs" + window.location.search, true);
  }, [path]);

  // First run: send people to setup until a server and at least one library are chosen.
  useEffect(() => {
    if (status && !status.setup_complete && path !== "/setup") navigate("/setup", true);
  }, [status, path]);

  if (authState?.setup_needed) {
    return <Setup status={null} onChanged={refresh} accountOnly onAccountMade={checkAuth} />;
  }
  if (authState && !authState.signed_in) return <SignIn provider={authState.provider} onSignedIn={checkAuth} />;

  if (!status) {
    return (
      <div className="flex h-full items-center justify-center p-10">
        {loadError ? (
          <div className="w-[520px] max-w-full">
            <Banner tone="error" title="FrameTxt isn't answering" action={<Button onClick={authState ? refresh : checkAuth}>Retry</Button>}>
              {loadError}
            </Banner>
          </div>
        ) : (
          <Spinner className="text-muted" />
        )}
      </div>
    );
  }

  setServer(status); // wording for every page below ("Send to Jellyfin")
  setDisplay(status); // how every page below shows dates and times (Settings → Appearance)
  if (path === "/setup") return <Setup status={status} onChanged={refresh} />;

  const showMatch = path.match(/^\/shows\/(\d+)/);
  const cardMatch = path.match(/^\/cards\/(\d+)/);
  let page;
  const matchMatch = path.match(/^\/shows\/(\d+)\/match/);
  if (matchMatch) page = <MatchArtist id={Number(matchMatch[1])} />;
  else if (showMatch) page = <ShowDetail key={showMatch[1]} id={Number(showMatch[1])} status={status} onChanged={refresh} />;
  else if (cardMatch) page = <EditorPage key="editor" cardId={Number(cardMatch[1])} />;
  else if (path.startsWith("/review")) page = <ReviewPage onChanged={refresh} />;
  else if (path.startsWith("/history")) page = <Activity at="/history" onChanged={refresh} />;
  else if (path.startsWith("/queue")) page = <Activity at="/queue" onChanged={refresh} />;
  else if (path.startsWith("/settings")) page = <Settings status={status} onChanged={refresh} />;
  else page = <Library status={status} onSync={refresh} />;

  // One card, in the editor or Review, has the whole window: no sidebar on a desktop, no tabs on a phone.
  const oneCard = !!cardMatch || (path.startsWith("/review") && search.has("show") && search.has("card"));

  // Desktop: the sidebar, or in Settings its list of pages. Tablet: a rail of icons. Phone: tabs along the bottom
  // (the page leaves room for them).
  return (
    <div className="flex min-h-full">
      {oneCard && wideEditor ? null : path.startsWith("/settings") && roomForList ? <SettingsNav status={status} /> : <Sidebar path={path} status={status} />}
      <main className={cx("min-w-0 flex-1", !oneCard && "pb-[calc(var(--tabbar,61px)+24px+env(safe-area-inset-bottom))] md:pb-0")}>{page}</main>
      {!oneCard && <TabBar path={path} status={status} />}
      <QuickSearch status={status} onChanged={refresh} />
      <WhatsNewPopup />
    </div>
  );
}
