/**
 * Plan my day: turn the home-page results into a trip in one step, and keep the results
 * we didn't use as suggestions for the Route Builder. The suggestions live only in this
 * browser tab (sessionStorage), never in our database.
 */

import { tripsApi } from "@/api/api";
import { nextSaturday, setActiveTripId } from "@/lib/activeTrip";

const KEY = "planSuggestions";

/** { google_place_id } or { place_id } for one recommendation item. */
export function itemRef(item) {
  return item.kind === "google" ? { google_place_id: item.google.google_place_id } : { place_id: item.place.id };
}

/** True when this recommendation item is already one of the trip's stops. */
export function isInTrip(item, trip) {
  const ref = itemRef(item);
  return (trip?.stops ?? []).some((s) =>
    ref.google_place_id ? s.place?.google_place_id === ref.google_place_id : s.place?.id === ref.place_id
  );
}

export function saveSuggestions(tripId, items) {
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ tripId, items }));
  } catch {
    // storage blocked: the panel just has no suggestions
  }
}

/** The unused results for this trip (none for any other trip). */
export function loadSuggestions(tripId) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(KEY) || "null");
    return saved?.tripId === tripId && Array.isArray(saved.items) ? saved.items : [];
  } catch {
    return [];
  }
}

/** Create the trip from the prompt's results, make it the active trip, and keep the rest as suggestions. */
export async function planTrip(prompt, result) {
  const intent = {
    ...result.intent,
    date: result.intent?.date ?? nextSaturday(),
    start_time: result.intent?.start_time ?? "09:00",
  };
  const { data: trip } = await tripsApi.plan({ prompt, intent, candidates: result.results.map(itemRef) });
  setActiveTripId(trip.id);
  saveSuggestions(trip.id, result.results.filter((item) => !isInTrip(item, trip)));
  return trip;
}
