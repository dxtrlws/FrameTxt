// shadcn/ui's spinner. It keeps turning with Less motion on (index.css leaves .animate-spin alone).
import { LoaderCircle } from "lucide-react";
import { cn } from "@/lib/utils";

export function Spinner({ className }: { className?: string }) {
  return <LoaderCircle aria-hidden className={cn("inline-block h-4 w-4 shrink-0 animate-spin", className)} />;
}
