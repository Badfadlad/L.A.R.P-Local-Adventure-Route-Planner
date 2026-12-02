"use client";

import { useState } from "react";
import { Plus, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import GoogleAttribution from "@/components/places/GoogleAttribution";
import { getErrorMessage, placesApi, recommendationsApi } from "@/api/api";
import { isInTrip, itemRef, loadSuggestions, saveSuggestions } from "@/lib/planMyDay";
import { CATEGORY_LABELS, formatCost } from "@/lib/places";
import { sanitizeText } from "@/lib/validation";

/** One result's display: name, kind and our cost estimate. */
function describe(item) {
  if (item.kind === "google") {
    const g = item.google;
    return { name: g.name || "Google place", kind: g.primary_type_display ?? CATEGORY_LABELS[g.category], cost: g.estimated_cost, google: true };
  }
  const p = item.place;
  return { name: p.name, kind: CATEGORY_LABELS[p.category] ?? "Place", cost: p.estimated_cost, google: false };
}

/**
 * "Add a stop" in the Route Builder: the unused results from the home-page prompt, and a
 * search box that asks POST /recommendations. `addStop(placeId)` adds the stop and reloads the trip.
 */
export default function AddStopPanel({ trip, addStop, disabled = false }) {
  const [suggestions, setSuggestions] = useState(() => loadSuggestions(trip.id));
  const [query, setQuery] = useState("");
  const [results, setResults] = useState(null);
  const [searching, setSearching] = useState(false);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState("");

  async function search(e) {
    e.preventDefault();
    const clean = sanitizeText(query, 300);
    if (!clean) return;
    setSearching(true);
    setError("");
    try {
      const { data } = await recommendationsApi.create(clean);
      setResults(data);
    } catch (err) {
      setError(getErrorMessage(err, "We couldn't search right now. Please try again."));
    } finally {
      setSearching(false);
    }
  }

  async function add(item) {
    const key = JSON.stringify(itemRef(item));
    setBusy(key);
    setError("");
    try {
      const placeId = item.kind === "google" ? (await placesApi.saveGoogle(item.google.google_place_id)).data.id : item.place.id;
      if (!(await addStop(placeId))) return; // the Route Builder shows the error
      const rest = suggestions.filter((s) => JSON.stringify(itemRef(s)) !== key);
      setSuggestions(rest);
      saveSuggestions(trip.id, rest);
    } catch (err) {
      setError(getErrorMessage(err, "We couldn't add that stop. Please try again."));
    } finally {
      setBusy(null);
    }
  }

  const shownSuggestions = suggestions.filter((item) => !isInTrip(item, trip));
  const shownResults = (results?.results ?? []).filter((item) => !isInTrip(item, trip));

  function list(items, label) {
    return (
      <ul aria-label={label} className="space-y-2">
        {items.map((item) => {
          const d = describe(item);
          const key = JSON.stringify(itemRef(item));
          return (
            <li key={key} className="flex items-center justify-between gap-3 rounded-xl border border-border p-2.5 text-sm">
              <div className="min-w-0">
                <p className="truncate font-medium">
                  {d.name}
                  {d.google && <GoogleAttribution />}
                </p>
                <p className="text-xs text-muted-foreground">
                  {d.kind} · {formatCost(d.cost)}
                </p>
              </div>
              <Button size="sm" variant="outline" onClick={() => add(item)} disabled={disabled || busy !== null} aria-label={`Add ${d.name}`}>
                <Plus aria-hidden="true" />
                Add
              </Button>
            </li>
          );
        })}
      </ul>
    );
  }

  return (
    <section aria-labelledby="add-stop-title" className="space-y-3 border-t border-border pt-4">
      <h3 id="add-stop-title" className="font-heading text-base font-semibold">
        Add a stop
      </h3>
      {shownSuggestions.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Suggestions</p>
          {list(shownSuggestions, "Suggestions")}
        </div>
      )}
      <form onSubmit={search} className="flex gap-2">
        <Input
          type="search"
          aria-label="Search for a stop"
          placeholder="Tacos, a museum, a sunset view..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          maxLength={300}
        />
        <Button type="submit" variant="secondary" disabled={searching}>
          <Search aria-hidden="true" />
          {searching ? "Searching..." : "Search"}
        </Button>
      </form>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      {results &&
        (shownResults.length === 0 ? (
          <p className="text-sm text-muted-foreground">No new places found. Try other words.</p>
        ) : (
          list(shownResults, "Search results")
        ))}
    </section>
  );
}
