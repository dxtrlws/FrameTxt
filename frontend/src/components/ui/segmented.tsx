// shadcn/ui's toggle group on Base UI, in FrameTxt's colors: a few choices side by side, always one picked.
import { Toggle } from "@base-ui/react/toggle";
import { ToggleGroup } from "@base-ui/react/toggle-group";
import { cn } from "@/lib/utils";

export function Segmented<T extends string>({ value, options, onChange, label, className }: { value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; label: string; className?: string }) {
  return (
    <ToggleGroup value={[value]} onValueChange={(v) => v.length && onChange(v[0] as T)} aria-label={label} className={cn("flex rounded-lg bg-raised p-[3px]", className)}>
      {options.map((o) => (
        <Toggle key={o.value} value={o.value} className="rounded-md px-3 py-1.5 text-[13px] leading-[18px] font-semibold whitespace-nowrap text-muted hover:text-text data-pressed:bg-ground data-pressed:text-text">
          {o.label}
        </Toggle>
      ))}
    </ToggleGroup>
  );
}
