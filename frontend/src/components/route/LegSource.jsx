import GoogleAttribution from "@/components/places/GoogleAttribution";

/** Where a leg's distance and time came from: Google Maps, or our own estimate. */
export default function LegSource({ leg }) {
  if (!leg?.source) return null;
  if (leg.source === "google") return <GoogleAttribution className="ml-1.5" />;
  return <span className="ml-1.5 text-[0.7rem] italic">estimated</span>;
}
