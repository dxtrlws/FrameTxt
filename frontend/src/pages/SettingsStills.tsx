// Settings → TMDB and stills: the TMDB key, which stills are tried first, and the media folder frames are grabbed from.
import { useEffect, useState } from "react";
import { api, ApiError, type Status, type StillSettings } from "../api";
import { Link } from "../router";
import { server } from "../server";
import { MediaForm, TmdbForm } from "../SettingsForms";
import { cx, PageHeader, Spinner, Toggle } from "../ui";
import { Block, ChoiceBox, Dot, Problem, Row, Section, Choices } from "./SettingsParts";

export function StillsSettings({ status, onChanged }: { status: Status | null; onChanged: () => Promise<void> }) {
  // Which stills to use and the media folder change each other ("Video frames" first turns frame grabs on, and back), and
  // a TMDB key turns TMDB stills on.
  const [stillsRev, setStillsRev] = useState(0);
  const [mediaRev, setMediaRev] = useState(0);
  const saved = () => {
    setStillsRev((n) => n + 1);
    void onChanged();
  };
  return (
    <>
      <PageHeader title="TMDB and stills" subtitle="Where the pictures behind the text come from." />
      {status && <UsedForCards status={status} />}
      <Section title="TMDB" note="Episode stills and show details from The Movie Database.">
        <TmdbForm onSaved={saved} />
      </Section>
      <WhichStills
        rev={stillsRev}
        onSaved={() => {
          setMediaRev((n) => n + 1);
          void onChanged();
        }}
      />
      <Section id="media-folder" title="Media folder" note="Lets FrameTxt grab frames from your video files.">
        <MediaForm rev={mediaRev} onSaved={saved} />
      </Section>
    </>
  );
}

/** What FrameTxt uses for new cards, so it's clear whether the AI model is involved. */
function UsedForCards({ status }: { status: Status }) {
  const c = status.capabilities;
  const items: [boolean, string, string][] = [
    [true, c.placement === "ai" ? `Placement by AI model${c.ai_model ? ` (${c.ai_model})` : ""}` : "Placement by built-in rules", "ai#placement"],
    [c.face_detection, c.face_detection ? "Face detection on" : "Face detection off", "title-style"],
    [c.tmdb, c.tmdb ? "TMDB stills" : "No TMDB key", "tmdb"],
    [c.media_folder, c.media_folder ? "Frame grabs" : "No media folder", "tmdb#media-folder"],
  ];
  return (
    <ul aria-label="Used for new cards" className="flex flex-wrap gap-x-6 gap-y-2 px-0.5 text-[13px]">
      {items.map(([on, text, to]) => (
        <li key={to}>
          <Link href={`/settings/${to}`} className={cx("flex items-center gap-2 hover:underline", on ? "text-soft" : "text-muted")}>
            <Dot tone={on ? "bg-approved" : "bg-queued"} />
            {text}
          </Link>
        </li>
      ))}
    </ul>
  );
}

function WhichStills({ onSaved, rev }: { onSaved: () => void; rev: number }) {
  const [st, setSt] = useState<StillSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<StillSettings>("/api/settings/stills").then(
      (r) => {
        setSt(r);
        setError(null);
      },
      () => setError("Couldn't load this setting."),
    );
  }, [rev]);
  const save = async (next: Partial<StillSettings>) => {
    if (!st) return;
    setError(null);
    const now = { ...st, ...next };
    setSt(now); // shown at once, so a quick change of mind counts
    try {
      setSt(await api.put<StillSettings>("/api/settings/stills", { prefer: now.prefer, use_plex: now.use_plex }));
      onSaved();
    } catch (e) {
      setSt(st);
      setError(e instanceof ApiError ? e.message : "Couldn't save.");
    }
  };
  const them = server().label;
  const choices = [
    ["tmdb", "TMDB stills", "Official episode stills. Other apps can't change them. Recommended.", null],
    ["plex", `${them}'s thumbnails`, `Whatever ${them} shows today, which other apps may have changed.`, null],
    [
      "frame",
      "Video frames",
      `Moments picked from the episode's own video file. TMDB and ${them} only when there's no file or no good frame.`,
      !st || st.media_mounted ? null : `Mount your TV folders at ${st.media_root} first (see Media folder below)`,
    ],
  ] as const;
  return (
    <Section id="stills" title="Which stills to use" note={'For new layouts. To fetch new stills for cards you already have, use "Fresh TMDB stills" on a show, or "Fresh TMDB still" on a card.'}>
      {!st ? (
        !error && (
          <Block>
            <Spinner className="text-muted" />
          </Block>
        )
      ) : (
        <>
          <Block className="flex flex-col gap-3 pb-4">
            <span className="text-sm text-soft">Try first</span>
            <Choices label="Try first" className="grid grid-cols-1 gap-2 @xl:grid-cols-3">
              {choices.map(([id, label, sub, whyNot]) => (
                <ChoiceBox key={id} title={label} picked={st.prefer === id} onPick={() => save({ prefer: id })} disabled={!!whyNot && st.prefer !== id}>
                  {whyNot ?? sub}
                </ChoiceBox>
              ))}
            </Choices>
            {!st.tmdb_configured && <span className="text-[13px] text-stale">Add a TMDB key above to use TMDB stills.</span>}
            {st.prefer === "frame" && <span className="text-[13px] text-muted">Frame grabs (Media folder below) stay on while video frames come first.</span>}
          </Block>
          <Row title={`Use ${them}'s current thumbnails`} note="Turn off if other apps have put overlays or their own cards on them.">
            <Toggle label={`Use ${them} thumbnails`} checked={st.use_plex} onChange={(on) => save({ use_plex: on })} />
          </Row>
        </>
      )}
      <Problem text={error} />
    </Section>
  );
}
