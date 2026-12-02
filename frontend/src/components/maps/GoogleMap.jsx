"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { cn } from "cn";
import { loadGoogleMaps } from "@/lib/googleMaps";
import { SAN_DIEGO, isValidLatLng } from "@/lib/mapMarkers";

const MAP_ID = "DEMO_MAP_ID"; // advanced markers need a map id
const FIT_PADDING = 48;
const HIGHLIGHT = "#7c3aed";
const LINE_COLOR = "#2563eb";
const NO_LEGS = []; // a stable default, so an omitted prop never looks like a change

/** An error's message with any URL removed (URLs can carry a key); never the stack or the object. */
function safeMessage(error) {
  return String(error?.message ?? error).replace(/https?:\/\/\S+/g, "[url]");
}

/** Say why the built-in map is being used (the message only: never a URL or a key). */
function warnFallback(error) {
  console.warn("Map fallback:", safeMessage(error));
}

/** Decoded paths for the legs Google routed; [] if the geometry library is missing or a line is bad. */
function decodeRouteLegs(routeLegs, libs) {
  if (!libs?.geometry?.encoding?.decodePath) return [];
  const paths = [];
  for (const leg of routeLegs ?? []) {
    if (leg?.source !== "google" || typeof leg.encoded_polyline !== "string" || !leg.encoded_polyline) continue;
    try {
      const path = libs.geometry.encoding.decodePath(leg.encoded_polyline);
      if (path?.length) paths.push(path);
    } catch (error) {
      console.warn("Map route line skipped:", safeMessage(error));
    }
  }
  return paths;
}

/** A numbered pin (current PinElement API), or null if this Maps version rejects it: the default pin is used. */
function createPin(libs, label) {
  try {
    return new libs.marker.PinElement(label ? { glyphText: String(label) } : {});
  } catch (error) {
    console.warn("Map pin skipped:", safeMessage(error));
    return null;
  }
}

/** PinElement properties are set directly on the Google object. */
function setPinBackground(pin, color) {
  pin.background = color;
}

/** Is the element (or a parent) display:none? Google can't size a map there. */
function isHidden(element) {
  for (let node = element; node; node = node.parentElement) {
    if (getComputedStyle(node).display === "none") return true;
  }
  return false;
}

/**
 * A Google map with one pin per marker. Markers are { id, lat, lng, label, title, kind }.
 * `mode`: "route" numbers the pins, "single" is one place, "places" is a list (Discover).
 * Google's own controls and attribution are left alone. If anything throws, `onError` is
 * called so the page can fall back to the built-in map.
 */
