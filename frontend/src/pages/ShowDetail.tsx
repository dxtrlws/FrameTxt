import { useEffect, useState } from "react";
import { api, ApiError, epLabel, type ShowDetailResponse } from "../api";
import { Link } from "../router";
import { Banner, cx, Spinner } from "../ui";
import { Pill, Poster, Thumb } from "./Library";

export function ShowDetail({ id }: { id: number }) {
  const [data, setData] = useState<ShowDetailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [season, setSeason] = useState<number | null>(null);

  useEffect(() => {
    setData(null);
    api
      .get<ShowDetailResponse>(`/api/shows/${id}`)
      .then((d) => {
        setData(d);
        setSeason(d.seasons[0]?.season ?? null);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load this show."));
  }, [id]);

  if (error) return <div className="px-10 py-9"><Banner tone="error" title={error} /></div>;
  if (!data)
    return (
      <div className="flex items-center gap-3 px-10 py-16 text-sm text-muted">
        <Spinner /> Loading…
      </div>
    );

  const { show, seasons } = data;
  const current = seasons.find((s) => s.season === season) ?? seasons[0];
  const total = seasons.reduce((n, s) => n + s.episodes.length, 0);
  const waiting = seasons.reduce((n, s) => n + s.episodes.filter((e) => e.waiting_title).length, 0);

  return (
    <div className="flex flex-col gap-7 px-10 py-9">
      <Link href="/" className="self-start text-sm text-muted hover:text-text">
        ← Library
      </Link>
      <div className="flex items-end gap-6">
        <Poster path={show.poster} title={show.title} w={96} h={140} />
        <div className="flex flex-col gap-2.5">
          <h1 className="font-display text-[40px] leading-[42px] font-extrabold tracking-[-0.035em]">{show.title}</h1>
          <p className="text-sm text-muted">
            {[show.year, show.library_title, show.genres.slice(0, 3).join(", ")].filter(Boolean).join(" · ")}
          </p>
          <div className="flex flex-wrap gap-1.5">
            <Pill tone="muted">{total} episodes</Pill>
            {waiting > 0 && <Pill tone="muted">{waiting} waiting for title</Pill>}
            {show.tmdb_id ? <Pill tone="review">TMDB {show.tmdb_id}</Pill> : <Pill tone="stale">No TMDB match yet</Pill>}
          </div>
        </div>
      </div>

      <div className="flex flex-wrap gap-1 border-b border-line">
        {seasons.map((s) => (
          <button
            key={s.season}
            onClick={() => setSeason(s.season)}
            className={cx(
              "-mb-px border-b-2 px-3.5 py-2.5 text-sm",
              current?.season === s.season ? "border-accent font-semibold text-text" : "border-transparent text-muted hover:text-text",
            )}
          >
            {s.season === 0 ? "Specials" : `Season ${s.season}`}
            <span className="ml-1.5 font-mono text-[11px] text-muted">{s.episodes.length}</span>
          </button>
        ))}
      </div>

      <p className="text-xs text-muted">These are the thumbnails Plex has now. FrameTxt's designed versions will show here once layout arrives.</p>

      {current && (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(240px,1fr))] gap-5">
          {current.episodes.map((ep) => (
            <div key={ep.id} className="flex flex-col gap-2">
              <Thumb path={ep.thumb} title={ep.title} dim={ep.waiting_title} w={400} h={225} fluid />
              <div className="flex flex-col gap-0.5">
                <span className="font-mono text-[11px] text-muted">{epLabel(ep.season, ep.number)}</span>
                <span className={cx("truncate text-sm", ep.waiting_title ? "text-muted italic" : "text-text")}>
                  {ep.waiting_title ? `${ep.title || "Untitled"} · waiting for the real title` : ep.title}
                </span>
                {ep.kometa_overlay && <span className="text-[11px] text-stale">Has a Kometa overlay label</span>}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
