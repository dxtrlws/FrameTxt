// shadcn/ui's slider on Base UI, in FrameTxt's colors.
import { Slider as SliderPrimitive } from "@base-ui/react/slider";
import { cn } from "@/lib/utils";

/** `onDone`: once more when it's let go. */
export function Slider({ value, onChange, onDone, label, className, ...props }: { value: number; onChange: (v: number) => void; onDone?: (v: number) => void; label: string; className?: string; min: number; max: number; step: number; disabled?: boolean }) {
  return (
    <SliderPrimitive.Root value={value} onValueChange={(v) => onChange(v as number)} onValueCommitted={(v) => onDone?.(v as number)} thumbAlignment="edge" className={cn("w-24 data-disabled:opacity-50", className)} {...props}>
      <SliderPrimitive.Control className="flex h-5 w-full touch-none items-center select-none">
        <SliderPrimitive.Track className="h-1 w-full rounded-full bg-edge">
          <SliderPrimitive.Indicator className="rounded-full bg-primary" />
          <SliderPrimitive.Thumb aria-label={label} className="size-4 rounded-full border-2 border-text bg-ground has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-text" />
        </SliderPrimitive.Track>
      </SliderPrimitive.Control>
    </SliderPrimitive.Root>
  );
}
