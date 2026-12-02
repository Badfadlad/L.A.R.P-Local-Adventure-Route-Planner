/**
 * Loads the Google Maps JavaScript API once, in the browser only.
 *
 * - The browser key comes from GET /config/public (never from the build).
 * - The loader is Google's "dynamic library import" bootstrap, ported here (no inline HTML
 *   script). It is installed exactly once; every map shares the same cached promise.
 * - Anything that goes wrong gives a typed status, and the page falls back to the built-in map:
 *     missing_key   no browser key is configured
 *     config_error  /config/public could not be read
 *     load_error    the Google script did not load
 *     auth_error    Google rejected the key or referrer (window.gm_authFailure), even after mount
 */

import { configApi } from "@/api/api";

export const MAPS_VERSION = "weekly";
export const BOOTSTRAP_CALLBACK = "__ib__";

export class MapsUnavailableError extends Error {
  constructor(status) {
    super(`Google Maps unavailable: ${status}`);
    this.name = "MapsUnavailableError";
    this.status = status;
  }
}

let configPromise = null;
let loadPromise = null;
let failureStatus = null;
const subscribers = new Set();

/** The public config ({ maps_browser_key }), fetched once. */
export function getMapsConfig() {
  if (!configPromise) {
    configPromise = Promise.resolve()
      .then(() => configApi.public())
      .then((response) => response.data);
  }
  return configPromise;
}

/** Call `callback(status)` if Google rejects the key after maps are on the page. */
export function onMapsFailure(callback) {
  subscribers.add(callback);
  if (failureStatus) callback(failureStatus);
  return () => subscribers.delete(callback);
}

function fail(status) {
  if (failureStatus) return;
  failureStatus = status;
  for (const callback of [...subscribers]) callback(status);
}

/**
 * Google's official bootstrap, as readable code. It defines google.maps.importLibrary, which
 * loads the script on first use and then hands over to Google's own implementation.
 */
function installBootstrap({ key, v }) {
  const google = (window.google ||= {});
  const maps = (google.maps ||= {});
  if (maps.importLibrary) return; // it only loads once: never install it twice

  const libraries = new Set();
  let scriptPromise = null;

  const loadScript = () =>
    (scriptPromise ||= new Promise((resolve, reject) => {
      const params = new URLSearchParams({ key, v, libraries: [...libraries].join(","), callback: `google.maps.${BOOTSTRAP_CALLBACK}` });
      const script = document.createElement("script");
      script.src = `https://maps.googleapis.com/maps/api/js?${params}`;
      script.async = true;
      script.nonce = document.querySelector("script[nonce]")?.nonce || "";
      script.onerror = () => {
        scriptPromise = null;
        reject(new Error("The Google Maps JavaScript API could not load."));
      };
      maps[BOOTSTRAP_CALLBACK] = resolve;
      document.head.append(script);
    }));

  maps.importLibrary = (name, ...rest) => {
    libraries.add(name);
    return loadScript().then(() => maps.importLibrary(name, ...rest));
  };
}

async function load() {
  let config;
  try {
    config = await getMapsConfig();
  } catch {
    configPromise = null; // a failed config read may be retried later
    loadPromise = null;
    throw new MapsUnavailableError("config_error");
  }
  const key = config?.maps_browser_key;
  if (!key) throw new MapsUnavailableError("missing_key");

  window.gm_authFailure = () => fail("auth_error");
  installBootstrap({ key, v: MAPS_VERSION });
  try {
    // core: LatLngBounds. maps: Map, InfoWindow, Polyline. marker: AdvancedMarkerElement, PinElement.
    // geometry: encoding.decodePath (for Google route lines).
    const [core, maps, marker, geometry] = await Promise.all([
      window.google.maps.importLibrary("core"),
      window.google.maps.importLibrary("maps"),
      window.google.maps.importLibrary("marker"),
      window.google.maps.importLibrary("geometry"),
    ]);
    if (failureStatus) throw new MapsUnavailableError(failureStatus);
    return { core, maps, marker, geometry };
  } catch (error) {
    throw error instanceof MapsUnavailableError ? error : new MapsUnavailableError("load_error");
  }
}

/** Resolves to { core, maps, marker, geometry } (the imported libraries), or rejects with a MapsUnavailableError. */
export function loadGoogleMaps() {
  if (typeof window === "undefined") return Promise.reject(new MapsUnavailableError("load_error"));
  if (failureStatus) return Promise.reject(new MapsUnavailableError(failureStatus));
  if (!loadPromise) loadPromise = load();
  return loadPromise;
}

/** For tests only: forget everything so each test starts clean. */
export function resetGoogleMapsForTests() {
  configPromise = null;
  loadPromise = null;
  failureStatus = null;
  subscribers.clear();
  if (typeof window !== "undefined") {
    delete window.gm_authFailure;
    delete window.google;
  }
}
