import { placeName } from "@/lib/places";

/**
 * Route helpers for the Route Builder: time formatting, the day schedule, reordering.
 *
 * Distances, travel times and costs are estimated by the backend (POST /trips/{id}/route);
 * nothing here calculates money. All functions are pure (no React, no network).
 */

export const TRAVEL_MODES = [
  { id: "walking", label: "Walking" },
  { id: "driving", label: "Driving" },
  { id: "biking", label: "Biking" },
  { id: "transit", label: "Transit" },
];

export const DEFAULT_STOP_MINUTES = 60;

/** Straight-line distance between two {latitude, longitude} points, in miles. */
export function haversineMiles(a, b) {
  if (a?.latitude == null || a?.longitude == null || b?.latitude == null || b?.longitude == null) {
    return 0;
  }
  const R = 3958.8; // Earth radius in miles
  const toRad = (d) => (d * Math.PI) / 180;
  const dLat = toRad(b.latitude - a.latitude);
  const dLon = toRad(b.longitude - a.longitude);
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(a.latitude)) * Math.cos(toRad(b.latitude)) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

/** "09:30:00" or "09:30" -> minutes after midnight. Returns null if empty/invalid. */
export function parseTime(value) {
  if (!value) return null;
  const match = /^(\d{1,2}):(\d{2})/.exec(value);
  if (!match) return null;
  return Number(match[1]) * 60 + Number(match[2]);
}

/** Minutes after midnight -> "9:30 AM". */
export function formatClock(totalMinutes) {
  if (totalMinutes == null) return "";
  const m = ((Math.round(totalMinutes) % 1440) + 1440) % 1440;
  const h24 = Math.floor(m / 60);
  const min = m % 60;
  const suffix = h24 < 12 ? "AM" : "PM";
  const h12 = h24 % 12 === 0 ? 12 : h24 % 12;
  return `${h12}:${String(min).padStart(2, "0")} ${suffix}`;
}

/** Minutes after midnight -> "13:05" (the format the backend expects). */
export function toApiTime(totalMinutes) {
  const m = ((Math.round(totalMinutes) % 1440) + 1440) % 1440;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

/** 75 -> "1 hr 15 min", 45 -> "45 min", 120 -> "2 hr". */
export function formatDuration(minutes) {
  if (!minutes || minutes < 1) return "0 min";
  const h = Math.floor(minutes / 60);
  const m = Math.round(minutes % 60);
  if (h && m) return `${h} hr ${m} min`;
  if (h) return `${h} hr`;
  return `${m} min`;
}

/**
 * Day schedule: when you arrive at and leave each stop.
 * A stop's own arrival_time wins if it's later than when you could get there.
 */
export function buildSchedule(stops, { startTime = "09:00", legs = [] } = {}) {
  let clock = parseTime(startTime) ?? 9 * 60;

  return stops.map((stop, i) => {
    const legBefore = i > 0 ? (legs[i - 1] ?? null) : null;
    if (legBefore) clock += legBefore.minutes;
    const planned = parseTime(stop.arrival_time);
    const arrive = planned != null && planned > clock ? planned : clock;
    const duration = stop.duration_minutes || stop.place?.typical_duration_minutes || DEFAULT_STOP_MINUTES;
    const depart = arrive + duration;
    clock = depart;
    return { stopId: stop.id, arrive, depart, duration, legBefore };
  });
}

/**
 * Budget card numbers. The backend does all the math (stops + estimated transport);
 * this only shapes its numbers for the card.
 * Returns { items, stopsTotal, transportCost, total, budget, remaining }.
 */
export function buildBudget(stops, { budget = null, stopsTotal = 0, transportCost = 0, total = 0, remaining = null } = {}) {
  const items = stops.map((s) => ({
    id: s.id,
    name: placeName(s.place) || "Stop",
    cost: Number(s.cost ?? s.estimated_cost ?? s.place?.estimated_cost ?? 0),
  }));
  return {
    items,
    stopsTotal: Number(stopsTotal),
    transportCost: Number(transportCost),
    total: Number(total),
    budget: budget == null ? null : Number(budget),
    remaining: remaining == null ? null : Number(remaining),
  };
}

/** Move one item in an array from index `from` to index `to` (returns a new array). */
export function moveItem(list, from, to) {
  if (to < 0 || to >= list.length || from === to) return list;
  const copy = [...list];
  const [item] = copy.splice(from, 1);
  copy.splice(to, 0, item);
  return copy;
}

/**
 * "Optimize my route": keep the first stop, then always go to the closest
 * stop you haven't visited yet (nearest-neighbour). Returns stops in the new order.
 */
export function optimizeOrder(stops) {
  if (stops.length < 3) return stops;
  const remaining = stops.slice(1);
  const ordered = [stops[0]];
  while (remaining.length) {
    const last = ordered[ordered.length - 1].place;
    let best = 0;
    for (let i = 1; i < remaining.length; i++) {
      if (haversineMiles(last, remaining[i].place) < haversineMiles(last, remaining[best].place)) best = i;
    }
    ordered.push(remaining.splice(best, 1)[0]);
  }
  return ordered;
}

/**
 * The same shape as the POST /trips/{id}/route response, built from a trip detail
 * (which carries display-only estimate legs and the budget numbers), so a page can
 * render without asking the backend to estimate again.
 */
export function routeFromTrip(trip) {
  const legs = trip.legs ?? [];
  return {
    legs,
    total_miles: Math.round(legs.reduce((sum, l) => sum + l.miles, 0) * 10) / 10,
    total_minutes: legs.reduce((sum, l) => sum + l.minutes, 0),
    transport_cost: trip.transport_cost,
    stops_total: trip.stops_total,
    estimated_total: trip.estimated_total,
    remaining_budget: trip.remaining_budget,
    source: "estimate",
    estimated: true,
  };
}
