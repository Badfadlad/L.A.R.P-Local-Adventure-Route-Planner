import { Suspense } from "react";
import PlaceRoute from "@/components/places/PlacePages";

export const metadata = {
  title: "Place | L.A.R.P",
};

// /place?id=N (ours) or /place?google=ID (Google). The page reads the URL query, so it needs Suspense.
export default function PlacePage() {
  return (
    <Suspense>
      <PlaceRoute />
    </Suspense>
  );
}
