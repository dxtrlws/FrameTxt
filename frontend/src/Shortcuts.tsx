// The keyboard shortcuts window (Settings → About → Help, and the card editor's menu). The keys themselves are handled in
// pages/CardEditor.tsx (`keys.current`); keep this list in step with it.
import { ChangesDialog } from "./WhatsNew";

const MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.userAgent);
export const MOD = MAC ? "⌘" : "Ctrl";

export const SHORTCUTS: { what: string; keys: string[] }[] = [
  { what: "Approve", keys: ["A"] },
  { what: "Previous / next card", keys: ["←", "→"] },
  { what: "Lay out again", keys: ["L"] },
  { what: "Next still", keys: ["S"] },
  { what: "New still from TMDB", keys: ["T"] },
  { what: "Show faces", keys: ["F"] },
  { what: "Real size preview", keys: ["R"] },
  { what: "Compare versions", keys: ["C"] },
  { what: "This episode's style", keys: ["E"] },
  { what: "Whole season (Review)", keys: ["G"] },
  { what: "Quick search, on any page", keys: [`${MOD} K`] },
  { what: "Save", keys: [`${MOD} S`] },
  { what: "Undo", keys: [`${MOD} Z`] },
  { what: "Redo", keys: [MAC ? "⇧⌘ Z" : "Ctrl Y"] },
];

export function ShortcutsDialog({ onClose }: { onClose: () => void }) {
  return (
    <ChangesDialog title="Keyboard shortcuts" subtitle="In the card editor and Review." onClose={onClose}>
      <dl className="flex flex-col pb-4">
        {SHORTCUTS.map((s, i) => (
          <div key={s.what} className={`flex items-center justify-between gap-4 py-2.5 ${i ? "border-t border-line" : ""}`}>
            <dt className="text-sm text-text">{s.what}</dt>
            <dd className="flex gap-1.5">
              {s.keys.map((k) => (
                <kbd key={k} className="rounded-md bg-raised px-2 py-0.5 font-mono text-xs leading-[18px] text-text">
                  {k}
                </kbd>
              ))}
            </dd>
          </div>
        ))}
      </dl>
    </ChangesDialog>
  );
}
