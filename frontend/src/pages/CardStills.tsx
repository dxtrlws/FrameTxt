// The stills this episode has, the one on the card marked, and where to get more.

import { Camera, Clapperboard, Download, Ellipsis, Images, Plus, RefreshCw, Sparkles, Upload, X } from "lucide-react";
import { useRef } from "react";
import type { CardDetail } from "../api";
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "../components/ui/menu";
import { server } from "../server";
import { Button, cx, Spinner } from "../ui";

type Props = {
  stills: CardDetail["stills"];
  inUse: number | null;
  savedStill: number | null;
  disabled: boolean;
  busy: string | null;
  /** In the panel along the bottom: rows of stills. Under the card they take the room that's left: one row that scrolls
   * sideways, or in a tall window bigger ones in rows. */
  wrap: boolean;
  onPick: (id: number) => void;
  onDelete: (id: number) => void;
  onFresh: () => void;
  onServer: () => void;
  onFrames: () => void;
  onPickFrame: () => void;
  onUpload: (file: File) => void;
  onRelayout: () => void;
  onAskAi: () => void;
};

const WORKING: Record<string, string> = { plex: "Getting stills…", frames: "Grabbing frames…", relayout: "Laying out…" };

export function Stills({ stills, inUse, savedStill, disabled, busy, wrap, onPick, onDelete, onFresh, onServer, onFrames, onPickFrame, onUpload, onRelayout, onAskAi }: Props) {
  const file = useRef<HTMLInputElement>(null);
  const tile = "w-[clamp(166px,calc((100cqh-92px)*16/9),270px)] [@container(min-height:380px)]:w-full"; // as big as the room under the card allows
  const small = "px-2.5 py-[5px] text-[13px] leading-[18px]";
  const sourceName = (source: string) => (source === "frame" ? "Video frame" : source === "upload" ? "Yours" : source === "tmdb" ? "TMDB" : server().label);
  const more = (
    <>
      <MenuItem icon={<Images />} onClick={onServer} note="Not ones other apps uploaded: those have text on them">
        {server().label} stills
      </MenuItem>
      <MenuItem icon={<Clapperboard />} onClick={onFrames} note="Again for other moments. Needs your media folder at /media">
        Video frames
      </MenuItem>
    </>
  );
  return (
    <section aria-label="Stills" className={cx("flex flex-col gap-3", wrap ? "shrink-0" : "min-h-[184px] flex-[1_1_184px] [container-type:size]")}>
      <div className="flex flex-wrap items-center gap-2">
        <h2 className={cx("flex flex-1 items-center gap-3 text-[15px] leading-[21px] font-semibold", wrap && "basis-full sm:basis-auto")}>
          Stills
          {busy && WORKING[busy] && (
            <span role="status" className="flex items-center gap-2 text-xs font-normal text-muted">
              <Spinner /> {WORKING[busy]}
            </span>
          )}
        </h2>
        <Button onClick={onFresh} busy={busy === "tmdb"} disabled={disabled} className={small} title="Download this episode's stills from TMDB again (T)">
          Fresh TMDB still
        </Button>
        <Button onClick={onPickFrame} disabled={disabled} className={small} title="Scrub through the episode's video file and pick the exact frame (needs your media folder mounted at /media)">
          Pick a frame
        </Button>
        <Button onClick={() => file.current?.click()} busy={busy === "upload"} disabled={disabled} className={small} title="Use your own picture as the still (JPG, PNG or WebP, ideally 1920 × 1080)">
          Upload
        </Button>
        <Button variant="ghost" onClick={onAskAi} busy={busy === "ai"} disabled={disabled} className={cx(small, "text-soft")} title="Lay out again with your AI model picking the still and where the text goes (1 request)">
          {busy !== "ai" && <Sparkles className="size-4" aria-hidden />} Ask AI
        </Button>
        <Menu>
          <MenuTrigger disabled={disabled} aria-label="More for stills" className="flex size-[30px] items-center justify-center rounded-lg text-soft hover:bg-raised disabled:opacity-50">
            <Ellipsis className="size-4" aria-hidden />
          </MenuTrigger>
          <MenuContent align="end">
            {more}
            <MenuSeparator />
            <MenuItem icon={<RefreshCw />} onClick={onRelayout} note="The way this show is set up (L)">
              Lay out again
            </MenuItem>
          </MenuContent>
        </Menu>
        <input
          ref={file}
          type="file"
          accept="image/jpeg,image/png,image/webp"
          className="hidden"
          aria-label="Upload a still"
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) onUpload(f);
          }}
        />
      </div>
      <div className={cx(wrap ? "grid grid-cols-2 gap-3 p-1 sm:grid-cols-4" : "flex min-h-0 flex-1 items-start gap-3 overflow-x-auto p-1 [@container(min-height:380px)]:grid [@container(min-height:380px)]:grid-cols-[repeat(auto-fill,minmax(260px,1fr))] [@container(min-height:380px)]:content-start [@container(min-height:380px)]:overflow-x-hidden")}>
        {!stills.length && <p className="self-center text-sm text-muted">No stills yet.</p>}
        {stills.map((st) => {
          const on = inUse === st.id;
          const name = sourceName(st.source);
          return (
            <div key={st.id} className={cx("group relative flex shrink-0 flex-col gap-1.5", !wrap && tile)}>
              <button type="button" disabled={on || disabled} onClick={() => onPick(st.id)} aria-label={on ? `${name}, on the card` : `Use this still: ${name}, ${st.width} pixels wide`} title={on ? `On the card, ${st.width} pixels wide` : "Use this still"} className={cx("block overflow-hidden rounded-md", on ? "outline-2 outline-offset-2 outline-text" : "enabled:hover:outline-2 enabled:hover:outline-offset-2 enabled:hover:outline-edge-strong")}>
                <img src={`/api/stills/${st.id}/image?w=320`} alt="" className="aspect-video w-full bg-raised object-cover" />
              </button>
              <span className={cx("truncate text-xs leading-[17px]", on ? "font-semibold" : "text-muted")}>{on ? `${name}, on the card` : `${name} · ${st.width}px`}</span>
              {!on && savedStill !== st.id && (
                <button type="button" onClick={() => onDelete(st.id)} disabled={disabled} aria-label={`Delete this still: ${name}`} title="Delete this still" className="absolute top-1 right-1 flex size-6 items-center justify-center rounded-md bg-label/80 text-on-label hover:bg-failed focus-visible:opacity-100 disabled:hidden md:opacity-0 md:group-hover:opacity-100 pointer-coarse:opacity-100">
                  <X className="size-3.5" aria-hidden />
                </button>
              )}
            </div>
          );
        })}
        <Menu>
          <MenuTrigger disabled={disabled} aria-label="Add a still" title="Add a still" className={cx("flex aspect-video items-center justify-center self-start rounded-md border border-dashed border-edge text-muted hover:border-edge-strong hover:text-text disabled:opacity-50", wrap ? "w-full" : cx("shrink-0", tile))}>
            <Plus className="size-[18px]" aria-hidden />
          </MenuTrigger>
          <MenuContent align="end" side="top">
            <MenuItem icon={<Download />} onClick={onFresh}>
              Fresh TMDB still
            </MenuItem>
            {more}
            <MenuItem icon={<Camera />} onClick={onPickFrame}>
              Pick a frame
            </MenuItem>
            <MenuItem icon={<Upload />} onClick={() => file.current?.click()}>
              Upload your own
            </MenuItem>
          </MenuContent>
        </Menu>
      </div>
    </section>
  );
}
