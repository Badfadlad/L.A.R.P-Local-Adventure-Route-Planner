import { cn } from "cn";

/** "Google Maps" credit for anything that came from Google. Never translated, never wrapped. */
export default function GoogleAttribution({ className }) {
  return (
    <span
      translate="no"
      aria-label="Google Maps"
      className={cn("ml-2 inline-block rounded border border-border px-1.5 py-px align-middle text-[0.65rem] font-medium whitespace-nowrap text-muted-foreground", className)}
    >
      Google Maps
    </span>
  );
}
