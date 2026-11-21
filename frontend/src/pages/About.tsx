import { useState } from "react";
import type { Status } from "../api";
import { Logo, PageHeader } from "../ui";

/** TMDB asks every app that uses its API to show its logo and this notice. */
export const TMDB_NOTICE = "This product uses the TMDB API but is not endorsed or certified by TMDB.";

function TmdbLogo() {
  // The Docker build downloads TMDB's logo to static/tmdb-logo.svg; if that failed (or in development), a text badge shows.
  const [missing, setMissing] = useState(false);
  if (missing) {
    return (
      <span className="rounded-md px-3 py-1.5 font-display text-lg font-extrabold tracking-wide" style={{ background: "#0d253f", color: "#90cea1" }}>
        TMDB
      </span>
    );
  }
  return <img src="/tmdb-logo.svg" alt="The Movie Database (TMDB)" className="h-7 w-auto" onError={() => setMissing(true)} />;
}

export function About({ status }: { status: Status | null }) {
  return (
    <div className="flex max-w-[760px] flex-col gap-8 px-10 py-9">
      <PageHeader title="About" />
      <div className="flex flex-col gap-3">
        <Logo size={24} />
        <p className="text-sm leading-6 text-muted">
          FrameTxt puts the episode title on a real still of each episode and sends it to Plex as the episode thumbnail, after you approve
          it. The original thumbnail is always backed up and can be put back.
        </p>
        <span className="font-mono text-xs text-muted">Version {status?.version ?? "?"}</span>
      </div>

      <div className="flex flex-col gap-3 rounded-xl border border-line bg-surface p-5">
        <span className="label-caps">Episode stills</span>
        <a href="https://www.themoviedb.org" target="_blank" rel="noreferrer" className="self-start">
          <TmdbLogo />
        </a>
        <p className="text-sm text-text">{TMDB_NOTICE}</p>
      </div>

      <div className="flex flex-col gap-2 text-sm text-muted">
        <span className="label-caps">Fonts</span>
        <p>The bundled title fonts are open-licence fonts from Google Fonts (SIL Open Font License).</p>
      </div>
    </div>
  );
}
