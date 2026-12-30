// shadcn/ui's combobox on Base UI, in FrameTxt's colors: a field to type anything in, with a list to pick from.
import { Autocomplete as AutocompletePrimitive } from "@base-ui/react/autocomplete";
import { ChevronDown } from "lucide-react";
import { useState } from "react";
import { cn } from "@/lib/utils";
import { popupClass } from "./menu";

/** The list has everything when it opens and narrows as you type. `none`: what it says when nothing matches. */
export function Autocomplete({ value, options, onChange, label, none, className }: { value: string; options: string[]; onChange: (v: string) => void; label: string; none: string; className?: string }) {
  const [typed, setTyped] = useState("");
  const q = typed.trim().toLowerCase();
  // The very name first: Enter picks the first one.
  const exact = (o: string) => Number(o.toLowerCase() === q);
  const shown = q ? options.filter((o) => o.toLowerCase().includes(q)).sort((a, b) => exact(b) - exact(a)) : options;
  return (
    <AutocompletePrimitive.Root
      items={options}
      filteredItems={shown}
      value={value}
      autoHighlight
      openOnInputClick
      onValueChange={(v, { reason }) => {
        // Escape empties the field of a closed list; here it's for the window the field is in.
        if (reason !== "input-change" && reason !== "item-press") return;
        setTyped(reason === "input-change" ? v : "");
        onChange(v);
      }}
      onOpenChange={(open, { reason }) => open && reason !== "input-change" && setTyped("")}
    >
      <AutocompletePrimitive.InputGroup className={cn("relative flex", className)}>
        <AutocompletePrimitive.Input
          aria-label={label}
          spellCheck={false}
          className="h-9 w-full min-w-0 rounded-lg border border-transparent bg-raised pr-9 pl-[11px] text-sm font-medium text-text outline-none hover:bg-hover focus:border-text"
        />
        <AutocompletePrimitive.Trigger tabIndex={-1} aria-label={`${label}: show all`} className="absolute inset-y-0 right-0 flex w-9 items-center justify-center text-muted hover:text-text">
          <ChevronDown className="size-4" aria-hidden />
        </AutocompletePrimitive.Trigger>
      </AutocompletePrimitive.InputGroup>
      <AutocompletePrimitive.Portal>
        <AutocompletePrimitive.Positioner className="isolate z-50 outline-none" sideOffset={6} align="end" collisionPadding={8}>
          <AutocompletePrimitive.Popup className={cn(popupClass, "max-h-[min(20rem,var(--available-height))] w-(--anchor-width)")}>
            <AutocompletePrimitive.Empty>
              <p className="px-3 py-2 text-[13px] leading-[19px] text-muted">{none}</p>
            </AutocompletePrimitive.Empty>
            <AutocompletePrimitive.List>
              {(o: string) => (
                <AutocompletePrimitive.Item key={o} value={o} className={cn("cursor-default truncate rounded-md px-3 py-2 text-sm leading-5 outline-none select-none data-highlighted:bg-hover", o === value && "font-semibold")}>
                  {o}
                </AutocompletePrimitive.Item>
              )}
            </AutocompletePrimitive.List>
          </AutocompletePrimitive.Popup>
        </AutocompletePrimitive.Positioner>
      </AutocompletePrimitive.Portal>
    </AutocompletePrimitive.Root>
  );
}
