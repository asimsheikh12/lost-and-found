import { cn } from "@/lib/utils";

/** The pale blue block with a soft yellow glow that opens every page. */
export function Banner({ className, children, ...props }: React.ComponentProps<"div">) {
  return (
    <div className={cn("group relative isolate overflow-clip rounded-3xl bg-sky p-5 sm:p-8", className)} {...props}>
      <div aria-hidden className="pointer-events-none absolute inset-0 -z-10 max-lg:group-has-data-started:hidden print:hidden">
        <div className="absolute -top-28 -right-20 size-52 sm:-top-32 sm:size-72 rounded-full bg-butter/45 blur-3xl" />
        <div className="absolute -bottom-64 -left-20 size-80 rounded-full bg-card/60 blur-3xl" />
      </div>
      {children}
    </div>
  );
}
