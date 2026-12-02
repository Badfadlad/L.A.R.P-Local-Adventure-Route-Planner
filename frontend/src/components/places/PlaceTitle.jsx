import { GOOGLE_ATTRIBUTION, placeName } from "@/lib/places";
import GoogleAttribution from "./GoogleAttribution";

/**
 * A place's name. For a saved Google place it is the live name (or "Google place"),
 * linked to Google Maps, followed by the "Google Maps" credit.
 */
export default function PlaceTitle({ place }) {
  const name = placeName(place);
  if (place?.attribution !== GOOGLE_ATTRIBUTION) return name;
  return (
    <>
      {place.maps_url ? (
        <a href={place.maps_url} target="_blank" rel="noopener noreferrer" className="hover:underline">
          {name}
        </a>
      ) : (
        name
      )}
      <GoogleAttribution />
    </>
  );
}