export default function GoogleMap({ markers = [], routeLegs = NO_LEGS, mode = "places", highlightId = null, className, ariaLabel, onError }) {
  const boxRef = useRef(null);
  const mapRef = useRef(null);
  const infoRef = useRef(null);
  const pinsRef = useRef(new Map()); // marker id -> { marker, pin }
  const pendingFit = useRef(false);
  const linesRef = useRef([]); // the route lines currently on the map
  const observerRef = useRef(null);
  const [libs, setLibs] = useState(null);
  const errorRef = useRef(onError);
  useEffect(() => {
    errorRef.current = onError;
  });

  const valid = useMemo(() => markers.filter((m) => m && isValidLatLng(m.lat, m.lng)), [markers]);

  // Real Google route lines only: legs that are estimates never get a line.
  const paths = useMemo(() => decodeRouteLegs(routeLegs, libs), [routeLegs, libs]);

  // The libraries (the loader is shared, so this does not load anything twice).
  useEffect(() => {
    let cancelled = false;
    loadGoogleMaps()
      .then((loaded) => !cancelled && setLibs(loaded))
      .catch((error) => {
        if (cancelled) return;
        warnFallback(error);
        errorRef.current?.();
      });
    return () => {
      cancelled = true;
    };
  }, []);

  function createMap() {
    const box = boxRef.current;
    mapRef.current = new libs.maps.Map(box, {
      center: SAN_DIEGO,
      zoom: 11,
      mapId: MAP_ID,
      gestureHandling: "cooperative",
    });
    infoRef.current = new libs.maps.InfoWindow();
    if (typeof ResizeObserver !== "undefined") {
      observerRef.current = new ResizeObserver(() => {
        if (pendingFit.current && !isHidden(box)) {
          pendingFit.current = false;
          fit();
        }
      });
      observerRef.current.observe(box);
    }
  }

  // Tidy up when the map goes away.
  useEffect(() => {
    const pins = pinsRef.current;
    return () => {
      observerRef.current?.disconnect();
      for (const { marker } of pins.values()) marker.map = null;
      pins.clear();
      infoRef.current?.close();
      mapRef.current = null;
      infoRef.current = null;
    };
  }, []);

  function fit() {
    const map = mapRef.current;
    if (!map || !libs) return;
    if (isHidden(boxRef.current)) {
      pendingFit.current = true; // fit once it is shown (Google cannot measure a hidden box)
      return;
    }
    const lineCount = paths.reduce((sum, path) => sum + path.length, 0);
    if (valid.length === 0 && lineCount === 0) {
      map.setCenter(SAN_DIEGO);
      map.setZoom(11);
    } else if (valid.length === 1 && lineCount === 0) {
      map.setCenter({ lat: valid[0].lat, lng: valid[0].lng });
      map.setZoom(15);
    } else {
      const bounds = new libs.core.LatLngBounds();
      for (const m of valid) bounds.extend({ lat: m.lat, lng: m.lng });
      for (const path of paths) for (const point of path) bounds.extend(point);
      map.fitBounds(bounds, FIT_PADDING);
    }
  }

  // Keep the pins in step with the markers: remove the old ones, add the new ones, fit.
  useEffect(() => {
    if (!libs || !boxRef.current) return;
    const pins = pinsRef.current;
    try {
      if (!mapRef.current) createMap();
      for (const { marker } of pins.values()) marker.map = null;
      pins.clear();
      for (const m of valid) {
        // One marker that Google rejects must not take the whole map down.
        try {
          const pin = createPin(libs, m.label);
          const marker = new libs.marker.AdvancedMarkerElement({
            map: mapRef.current,
            position: { lat: m.lat, lng: m.lng },
            title: m.title,
            gmpClickable: true,
            ...(pin ? { content: pin } : {}), // the PinElement itself (its `element` property is deprecated)
          });
          marker.addEventListener?.("gmp-click", () => {
            try {
              const text = document.createElement("div");
              text.textContent = m.title ?? ""; // plain text: names can come from Google
              infoRef.current?.setContent(text);
              infoRef.current?.open({ map: mapRef.current, anchor: marker });
            } catch (error) {
              console.warn("Map info window failed:", safeMessage(error));
            }
          });
          pins.set(m.id, { marker, pin });
        } catch (error) {
          console.warn("Map marker skipped:", safeMessage(error));
        }
      }
      if (valid.length > 0 && pins.size === 0) throw new Error("No markers could be created");
      fit();
    } catch (error) {
      warnFallback(error); // a real failure: the page switches to the built-in map
      errorRef.current?.();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `fit` reads `valid`, which is in the list
  }, [libs, valid, paths]);

  // The route lines: replace the old ones whenever the legs change, and remove them on unmount.
  useEffect(() => {
    const lines = linesRef.current;
    for (const line of lines) line.setMap(null);
    lines.length = 0;
    if (!libs || !mapRef.current) return;
    for (const path of paths) {
      try {
        lines.push(
          new libs.maps.Polyline({ path, map: mapRef.current, strokeColor: LINE_COLOR, strokeOpacity: 0.9, strokeWeight: 4 })
        );
      } catch (error) {
        console.warn("Map route line skipped:", safeMessage(error));
      }
    }
    return () => {
      for (const line of lines) line.setMap(null);
      lines.length = 0;
    };
  }, [libs, paths, valid]);

  // Highlight the hovered place without rebuilding the pins.
  useEffect(() => {
    for (const [id, { pin }] of pinsRef.current) {
      if (!pin) continue;
      try {
        setPinBackground(pin, id === highlightId ? HIGHLIGHT : null);
      } catch (error) {
        console.warn("Map highlight skipped:", safeMessage(error));
      }
    }
  }, [highlightId, libs, valid]);

  const description = ariaLabel ?? `Google map with ${valid.length} ${valid.length === 1 ? "place" : "places"}`;
  return (
    <div
      role="region"
      aria-label={description}
      data-map-mode={mode}
      className={cn("relative h-full w-full overflow-hidden rounded-2xl border border-brand/30 bg-slate-100 dark:bg-slate-900", className)}
    >
      <div ref={boxRef} className="absolute inset-0" />
    </div>
  );
}
