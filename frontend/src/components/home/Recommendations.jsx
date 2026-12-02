"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowRight, Bookmark, Check, MapPin, Plus, Star } from "lucide-react";
import { Button, buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import GoogleAttribution from "@/components/places/GoogleAttribution";
import PlaceCard from "@/components/places/PlaceCard";
import { bookmarksApi, getErrorMessage, placesApi } from "@/api/api";
import { useAuth } from "@/context/AuthContext";
import { ALREADY_IN_TRIP, addPlaceToActiveTrip } from "@/lib/activeTrip";
import { discoverHref, isEmptyIntent, summarizeIntent } from "@/lib/intent";
import { CATEGORY_LABELS, formatCost, placeHref, placeName } from "@/lib/places";

/** Inline results under the home-page prompt: what we understood, ranked places, and why. */
export default function Recommendations({ result, loading, error, planning = false, planError = "" }) {
  const { isAuthenticated } = useAuth();
  const [status, setStatus] = useState("");
  if (!loading && !error && !result) return null;
  const summary = summarizeIntent(result?.intent);
  const fromGoogle = result?.results_source === "google";

  return (
    <section aria-labelledby="recommendations-title" className="mx-auto w-full max-w-3xl px-4 pt-12 sm:px-6">
      <h2 id="recommendations-title" className="font-heading text-2xl font-semibold sm:text-3xl">
        Recommended for you
      </h2>

      <div aria-live="polite">
        {loading && (
          <div aria-busy="true" className="mt-4 space-y-3">
            <Skeleton className="h-24" />
            <Skeleton className="h-24" />
            <Skeleton className="h-24" />
          </div>
        )}

        {error && !loading && (
          <p role="alert" className="mt-4 rounded-xl border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">
            {error}
          </p>
        )}

        {result && !loading && (
          <>
            {isEmptyIntent(result.intent) && result.results.length > 0 ? (
              <p className="mt-2 text-muted-foreground">We couldn&apos;t pick out details, so here are popular spots.</p>
            ) : (
              summary && <p className="mt-2 text-muted-foreground">{summary}</p>
            )}
            {planning && (
              <p role="status" className="mt-3 rounded-xl bg-brand-soft p-3 text-sm font-medium text-brand">
                Planning your day…
              </p>
            )}
            {planError && (
              <p role="alert" className="mt-3 rounded-xl border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">
                {planError}
              </p>
            )}
            {!isAuthenticated && result.results.length > 0 && (
              <Link href="/login" className={buttonVariants({ className: "mt-3" })}>
                Log in to plan your day
                <ArrowRight aria-hidden="true" />
              </Link>
            )}
            {status && (
              <p role="status" className="mt-3 rounded-xl bg-brand-soft p-3 text-sm text-brand">
                {status}
              </p>
            )}
            {result.results.length === 0 ? (
              <p className="mt-4 rounded-xl border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
                We couldn&apos;t find places for that yet. Try Discover to browse everything.
              </p>
            ) : (
              <ol className="mt-4 space-y-3">
                {result.results.map((item) =>
                  item.kind === "google" ? (
                    <li key={item.google.google_place_id}>
                      <GoogleResultCard item={item} onStatus={setStatus} />
                    </li>
                  ) : (
                    <li key={item.place.id}>
                      <PlaceCard place={item.place} />
                      {item.reasons?.length > 0 && (
                        <p className="mt-1 px-3 text-xs text-muted-foreground">{item.reasons.join(" · ")}</p>
                      )}
                    </li>
                  )
                )}
              </ol>
            )}
            <div className="mt-5 flex flex-col items-start gap-2 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-xs text-muted-foreground">
                {fromGoogle ? (
                  <>
                    Results from Google Maps <GoogleAttribution className="ml-0" />
                  </>
                ) : (
                  "Showing our curated picks"
                )}
              </p>
              <Link href={discoverHref(result.intent)} className={buttonVariants({ variant: "outline" })}>
                See more in Discover
                <ArrowRight aria-hidden="true" />
              </Link>
            </div>
          </>
        )}
      </div>
    </section>
  );
}

/** A live Google result. Saving (Add to Trip / Bookmark) first stores our minimal row for it. */
function GoogleResultCard({ item, onStatus }) {
  const { isAuthenticated } = useAuth();
  const g = item.google;
  const [busy, setBusy] = useState(false);
  const [added, setAdded] = useState(false);
  const [bookmarked, setBookmarked] = useState(false);
  const name = g.name || "Google place";

  async function act(job) {
    setBusy(true);
    try {
      await job((await placesApi.saveGoogle(g.google_place_id)).data);
    } catch (err) {
      onStatus(getErrorMessage(err, "Something went wrong. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  const add = () =>
    act(async (place) => {
      const { alreadyInTrip } = await addPlaceToActiveTrip(place);
      setAdded(true);
      onStatus(alreadyInTrip ? ALREADY_IN_TRIP : `${placeName(place)} was added to your trip.`);
    });
  const bookmark = () =>
    act(async (place) => {
      await bookmarksApi.create(place.id);
      setBookmarked(true);
      onStatus(`Bookmarked ${placeName(place)}.`);
    });

  return (
    <article className="rounded-xl border border-border bg-card p-3 sm:p-4">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <h3 className="font-heading text-base font-semibold">
            <Link href={placeHref({ google: g.google_place_id })} className="hover:underline focus-visible:underline">
              {name}
            </Link>
            <GoogleAttribution />
          </h3>
          <p className="text-sm text-muted-foreground">{g.primary_type_display ?? CATEGORY_LABELS[g.category]}</p>
          {g.address && (
            <p className="mt-0.5 flex items-center gap-1 text-sm text-muted-foreground">
              <MapPin aria-hidden="true" className="size-3.5 shrink-0" />
              <span className="truncate">{g.address}</span>
            </p>
          )}
          <p className="mt-1 flex flex-wrap items-center gap-x-3 text-sm">
            {g.rating != null && (
              <span className="flex items-center gap-1">
                <Star aria-hidden="true" className="size-3.5 fill-amber-400 text-amber-400" />
                {g.rating.toFixed(1)}
                {g.rating_count != null && <span className="text-muted-foreground">({g.rating_count.toLocaleString()})</span>}
              </span>
            )}
            {g.open_now != null && <span className={g.open_now ? "text-success" : "text-muted-foreground"}>{g.open_now ? "Open now" : "Closed now"}</span>}
            <span className="text-muted-foreground">
              About {formatCost(g.estimated_cost)}
              {g.cost_is_estimate && " (our estimate)"}
            </span>
          </p>
        </div>
        {isAuthenticated && (
          <div className="flex shrink-0 flex-col items-end gap-2 sm:flex-row">
            <Button variant="ghost" size="icon" onClick={bookmark} disabled={busy || bookmarked} aria-label={bookmarked ? `${name} is bookmarked` : `Bookmark ${name}`}>
              <Bookmark />
            </Button>
            <Button
              variant={added ? "secondary" : "outline"}
              size="sm"
              disabled={busy || added}
              onClick={add}
              className="border-brand/40 text-brand"
              aria-label={added ? `${name} is in your trip` : `Add ${name} as a stop`}
            >
              {added ? <Check aria-hidden="true" /> : <Plus aria-hidden="true" />}
              {added ? "Added" : "Add Stop"}
            </Button>
          </div>
        )}
      </div>
      {item.reasons?.length > 0 && <p className="mt-2 text-xs text-muted-foreground">{item.reasons.join(" · ")}</p>}
    </article>
  );
}
