"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import PlaceCard from "@/components/places/PlaceCard";
import { discoverHref, summarizeIntent } from "@/lib/intent";

/** Inline results under the home-page prompt: what we understood, ranked places, and why. */
export default function Recommendations({ result, loading, error }) {
  if (!loading && !error && !result) return null;
  const summary = summarizeIntent(result?.intent);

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
            {summary && <p className="mt-2 text-muted-foreground">{summary}</p>}
            {result.results.length === 0 ? (
              <p className="mt-4 rounded-xl border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
                We couldn&apos;t find places for that yet. Try Discover to browse everything.
              </p>
            ) : (
              <ol className="mt-4 space-y-3">
                {result.results.map(({ place, reasons }) => (
                  <li key={place.id}>
                    <PlaceCard place={place} />
                    {reasons?.length > 0 && (
                      <p className="mt-1 px-3 text-xs text-muted-foreground">{reasons.join(" · ")}</p>
                    )}
                  </li>
                ))}
              </ol>
            )}
            <div className="mt-5 flex flex-col items-start gap-2 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-xs text-muted-foreground">Results from our curated San Diego list.</p>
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
