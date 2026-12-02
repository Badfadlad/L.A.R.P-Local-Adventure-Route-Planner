"use client";

import { useEffect, useMemo, useState } from "react";
import { cn } from "cn";
import MapPreview from "@/components/places/MapPreview";
import { loadGoogleMaps, onMapsFailure } from "@/lib/googleMaps";
import { placesToMarkers } from "@/lib/mapMarkers";
import { placeName } from "@/lib/places";
import GoogleMap from "./GoogleMap";

/**
 * The map for a page. It uses Google Maps when a browser key is configured and the script
 * loads; in every other case (no key, config error, load error, a rejected key, even after the
 * map is on screen) it shows the built-in map instead, so a page never breaks over its map.
 *
 * `routeLegs`: the legs from POST /trips/{id}/route. Only Google-routed legs are drawn, and only on the Google
 * map; the built-in map never receives Google geometry.
 * `places`: places with latitude/longitude, ours or saved Google places (`source: "google"`).
 * The built-in map never draws Google places; they are listed with "Open in Google Maps" links.
 */
export default function MapPanel({ places = [], routeLegs = [], mode = "places", highlightId = null, className, ariaLabel }) {
  const [state, setState] = useState("loading"); // loading | ready | failed

  useEffect(() => {
    let cancelled = false;
    loadGoogleMaps()
      .then(() => !cancelled && setState((s) => (s === "failed" ? s : "ready")))
      .catch(() => !cancelled && setState("failed"));
    const unsubscribe = onMapsFailure(() => !cancelled && setState("failed")); // e.g. the key is rejected later
    return () => {
      cancelled = true;
      unsubscribe();
    };
  }, []);

  // Same markers in, same array out, so a re-render never rebuilds the pins or re-fits the map.
  const markersKey = JSON.stringify(placesToMarkers(places, { route: mode === "route" }));
  const markers = useMemo(() => JSON.parse(markersKey), [markersKey]);
  // Only legs Google really routed have a line to draw; estimates get none. Same lines in, same array out.
  const linesKey = JSON.stringify(
    (routeLegs ?? []).filter((leg) => leg?.source === "google" && leg.encoded_polyline).map((leg) => leg.encoded_polyline)
  );
  const lines = useMemo(() => JSON.parse(linesKey).map((encoded_polyline) => ({ source: "google", encoded_polyline })), [linesKey]);

  if (state === "loading") {
    return <div aria-busy="true" className={cn("h-full w-full animate-pulse rounded-2xl bg-muted", className)} />;
  }

  if (state === "ready") {
    return (
      <GoogleMap
        markers={markers}
        routeLegs={lines}
        mode={mode}
        highlightId={highlightId}
        className={className}
        ariaLabel={ariaLabel}
        onError={() => setState("failed")}
      />
    );
  }

  const google = places.filter((p) => p?.source === "google");
  const ours = places.filter((p) => p?.source !== "google");
  // A single place that only exists on Google: there is nothing to draw, so show nothing (its Maps link stays).
  if (mode === "single" && ours.length === 0) return null;
  if (google.length === 0) {
    return <MapPreview places={ours} route={mode === "route"} highlightId={highlightId} className={className} label={ariaLabel} />;
  }
  return (
    <div className="flex h-full flex-col gap-2">
      <div className="min-h-0 flex-1">
        <MapPreview places={ours} route={mode === "route"} highlightId={highlightId} className={className} label={ariaLabel} />
      </div>
      {google.length > 0 && (
        <p className="text-xs text-muted-foreground">
          Places from Google aren&apos;t drawn on this map:{" "}
          {google.map((place, i) => (
            <span key={place.id ?? place.google_place_id ?? i}>
              {i > 0 && ", "}
              {place.maps_url ? (
                <a href={place.maps_url} target="_blank" rel="noopener noreferrer" className="underline">
                  Open {placeName(place)} in Google Maps
                </a>
              ) : (
                placeName(place)
              )}
            </span>
          ))}
        </p>
      )}
    </div>
  );
}
