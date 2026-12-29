// shadcn/ui's progress bar on Base UI, in FrameTxt's colors. Pages use Progress in ui.tsx.
import { Progress as ProgressPrimitive } from "@base-ui/react/progress";
import { cn } from "@/lib/utils";

export function ProgressBar({ className, ...props }: Omit<ProgressPrimitive.Root.Props, "className"> & { className?: string }) {
  return (
    <ProgressPrimitive.Root data-slot="progress" className={cn("w-full", className)} {...props}>
      <ProgressPrimitive.Track className="h-1 w-full overflow-hidden rounded-full bg-raised">
        <ProgressPrimitive.Indicator className="h-full min-w-[3%] rounded-full bg-primary transition-[width] duration-500" />
      </ProgressPrimitive.Track>
    </ProgressPrimitive.Root>
  );
}
