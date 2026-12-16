// Settings → Appearance: the theme and accessibility (this browser only) and how dates and times are shown (everywhere).
import { useMemo, useState, type ReactNode } from "react";
import { api, ApiError, type Status } from "../api";
import { setA11y, useA11y, type Motion, type TextSize } from "../a11y";
import { setThemeChoice, useThemeChoice, type ThemeChoice } from "../theme";
import { allZones, formatDateTime, formatDate, formatTime, zoneName, zoneOffset, type Clock, type DateStyle, type Display } from "../time";
import { Banner, cx, Toggle } from "../ui";
import { Card } from "./Settings";

type Props = { status: Status | null; onChanged: () => Promise<void> };

export function AppearanceSettings({ status, onChanged }: Props) {
  return (
    <>
      <Card label="Theme">
        <p className="-mt-2 text-xs text-muted">For this browser. Cards look the same either way.</p>
        <ThemePicker />
      </Card>
      {status && <DatesAndTimes display={status.display} onChanged={onChanged} />}
      <Accessibility />
    </>
  );
}

// -- theme -----------------------------------------------------------------------------

const THEMES: { value: ThemeChoice; label: string }[] = [
  { value: "dark", label: "Dark" },
  { value: "light", label: "Light" },
  { value: "system", label: "Match this device" },
];

function ThemePicker() {
  const choice = useThemeChoice();
  return (
    <div role="radiogroup" aria-label="Theme" className="grid grid-cols-3 gap-3 md:gap-4">
      {THEMES.map((t) => {
        const on = choice === t.value;
        return (
          <button
            key={t.value}
            type="button"
            role="radio"
            aria-checked={on}
            onClick={() => setThemeChoice(t.value)}
            className="group flex flex-col gap-2 text-left"
          >
            <span
              className={cx(
                "block aspect-[16/10] overflow-hidden rounded-xl border-2 transition-colors",
                on ? "border-accent" : "border-line group-hover:border-edge-strong",
              )}
            >
              {t.value === "system" ? (
                <span className="flex h-full">
                  <Mini colours={DARK} half="left" />
                  <Mini colours={LIGHT} half="right" />
                </span>
              ) : (
                <Mini colours={t.value === "dark" ? DARK : LIGHT} />
              )}
            </span>
            <span className={cx("text-sm", on ? "font-semibold text-text" : "text-soft")}>{t.label}</span>
          </button>
        );
      })}
    </div>
  );
}

type Colours = { ground: string; surface: string; raised: string; text: string };
// Fixed on purpose: each picture shows its own theme, whichever theme is on.
const DARK: Colours = { ground: "#121214", surface: "#1c1c1f", raised: "#2a2a2e", text: "#f2f2f3" };
const LIGHT: Colours = { ground: "#f4f4f5", surface: "#ffffff", raised: "#e4e4e7", text: "#17171a" };

/** A tiny drawing of a FrameTxt page: a sidebar, a heading and a panel. */
function Mini({ colours: c, half }: { colours: Colours; half?: "left" | "right" }) {
  return (
    <span className="flex h-full flex-1 gap-[6%] overflow-hidden p-[6%]" style={{ background: c.ground }}>
      {half !== "right" && <span className="w-[18%] shrink-0 rounded-[4px]" style={{ background: c.surface }} />}
      <span className="flex min-w-0 flex-1 flex-col gap-[10%]">
        <span className="h-[9%] w-3/4 rounded-full" style={{ background: c.text }} />
        <span className="flex-1 rounded-[5px]" style={{ background: c.surface, boxShadow: `inset 0 0 0 1px ${c.raised}` }} />
      </span>
    </span>
  );
}

// -- dates and times -------------------------------------------------------------------

function DatesAndTimes({ display, onChanged }: { display: Display; onChanged: () => Promise<void> }) {
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const now = new Date();

  const save = async (change: Partial<Pick<Display, "timezone" | "date" | "clock">>) => {
    setSaving(true);
    setError(null);
    try {
      await api.put<Display>("/api/settings/display", change);
      await onChanged(); // every page reads the choices from the status
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save that.");
    } finally {
      setSaving(false);
    }
  };

  const dates: { value: DateStyle; label: string }[] = (["mdy", "dmy", "iso"] as const).map((value) => ({
    value,
    label: formatDate(now, false, { d: { ...display, date: value } }),
  }));
  const clocks: { value: Clock; label: string }[] = (["12", "24"] as const).map((value) => ({
    value,
    label: formatTime(now, { d: { ...display, clock: value } }),
  }));

  return (
    <Card label="Dates and times">
      {error && <Banner tone="error" title={error} />}
      <Row first title="Time zone" note="For History, Logs and every other time FrameTxt shows.">
        <ZonePicker display={display} disabled={saving} onPick={(timezone) => void save({ timezone })} />
      </Row>
      <Row title="Dates">
        <Segmented options={dates} value={display.date} disabled={saving} onPick={(date) => void save({ date })} label="Dates" />
      </Row>
      <Row title="Clock">
        <Segmented options={clocks} value={display.clock} disabled={saving} onPick={(clock) => void save({ clock })} label="Clock" />
      </Row>
      <p className="border-t border-line pt-3.5 text-xs text-muted">
        A time in History reads <span className="font-medium text-text">{formatDateTime(now)}</span>.
      </p>
    </Card>
  );
}

