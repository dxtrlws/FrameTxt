import { useEffect, useState, type ReactNode } from "react";
import type { Status } from "../api";
import { Link, navigate, usePath } from "../router";
import { AiModelList, MediaForm, NewEpisodesForm, PlacementForm, StillsForm, TmdbForm } from "../SettingsForms";
import { cx, PageHeader } from "../ui";
import { Fonts } from "./Fonts";
import { LocalThumbsSettings } from "./SettingsLocalThumbs";
import { PlexSettings } from "./SettingsPlex";
import { SecuritySettings } from "./SettingsSecurity";
import { StorageSettings } from "./SettingsStorage";
import { DefaultTitleStyle } from "./SettingsTitleStyle";

type Props = { status: Status | null; onChanged: () => Promise<void> };

type Section = { slug: string; label: string; title: string; subtitle: string; page: (p: Props) => ReactNode };

const GROUPS: { name: string; sections: Section[] }[] = [
  {
    name: "Connections",
    sections: [
      {
        slug: "plex",
        label: "Plex",
        title: "Plex",
        subtitle: "The server FrameTxt reads episodes from and sends cards to, and which libraries it looks at.",
        page: (p) => <PlexSettings {...p} />,
      },
      {
        slug: "media-servers",
        label: "Other media servers",
        title: "Other media servers",
        subtitle: "Save each card next to the video too, for Jellyfin, Emby or Kodi.",
        page: () => (
          <Card>
            <LocalThumbsSettings />
          </Card>
        ),
      },
      {
        slug: "tmdb",
        label: "TMDB",
        title: "TMDB",
        subtitle: "Episode stills and show details from The Movie Database.",
        page: ({ onChanged }) => (
          <Card>
            <TmdbForm onSaved={onChanged} />
          </Card>
        ),
      },
      {
        slug: "ai",
        label: "AI models",
        title: "AI models",
        subtitle: "Optional. Used for title styles and, if you turn it on, where the text goes.",
        page: () => (
          <>
            <Card label="AI model">
              <p className="text-xs text-muted">
                Used to look at images: it reads the title lettering off a show's poster (Title style) and, if you turn it on
                below, picks where the text goes. A small, cheap vision model is enough. Claude, GPT, Gemini and Ollama vision
                models all work.
              </p>
              <AiModelList />
            </Card>
            <Card label="Where the text goes">
              <PlacementForm />
            </Card>
          </>
        ),
      },
    ],
  },
  {
    name: "Cards",
    sections: [
      {
        slug: "title-style",
        label: "Default title style",
        title: "Default title style",
        subtitle: "What a new show's title style starts with, so there's less to change per show.",
        page: () => <DefaultTitleStyle />,
      },
      {
        slug: "new-episodes",
        label: "New episodes",
        title: "New episodes",
        subtitle: "What happens when Plex adds an episode to a show that has cards.",
        page: () => (
          <Card>
            <NewEpisodesForm />
          </Card>
        ),
      },
      {
        slug: "stills",
        label: "Stills",
        title: "Stills",
        subtitle: "Where the pictures behind the text come from.",
        page: ({ onChanged }) => <StillsPage onChanged={onChanged} />,
      },
      {
        slug: "fonts",
        label: "Fonts and placement",
        title: "Fonts and placement",
        subtitle: "The title fonts FrameTxt can use, and what the built-in layout rules can see.",
        page: ({ status }) => (
          <>
            <Card label="Face detection">
              <div className="flex flex-col gap-1.5 text-sm">
                <span className={status?.capabilities.face_detection ? "text-approved" : "text-stale"}>
                  {status?.capabilities.face_detection ? "✓ Face detection is on" : "Face detection is off: the model file is missing from the image"}
                </span>
                <span className="text-xs text-muted">The layout rules never put text over a face.</span>
              </div>
            </Card>
            <Card label="Fonts">
              <Fonts embedded />
            </Card>
          </>
        ),
      },
    ],
  },
  {
    name: "System",
    sections: [
      {
        slug: "security",
        label: "Sign-in and security",
        title: "Sign-in and security",
        subtitle: "Who can open FrameTxt, and from where.",
        page: () => <SecuritySettings />,
      },
      {
        slug: "storage",
        label: "Storage and stats",
        title: "Storage and stats",
        subtitle: "",
        page: () => <StorageSettings />,
      },
      {
        slug: "about",
        label: "About",
        title: "About",
        subtitle: "",
        page: ({ status }) => (
          <Card>
            <div className="flex flex-col gap-1">
              <span className="text-sm">FrameTxt {status?.version}</span>
              <span className="text-xs text-muted">Designed episode thumbnails for Plex. FrameTxt is not affiliated with Plex Inc.</span>
            </div>
            <div className="flex items-center gap-5 border-t border-line pt-4">
              <TmdbLogo />
              <span className="text-xs text-muted">This product uses the TMDB API but is not endorsed or certified by TMDB.</span>
            </div>
          </Card>
        ),
      },
    ],
  },
];

