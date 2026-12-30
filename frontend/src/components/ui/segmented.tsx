// `dot`: an amber dot on a choice, with what it means.
// shadcn/ui's toggle group on Base UI, in FrameTxt's colors: a few choices side by side, always one picked.
import { Toggle } from "@base-ui/react/toggle";
import { ToggleGroup } from "@base-ui/react/toggle-group";
import { cn } from "@/lib/utils";

export function Segmented<T extends string>({ value, options, onChange, label, className, disabled }: { value: T; options: { value: T; label: string; dot?: string }[]; onChange: (v: T) => void; label: string; className?: string; disabled?: boolean }) {
  return (
    <ToggleGroup value={[value]} onValueChange={(v) => v.length && onChange(v[0] as T)} disabled={disabled} aria-label={label} className={cn("flex max-w-full flex-wrap rounded-lg bg-raised p-[3px]", className)}>
      {options.map((o) => (
        <Toggle key={o.value} value={o.value} className="flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] leading-[18px] font-semibold whitespace-nowrap text-muted hover:not-disabled:text-text data-disabled:opacity-50 data-pressed:bg-ground data-pressed:text-text">
          {o.label}
          {o.dot && (
            <span className="size-1.5 shrink-0 rounded-full bg-stale">
              <span className="sr-only">, {o.dot}</span>
            </span>
          )}
        </Toggle>
      ))}
    </ToggleGroup>
  );
}