// -- accessibility ----------------------------------------------------------------------

const SIZES: { value: TextSize; label: string; className: string }[] = [
  { value: "default", label: "Default", className: "text-xs" },
  { value: "larger", label: "Larger", className: "text-sm" },
  { value: "largest", label: "Largest", className: "text-base" },
];
const MOTIONS: { value: Motion; label: string }[] = [
  { value: "system", label: "Match this device" },
  { value: "less", label: "Less motion" },
  { value: "full", label: "Full" },
];

function Accessibility() {
  const { textSize, motion, contrast } = useA11y();
  return (
    <Card label="Accessibility">
      <p className="-mt-2 text-xs text-muted">For this browser, like the theme. Cards look the same either way.</p>
      <Row first title="Text size" note="Makes every page bigger: words, buttons and pictures.">
        <Segmented sans options={SIZES} value={textSize} onPick={(v) => setA11y({ textSize: v })} label="Text size" />
      </Row>
      <Row title="Motion" note="Stops fades and smooth scrolling. Loading still shows.">
        <Segmented sans wrap options={MOTIONS} value={motion} onPick={(v) => setA11y({ motion: v })} label="Motion" />
      </Row>
      <Row title="Stronger contrast" note="Brighter grey text, clearer edges, and a thicker outline on what has focus.">
        <span className="self-start sm:self-auto">
          <Toggle checked={contrast} onChange={(v) => setA11y({ contrast: v })} label="Stronger contrast" />
        </span>
      </Row>
    </Card>
  );
}

function Row({ title, note, first, children }: { title: string; note?: string; first?: boolean; children: ReactNode }) {
  return (
    <div className={cx("flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between sm:gap-6", !first && "border-t border-line pt-3.5")}>
      <div className="flex flex-col gap-0.5">
        <span className="text-sm font-semibold">{title}</span>
        {note && <span className="text-xs text-muted">{note}</span>}
      </div>
      {children}
    </div>
  );
}

function Segmented<T extends string>({
  options,
  value,
  onPick,
  disabled,
  label,
  sans,
  wrap,
}: {
  options: { value: T; label: string; className?: string }[];
  value: T;
  onPick: (v: T) => void;
  disabled?: boolean;
  label: string;
  /** Plain text instead of mono (for words rather than sample dates). */
  sans?: boolean;
  /** Let the choices wrap onto a second line on a narrow screen. */
  wrap?: boolean;
}) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className={cx(
        "flex shrink-0 items-center self-start bg-ground p-[3px] sm:self-auto",
        wrap ? "flex-wrap rounded-[18px] sm:rounded-full" : "rounded-full",
      )}
    >
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={on}
            disabled={disabled}
            onClick={() => !on && onPick(o.value)}
            className={cx(
              "rounded-full px-3 py-1.5 whitespace-nowrap transition-colors",
              sans ? "font-sans font-semibold" : "font-mono",
              o.className ?? "text-xs",
              on ? "bg-picked font-semibold text-text shadow-[0_1px_2px_rgb(0_0_0/0.12)]" : "text-muted hover:text-text",
            )}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

function ZonePicker({ display, onPick, disabled }: { display: Display; onPick: (tz: string) => void; disabled?: boolean }) {
  const server = display.server_timezone;
  const zones = useMemo(() => {
    const list = allZones();
    // Keep a saved zone listed even if this browser doesn't know it.
    if (display.timezone && !list.includes(display.timezone)) list.push(display.timezone);
    return list
      .map((tz) => ({ tz, label: `${tz.replace(/_/g, " ")} · ${zoneOffset(tz)}` }))
      .sort((a, b) => a.label.localeCompare(b.label));
  }, [display.timezone]);

  return (
    <select
      aria-label="Time zone"
      value={display.timezone}
      disabled={disabled}
      onChange={(e) => onPick(e.target.value)}
      className="w-full shrink-0 rounded-full border border-line bg-raised px-3.5 py-2 text-sm text-text outline-none focus:border-edge-strong sm:w-72"
    >
      <option value="">{server ? `${zoneName(server)} (from the server)` : "From the server"}</option>
      {zones.map((z) => (
        <option key={z.tz} value={z.tz}>
          {z.label}
        </option>
      ))}
    </select>
  );
}
