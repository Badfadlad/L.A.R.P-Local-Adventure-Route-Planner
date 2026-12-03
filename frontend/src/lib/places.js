/**
 * Small helpers for showing places: labels, prices, photos and filter chips.
 */

export const CATEGORY_LABELS = {
  food: "Food",
  cafe: "Cafe",
  park: "Park",
  shop: "Shop",
  activity: "Activity",
  museum: "Museum",
  viewpoint: "Viewpoint",
  beach: "Beach",
  nightlife: "Nightlife",
  other: "Place to visit", // Google places we have no closer category for
};

/**
 * Filter chips on the Discover page (from the Figma design).
 * Each chip turns into query params for GET /places.
 */
export const FILTER_CHIPS = [
  { id: "food", label: "Food", params: { category: "food" } },
  { id: "cafe", label: "Coffee", params: { category: "cafe" } },
  { id: "park", label: "Parks", params: { category: "park" } },
  { id: "activity", label: "Activities", params: { category: "activity" } },
  { id: "beach", label: "Beaches", params: { category: "beach" } },
  { id: "museum", label: "Museums", params: { category: "museum" } },
  { id: "viewpoint", label: "Views", params: { category: "viewpoint" } },
  { id: "nightlife", label: "Nightlife", params: { category: "nightlife" } },
  { id: "shop", label: "Shopping", params: { category: "shop" } },
  { id: "under25", label: "Under $25", params: { max_cost: 25 }, variant: "price" },
  { id: "free", label: "Free", params: { max_cost: 0 }, variant: "price" },
];

/**
 * Click a chip on/off. The API filters by one category at a time, so picking
 * a category chip turns off the other category chips. Price chips work the same way.
 */
export function toggleChip(activeIds, id) {
  if (activeIds.includes(id)) return activeIds.filter((x) => x !== id);
  const chip = FILTER_CHIPS.find((c) => c.id === id);
  if (!chip) return activeIds;
  const sameKind = FILTER_CHIPS.filter((c) => (c.variant ?? "category") === (chip.variant ?? "category")).map(
    (c) => c.id
  );
  return [...activeIds.filter((x) => !sameKind.includes(x)), id];
}

/** Combine the active chips into one params object for the API. */
export function chipsToParams(activeIds) {
  const params = {};
  for (const chip of FILTER_CHIPS) {
    if (!activeIds.includes(chip.id)) continue;
    for (const [key, value] of Object.entries(chip.params)) {
      // Two price chips: keep the stricter (lower) limit.
      if (key === "max_cost" && params.max_cost != null) {
        params.max_cost = Math.min(params.max_cost, value);
      } else {
        params[key] = value;
      }
    }
  }
  return params;
}

/** 0 -> "Free", 12 -> "$12", 12.5 -> "$12.50". */
export function formatCost(value) {
  const n = Number(value ?? 0);
  if (!n) return "Free";
  return Number.isInteger(n) ? `$${n}` : `$${n.toFixed(2)}`;
}

/** "Park · Gardens" */
export function placeSubtitle(place) {
  const category = CATEGORY_LABELS[place?.category] ?? "Place";
  const sub = place?.subcategory;
  // Skip "Beach · Beach" when the subcategory just repeats the category.
  return sub && sub.toLowerCase() !== category.toLowerCase() ? `${category} · ${sub}` : category;
}

// Photos from our Figma designs, keyed by place name.
const LOCAL_PHOTOS = {
  "balboa park": "/images/places/balboa-park.jpg",
  "better buzz coffee": "/images/places/better-buzz-coffee.jpg",
  "sunset cliffs": "/images/places/sunset-cliffs.jpg",
  "the prado": "/images/places/the-prado.jpg",
  "japanese friendship garden": "/images/places/japanese-friendship-garden.jpg",
};

/**
 * Photo URL for a place, or null (then the UI shows a colored tile).
 * Only http(s) and local paths are allowed, so a bad image_url in the
 * database can't inject a "javascript:" URL.
 */
export function placeImage(place) {
  const url = place?.image_url;
  if (url && /^(https?:\/\/|\/)/i.test(url)) return url;
  return LOCAL_PHOTOS[place?.name?.trim().toLowerCase()] ?? null;
}

// Fallback tile colors per category (Tailwind classes).
export const CATEGORY_TILE = {
  food: "bg-orange-100 text-orange-700",
  cafe: "bg-amber-100 text-amber-800",
  park: "bg-emerald-100 text-emerald-700",
  shop: "bg-pink-100 text-pink-700",
  activity: "bg-sky-100 text-sky-700",
  museum: "bg-indigo-100 text-indigo-700",
  viewpoint: "bg-violet-100 text-violet-700",
  beach: "bg-cyan-100 text-cyan-700",
  nightlife: "bg-fuchsia-100 text-fuchsia-700",
  other: "bg-muted text-muted-foreground",
};

/** The name to show for a place: its live Google name or our own (the backend sends display_name). */
export function placeName(place) {
  return place?.display_name || place?.name || "Place";
}

const PRICE_LEVELS = {
  PRICE_LEVEL_FREE: "Free",
  PRICE_LEVEL_INEXPENSIVE: "Inexpensive ($)",
  PRICE_LEVEL_MODERATE: "Moderate ($$)",
  PRICE_LEVEL_EXPENSIVE: "Expensive ($$$)",
  PRICE_LEVEL_VERY_EXPENSIVE: "Very expensive ($$$$)",
};

/** Google's price level as words, or null when it isn't one we know. */
export function priceLevelText(level) {
  return PRICE_LEVELS[level] ?? null;
}

export const GOOGLE_ATTRIBUTION = "Google Maps";

const GOOGLE_PLACE_ID = /^[A-Za-z0-9_-]{10,256}$/; // the same rule as the backend

/** Is this a plausible Google place id? (Checked before any API call.) */
export function isGooglePlaceId(value) {
  return typeof value === "string" && GOOGLE_PLACE_ID.test(value);
}

/**
 * A Google Maps link for a place: Google's own link when we have one, otherwise a
 * search for our place's name (or its coordinates). No API key needed.
 */
export function googleMapsUrl(place) {
  if (!place) return null;
  if (place.maps_url) return place.maps_url;
  const name = place.name?.trim();
  let query = null;
  if (name) query = [name, place.city || "San Diego"].join(", ");
  else if (place.latitude != null && place.longitude != null) query = `${place.latitude},${place.longitude}`;
  return query ? `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}` : null;
}

/** Link to a place page: `{ id }` for one of ours, `{ google }` for a live Google place. */
export function placeHref({ id, google }) {
  return google ? `/place?google=${encodeURIComponent(google)}` : `/place?id=${encodeURIComponent(id)}`;
}
