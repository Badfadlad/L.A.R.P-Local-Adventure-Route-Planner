"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { bookmarksApi, getErrorMessage, placesApi, reviewsApi } from "@/api/api";
import { useAuth } from "@/context/AuthContext";
import { ALREADY_IN_TRIP, addPlaceToActiveTrip } from "@/lib/activeTrip";
import RequireLogin from "@/components/RequireLogin";
import { CATEGORY_LABELS, googleMapsUrl, isGooglePlaceId, placeName, priceLevelText } from "@/lib/places";
import PlaceDetails from "./PlaceDetails";
import StarRating from "@/components/profile/StarRating";

/**
 * Add to Trip / Bookmark for a place page. `resolvePlace` returns the place row to use
 * (for a Google place it first saves a minimal row of ours).
 */
function useSavedActions(resolvePlace, knownPlaceId) {
  const router = useRouter();
  const { isAuthenticated } = useAuth();
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [added, setAdded] = useState(false);
  const [bookmarkId, setBookmarkId] = useState(null);

  useEffect(() => {
    if (!isAuthenticated || !knownPlaceId) return;
    let cancelled = false;
    bookmarksApi
      .list({ liveNames: false })
      .then(({ data }) => {
        const existing = data.find((b) => b.place_id === knownPlaceId);
        if (!cancelled && existing) setBookmarkId(existing.id);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [isAuthenticated, knownPlaceId]);

  async function run(job) {
    if (!isAuthenticated) {
      router.push("/login");
      return;
    }
    setBusy(true);
    try {
      await job();
    } catch (err) {
      setStatus(getErrorMessage(err, "Something went wrong. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  const onAdd = () =>
    run(async () => {
      const place = await resolvePlace();
      const { alreadyInTrip } = await addPlaceToActiveTrip(place);
      setAdded(true);
      setStatus(alreadyInTrip ? ALREADY_IN_TRIP : `${placeName(place)} was added to your trip.`);
    });

  const onBookmark = () =>
    run(async () => {
      if (bookmarkId) {
        await bookmarksApi.remove(bookmarkId);
        setBookmarkId(null);
        setStatus("Removed from your bookmarks.");
        return;
      }
      const place = await resolvePlace();
      const { data } = await bookmarksApi.create(place.id);
      setBookmarkId(data.id);
      setStatus(`Bookmarked ${placeName(place)}.`);
    });

  return { status, busy, added, bookmarked: bookmarkId != null, onAdd, onBookmark };
}

/** /place?id=N: one of our own places (or a saved Google place, shown with its credit). */
export function LocalPlacePage({ id }) {
  const [place, setPlace] = useState(null);
  const [reviews, setReviews] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    Promise.all([placesApi.get(id), reviewsApi.forPlace(id).catch(() => ({ data: [] }))])
      .then(([placeRes, reviewRes]) => {
        if (cancelled) return;
        setPlace(placeRes.data);
        setReviews(reviewRes.data);
      })
      .catch((err) => !cancelled && setError(getErrorMessage(err, "We couldn't find that place.")))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [id]);

  const actions = useSavedActions(useCallback(async () => place, [place]), place?.id);
  const google = place?.source === "google";
  const view = place && {
    name: placeName(place),
    google,
    available: true,
    categoryLabel: CATEGORY_LABELS[place.category] ?? place.category,
    address: place.address,
    rating: place.average_rating,
    ratingCount: place.review_count,
    cost: place.estimated_cost,
    costIsEstimate: place.cost_is_estimate,
    description: place.description,
    mapsUrl: googleMapsUrl(place),
    latitude: place.latitude,
    longitude: place.longitude,
    place,
  };

  return (
    <PlaceDetails view={view} loading={loading} error={error} {...actions}>
      <section aria-labelledby="reviews-title" className="space-y-3">
        <h2 id="reviews-title" className="text-xl font-semibold">
          Reviews
        </h2>
        {reviews.length === 0 ? (
          <p className="text-sm text-muted-foreground">No reviews yet.</p>
        ) : (
          <ul className="space-y-3">
            {reviews.map((r) => (
              <li key={r.id} className="space-y-1 rounded-xl border border-border p-3">
                <StarRating value={r.rating} readOnly size="sm" />
                {r.comment && <p className="text-sm">{r.comment}</p>}
              </li>
            ))}
          </ul>
        )}
      </section>
    </PlaceDetails>
  );
}

/** /place?google=ID: live Google details (login required, see PlaceRoute). */
export function GooglePlacePage({ placeId }) {
  const [details, setDetails] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    placesApi
      .googleDetails(placeId)
      .then(({ data }) => !cancelled && setDetails(data))
      .catch((err) => !cancelled && setError(getErrorMessage(err, "We couldn't load that place.")))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [placeId]);

  // Saving makes (or finds) our minimal row for this Google place; the existing APIs take it from there.
  const actions = useSavedActions(
    useCallback(async () => (await placesApi.saveGoogle(placeId)).data, [placeId]),
    details?.local_place_id
  );
  const view = details && {
    name: details.name,
    google: true,
    available: details.available,
    categoryLabel: details.primary_type_display ?? CATEGORY_LABELS[details.category],
    address: details.address,
    rating: details.rating,
    ratingCount: details.rating_count,
    priceText: priceLevelText(details.price_level),
    cost: details.estimated_cost,
    costIsEstimate: details.cost_is_estimate,
    hours: details.weekday_descriptions,
    website: details.website_uri,
    mapsUrl: details.maps_url,
    photo: details.photo,
    latitude: details.latitude,
    longitude: details.longitude,
    googlePlaceId: details.google_place_id,
  };

  return <PlaceDetails view={view} loading={loading} error={error} {...actions} />;
}

/**
 * The one place page: /place?id=N for ours, /place?google=ID for Google (login required).
 * Like /plan?trip=N it reads the URL query, so the page itself stays a plain static route.
 */
export default function PlaceRoute() {
  const params = useSearchParams();
  const google = params.get("google");
  const id = params.get("id");
  if (google !== null) {
    if (!isGooglePlaceId(google)) return <PlaceDetails view={null} error="That doesn't look like a valid place link." />;
    return (
      <RequireLogin message="Log in to see place details from Google Maps.">
        <GooglePlacePage placeId={google} />
      </RequireLogin>
    );
  }
  if (!/^[0-9]+$/.test(id ?? "")) return <PlaceDetails view={null} error="We couldn't find that place." />;
  return <LocalPlacePage id={id} />;
}
