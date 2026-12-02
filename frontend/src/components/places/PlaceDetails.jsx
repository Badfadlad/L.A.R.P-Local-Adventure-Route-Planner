"use client";

import { Bookmark, BookmarkCheck, Check, ExternalLink, Globe, MapPin, Plus, Star } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { formatCost } from "@/lib/places";
import MapPanel from "@/components/maps/MapPanel";
import GoogleAttribution from "./GoogleAttribution";
import PlaceImage from "./PlaceImage";

/**
 * One place page for both kinds of place. The container passes a normalized `view`:
 * { name, google, available, categoryLabel, address, rating, ratingCount, priceText,
 *   cost, costIsEstimate, hours[], website, mapsUrl, photo, description, place }.
 * Google data is shown live and never stored by the page.
 */
export default function PlaceDetails({ view, loading, error, status, busy, added, bookmarked, onAdd, onBookmark, children }) {
  if (loading) {
    return (
      <main className="mx-auto w-full max-w-3xl space-y-4 px-4 py-10" aria-busy="true">
        <Skeleton className="h-10 w-72" />
        <Skeleton className="h-64 w-full" />
      </main>
    );
  }
  if (error || !view) {
    return (
      <main className="mx-auto w-full max-w-3xl px-4 py-10">
        <p role="alert" className="text-destructive">
          {error || "We couldn't find that place."}
        </p>
      </main>
    );
  }

  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-4 py-8 sm:px-6 md:py-12">
      <div>
        {view.categoryLabel && <p className="text-sm font-medium text-brand">{view.categoryLabel}</p>}
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">{view.name}</h1>
          {/* A sibling of the heading, so the heading's own name stays exactly the place name. */}
          {view.google && <GoogleAttribution className="ml-0 text-xs" />}
        </div>
        {view.address && (
          <p className="mt-1 flex items-center gap-1.5 text-muted-foreground">
            <MapPin aria-hidden="true" className="size-4 shrink-0" />
            {view.address}
          </p>
        )}
      </div>

      <p role="status" aria-live="polite" className={status ? "rounded-xl bg-brand-soft p-3 text-sm text-brand" : "sr-only"}>
        {status}
      </p>

      {view.google && !view.available && (
        <p className="rounded-xl border border-dashed border-border p-4 text-sm text-muted-foreground">
          Live details from Google aren&apos;t available right now. You can still open this place in Google Maps.
        </p>
      )}

      {view.photo ? (
        <figure className="space-y-2">
          {/* eslint-disable-next-line @next/next/no-img-element -- a short-lived Google photo URL */}
          <img src={view.photo.uri} alt={view.name} className="max-h-96 w-full rounded-2xl object-cover" />
          <figcaption className="text-xs text-muted-foreground">
            Photo:{" "}
            {view.photo.attributions.length === 0 && <GoogleAttribution className="ml-0" />}
            {view.photo.attributions.map((a, i) => (
              <span key={`${a.display_name}-${i}`}>
                {i > 0 && ", "}
                {a.uri ? (
                  <a href={a.uri} target="_blank" rel="noopener noreferrer" className="underline">
                    {a.display_name ?? "Contributor"}
                  </a>
                ) : (
                  (a.display_name ?? "Contributor")
                )}
              </span>
            ))}
          </figcaption>
        </figure>
      ) : (
        !view.google && view.place && <PlaceImage place={view.place} className="h-56 w-full sm:h-72" />
      )}

      {view.description && <p>{view.description}</p>}

      {/* A small map when we have coordinates. If it can't load, the details and actions still work. */}
      {view.latitude != null && view.longitude != null && (
        <div className="h-56 empty:hidden sm:h-64">
          <MapPanel
            mode="single"
            ariaLabel={`Map showing ${view.name}`}
            places={[
              {
                id: view.place?.id ?? view.googlePlaceId ?? "this-place",
                display_name: view.name,
                latitude: view.latitude,
                longitude: view.longitude,
                source: view.google ? "google" : "local",
                maps_url: view.mapsUrl,
              },
            ]}
          />
        </div>
      )}

      <dl className="grid gap-3 text-sm sm:grid-cols-2">
        {view.rating != null && (
          <Fact label="Rating">
            <Star aria-hidden="true" className="mr-1 inline size-4 fill-amber-400 text-amber-400" />
            {Number(view.rating).toFixed(1)}
            {view.ratingCount != null && <span className="text-muted-foreground"> ({view.ratingCount.toLocaleString()} ratings)</span>}
          </Fact>
        )}
        {view.priceText && <Fact label="Price level">{view.priceText}</Fact>}
        {view.cost != null && (
          <Fact label="Estimated cost per person">
            {formatCost(view.cost)}
            {view.costIsEstimate && <span className="text-muted-foreground"> (our estimate)</span>}
          </Fact>
        )}
        {view.hours?.length > 0 && (
          <Fact label="Hours">
            <ul className="space-y-0.5">
              {view.hours.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </Fact>
        )}
        {view.website && (
          <Fact label="Website">
            <a href={view.website} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-brand underline">
              <Globe aria-hidden="true" className="size-4" />
              Visit website
            </a>
          </Fact>
        )}
      </dl>

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={onAdd} disabled={busy || added} size="lg">
          {added ? <Check aria-hidden="true" /> : <Plus aria-hidden="true" />}
          {added ? "In your trip" : "Add to Trip"}
        </Button>
        <Button variant="outline" size="lg" onClick={onBookmark} disabled={busy} aria-pressed={bookmarked}>
          {bookmarked ? <BookmarkCheck aria-hidden="true" /> : <Bookmark aria-hidden="true" />}
          {bookmarked ? "Bookmarked" : "Bookmark"}
        </Button>
        {view.mapsUrl && (
          <a
            href={view.mapsUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 text-sm font-medium text-brand underline"
          >
            <ExternalLink aria-hidden="true" className="size-4" />
            Open in Google Maps
          </a>
        )}
      </div>

      {view.google && <p className="text-xs text-muted-foreground">Place data from <GoogleAttribution className="ml-0" />.</p>}

      {children}
    </main>
  );
}

function Fact({ label, children }) {
  return (
    <div>
      <dt className="text-xs font-medium tracking-wider text-muted-foreground uppercase">{label}</dt>
      <dd className="mt-0.5">{children}</dd>
    </div>
  );
}
