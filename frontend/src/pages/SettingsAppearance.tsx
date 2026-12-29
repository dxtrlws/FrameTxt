// Settings → Appearance: the theme and accessibility (this browser only) and how dates and times are shown (everywhere).
import { useMemo, useState } from "react";
import { api, ApiError, type Status } from "../api";
import { setA11y, useA11y, type Motion, type TextSize } from "../a11y";
import { setThemeChoice, useThemeChoice, type ThemeChoice } from "../theme";
import { allZones, formatDateTime, formatDate, formatTime, zoneName, zoneOffset, type Clock, type DateStyle, type Display } from "../time";
import { Segmented } from "../components/ui/segmented";
import { Select } from "../components/ui/select";
import { cx, PageHeader, Toggle } from "../ui";
import { Block, Problem, Row, Section, Choices } from "./SettingsParts";

type Props = { status: Status | null; onChanged: () => Promise<void> };

export function AppearanceSettings({ status, onChanged }: Props) {
  return (
    <>
      <PageHeader title="Appearance" subtitle="Dark or light, how big things are, and how dates and times are shown." />
      <Section title="Theme" note="For this browser. Cards look the same either way.">
        <Block className="py-4">
          <ThemePicker />
        </Block>
      </Section>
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
    <Choices label="Theme" className="grid grid-cols-3 gap-3 @lg:gap-4">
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
                "block aspect-[16/10] w-full overflow-hidden rounded-lg border-2 transition-colors",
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
    </Choices>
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
    <Section id="dates" title="Dates and times" note={`A time in History reads ${formatDateTime(now)}.`}>
      <Row title="Time zone" note="For History, the log and every other time FrameTxt shows.">
        <ZonePicker display={display} disabled={saving} onPick={(timezone) => void save({ timezone })} />
      </Row>
      <Row title="Dates">
        <Segmented options={dates} value={display.date} onChange={(date) => !saving && void save({ date })} label="Dates" />
      </Row>
      <Row title="Clock">
        <Segmented options={clocks} value={display.clock} onChange={(clock) => !saving && void save({ clock })} label="Clock" />
      </Row>
      <Problem text={error} />
    </Section>
  );
}

// -- accessibility ----------------------------------------------------------------------

const SIZES: { value: TextSize; label: string }[] = [
  { value: "default", label: "Default" },
  { value: "larger", label: "Larger" },
  { value: "largest", label: "Largest" },
];
const MOTIONS: { value: Motion; label: string }[] = [
  { value: "system", label: "Match this device" },
  { value: "less", label: "Less motion" },
  { value: "full", label: "Full" },
];

function Accessibility() {
  const { textSize, motion, contrast } = useA11y();
  return (
    <Section id="accessibility" title="Accessibility" note="For this browser, like the theme. Cards look the same either way.">
      <Row title="Text size" note="Makes every page bigger: words, buttons and pictures.">
        <Segmented options={SIZES} value={textSize} onChange={(v) => setA11y({ textSize: v })} label="Text size" />
      </Row>
      <Row title="Motion" note="Stops fades and smooth scrolling. Loading still shows.">
        <Segmented options={MOTIONS} value={motion} onChange={(v) => setA11y({ motion: v })} label="Motion" />
      </Row>
      <Row title="Stronger contrast" note="Brighter grey text, clearer edges, and a thicker outline on what has focus.">
        <Toggle checked={contrast} onChange={(v) => setA11y({ contrast: v })} label="Stronger contrast" />
      </Row>
    </Section>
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

  const options = [{ value: "", label: server ? `${zoneName(server)} (from the server)` : "From the server" }, ...zones.map((z) => ({ value: z.tz, label: z.label }))];
  return <Select label="Time zone" value={display.timezone} options={options} disabled={disabled} onChange={(tz) => tz !== display.timezone && onPick(tz)} align="end" className="w-72 max-w-full" />;
}
