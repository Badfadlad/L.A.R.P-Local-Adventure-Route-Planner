/**
 * Helpers for the home-page recommendations: a one-line summary of what the backend
 * understood, and the matching Discover link. The prompt is parsed on the server
 * (POST /recommendations); nothing here interprets the text.
 */

import { CATEGORY_LABELS, toggleChip } from "@/lib/places";

const titleCase = (word) => word.charAt(0).toUpperCase() + word.slice(1);

// Which Discover chip to open for a category. Parks first, as the page always did.
const CHIP_FOR_CATEGORY = {
  park: "park",
  food: "food",
  cafe: "cafe",
  beach: "beach",
  activity: "activity",
  museum: "museum",
  viewpoint: "viewpoint",
  nightlife: "nightlife",
  shop: "shop",
};
const CHIP_PRIORITY = ["park", "food", "cafe", "beach", "activity", "museum", "viewpoint", "nightlife", "shop"];

/** "North Park · Food, Museum · Dinner · Romantic · Under $70" */
export function summarizeIntent(intent) {
  if (!intent) return "";
  const parts = [];
  if (intent.area) parts.push(intent.area);
  if (intent.categories?.length) parts.push(intent.categories.map((c) => CATEGORY_LABELS[c] ?? titleCase(c)).join(", "));
  if (intent.keywords?.length) parts.push(intent.keywords.map(titleCase).join(", "));
  if (intent.meal) parts.push(titleCase(intent.meal));
  if (intent.vibe?.length) parts.push(intent.vibe.map(titleCase).join(", "));
  if (intent.budget_total === 0) parts.push("Free");
  else if (intent.budget_total != null) parts.push(`Under $${Number(intent.budget_total)}`);
  if (intent.party_size > 1) parts.push(`${intent.party_size} people`);
  return parts.join(" · ");
}

/** { chips, budget } for the "See more in Discover" link. */
export function discoverParams(intent) {
  let chips = [];
  const wanted = CHIP_PRIORITY.find((id) => intent?.categories?.some((c) => CHIP_FOR_CATEGORY[c] === id));
  if (wanted) chips = toggleChip(chips, wanted);
  const budget = intent?.budget_total > 0 ? intent.budget_total : null;
  if (intent?.budget_total === 0) chips = toggleChip(chips, "free");
  return { chips, budget };
}

export function discoverHref(intent) {
  const { chips, budget } = discoverParams(intent);
  const params = new URLSearchParams();
  if (chips.length) params.set("chips", chips.join(","));
  if (budget) params.set("budget", String(budget));
  return `/discover${params.size ? `?${params}` : ""}`;
}

/** True when the backend picked out nothing from the prompt (e.g. "purple elephant quantum lasagna"). */
export function isEmptyIntent(intent) {
  if (!intent) return false;
  return (
    !intent.area &&
    !intent.categories?.length &&
    !intent.keywords?.length &&
    !intent.meal &&
    !intent.vibe?.length &&
    intent.budget_total == null &&
    !(intent.party_size > 1) &&
    !intent.date &&
    !intent.start_time &&
    !intent.end_time &&
    !intent.transport_mode &&
    !intent.open_now
  );
}