const ALL = GROUPS.flatMap((g) => g.sections);
/** Old Settings addresses that moved: "Placement and fonts" became "Fonts and placement". */
const MOVED: Record<string, string> = { placement: "fonts" };

/** Still sources and the media folder change each other ("Video frames" first turns frame grabs on, and back). */
function StillsPage({ onChanged }: { onChanged: () => Promise<void> }) {
  const [stillsRev, setStillsRev] = useState(0);
  const [mediaRev, setMediaRev] = useState(0);
  return (
    <>
      <Card label="Still sources">
        <StillsForm rev={stillsRev} onSaved={() => setMediaRev((n) => n + 1)} />
      </Card>
      <Card label="Media folder">
        <MediaForm
          rev={mediaRev}
          onSaved={() => {
            setStillsRev((n) => n + 1);
            void onChanged();
          }}
        />
      </Card>
    </>
  );
}

export function Card({ label, children }: { label?: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-4 rounded-xl border border-line bg-surface p-6">
      {label && <span className="label-caps">{label}</span>}
      {children}
    </section>
  );
}

function TmdbLogo() {
  const [failed, setFailed] = useState(false);
  return (
    <a href="https://www.themoviedb.org" target="_blank" rel="noreferrer" className="shrink-0 text-sm font-semibold text-review">
      {failed ? "The Movie Database (TMDB)" : <img src="/tmdb-logo.svg" alt="The Movie Database (TMDB)" className="h-5 w-auto" onError={() => setFailed(true)} />}
    </a>
  );
}

export function Settings(props: Props) {
  const path = usePath();
  const asked = path.split("/")[2] || "plex";
  const slug = MOVED[asked] ?? asked;
  const section = ALL.find((s) => s.slug === slug) ?? ALL[0];
  useEffect(() => {
    if (MOVED[asked]) navigate(`/settings/${MOVED[asked]}`, true);
  }, [asked]);

  return (
    <div className="flex min-h-screen">
      <nav className="sticky top-0 flex h-screen w-[220px] shrink-0 flex-col gap-7 border-r border-line px-4 pt-9">
        <h1 className="px-2.5 font-display text-[26px] leading-none font-extrabold tracking-[-0.03em]">Settings</h1>
        {GROUPS.map((g) => (
          <div key={g.name} className="flex flex-col gap-1">
            <span className="label-caps px-2.5 pb-1.5">{g.name}</span>
            {g.sections.map((s) => (
              <Link
                key={s.slug}
                href={`/settings/${s.slug}`}
                className={cx(
                  "rounded-lg border-l-2 px-2.5 py-2 text-sm",
                  s === section ? "border-accent bg-raised font-semibold text-text" : "border-transparent text-muted hover:text-text",
                )}
              >
                {s.label}
              </Link>
            ))}
          </div>
        ))}
      </nav>
      <div className="flex min-w-0 max-w-[920px] flex-1 flex-col gap-7 px-10 py-9">
        {section.slug === "storage" ? (
          section.page(props)
        ) : (
          <>
            <PageHeader title={section.title} subtitle={section.subtitle || undefined} />
            {section.page(props)}
          </>
        )}
      </div>
    </div>
  );
}
