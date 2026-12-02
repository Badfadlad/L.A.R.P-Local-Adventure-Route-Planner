import { placeName } from "@/lib/places";

export const SAN_DIEGO = { lat: 32.7157, lng: -117.1611 };

/** Is this a usable map coordinate? (finite numbers within range; null, NaN and strings are not) */
export function isValidLatLng(lat, lng) {
  return (
    typeof lat === "number" &&
    typeof lng === "number" &&
    Number.isFinite(lat) &&
    Number.isFinite(lng) &&
    lat >= -90 &&
    lat <= 90 &&
    lng >= -180 &&
    lng <= 180
  );
}

/**
 * Places (our own or saved Google places) as map markers. `route` numbers them in order.
 * Places without usable coordinates are skipped, but still count toward the numbering
 * so a stop keeps its number on the map.
 */
export function placesToMarkers(places, { route = false } = {}) {
  const markers = [];
  places.forEach((place, index) => {
    if (!place || !isValidLatLng(place.latitude, place.longitude)) return;
    const name = placeName(place);
    markers.push({
      id: place.id ?? place.google_place_id ?? `place-${index}`,
      lat: place.latitude,
      lng: place.longitude,
      label: route ? String(index + 1) : undefined,
      title: route ? `${index + 1}. ${name}` : name,
      kind: place.source === "google" ? "google" : "local",
    });
  });
  return markers;
}
