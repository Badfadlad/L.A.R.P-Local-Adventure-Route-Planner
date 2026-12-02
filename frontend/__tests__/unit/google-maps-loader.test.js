import { configApi } from "@/api/api";
import {
  MapsUnavailableError,
  getMapsConfig,
  loadGoogleMaps,
  onMapsFailure,
  resetGoogleMapsForTests,
} from "@/lib/googleMaps";

jest.mock("@/api/api", () => ({ configApi: { public: jest.fn() } }));

const KEY = "browser-key-for-tests";
const libs = {
  core: { LatLngBounds: class {} },
  maps: { Map: class {}, InfoWindow: class {}, Polyline: class {} },
  geometry: { encoding: { decodePath: () => [] } },
  marker: { AdvancedMarkerElement: class {}, PinElement: class {} },
};

const requested = [];

/** Pretend to be Google: when the script tag is added, define the real importLibrary and call back. */
function fakeGoogleScript({ fail = false } = {}) {
  const added = [];
  jest.spyOn(document.head, "append").mockImplementation((script) => {
    added.push(script);
    setTimeout(() => {
      if (fail) return script.onerror();
      window.google.maps.importLibrary = async (name) => {
        requested.push(name);
        return libs[name];
      };
      window.google.maps.__ib__();
    }, 0);
  });
  return added;
}

beforeEach(() => {
  resetGoogleMapsForTests();
  requested.length = 0;
  configApi.public.mockReset();
  jest.restoreAllMocks();
});

test("the browser key is fetched once and the bootstrap runs once, however many maps load", async () => {
  configApi.public.mockResolvedValue({ data: { maps_browser_key: KEY } });
  const added = fakeGoogleScript();
  const [first, second] = await Promise.all([loadGoogleMaps(), loadGoogleMaps()]);
  const later = await loadGoogleMaps(); // e.g. after navigating to another page
  expect(first).toEqual({ core: libs.core, maps: libs.maps, marker: libs.marker, geometry: libs.geometry });
  expect(requested).toHaveLength(4); // each library once, however many maps load
  expect(second).toBe(first);
  expect(later).toBe(first);
  expect(configApi.public).toHaveBeenCalledTimes(1);
  expect(added).toHaveLength(1);
});

test("the script URL has the key, the weekly channel and the bootstrap callback", async () => {
  configApi.public.mockResolvedValue({ data: { maps_browser_key: KEY } });
  const added = fakeGoogleScript();
  await loadGoogleMaps();
  const url = new URL(added[0].src);
  expect(url.origin + url.pathname).toBe("https://maps.googleapis.com/maps/api/js");
  expect(url.searchParams.get("key")).toBe(KEY);
  expect(url.searchParams.get("v")).toBe("weekly");
  expect(url.searchParams.get("callback")).toBe("google.maps.__ib__");
  expect(added[0].async).toBe(true);
});

test("an existing google.maps.importLibrary is never replaced (it only loads once)", async () => {
  configApi.public.mockResolvedValue({ data: { maps_browser_key: KEY } });
  const existing = jest.fn(async (name) => libs[name]);
  window.google = { maps: { importLibrary: existing } };
  const append = jest.spyOn(document.head, "append");
  await loadGoogleMaps();
  expect(append).not.toHaveBeenCalled();
  expect(window.google.maps.importLibrary).toBe(existing);
});

test("no browser key means missing_key and no script is added", async () => {
  configApi.public.mockResolvedValue({ data: { maps_browser_key: null } });
  const append = jest.spyOn(document.head, "append");
  await expect(loadGoogleMaps()).rejects.toMatchObject({ name: "MapsUnavailableError", status: "missing_key" });
  expect(append).not.toHaveBeenCalled();
  await expect(loadGoogleMaps()).rejects.toMatchObject({ status: "missing_key" });
  expect(configApi.public).toHaveBeenCalledTimes(1);
});

test("a config error is config_error, and a later attempt may try again", async () => {
  configApi.public.mockRejectedValueOnce(new Error("offline")).mockResolvedValue({ data: { maps_browser_key: KEY } });
  await expect(loadGoogleMaps()).rejects.toMatchObject({ status: "config_error" });
  fakeGoogleScript();
  await expect(loadGoogleMaps()).resolves.toBeDefined();
  expect(configApi.public).toHaveBeenCalledTimes(2);
});

test("a script that fails to load is load_error", async () => {
  configApi.public.mockResolvedValue({ data: { maps_browser_key: KEY } });
  fakeGoogleScript({ fail: true });
  const error = await loadGoogleMaps().catch((e) => e);
  expect(error).toBeInstanceOf(MapsUnavailableError);
  expect(error.status).toBe("load_error");
});

test("Google rejecting the key (gm_authFailure) is auth_error, for listeners and for later loads", async () => {
  configApi.public.mockResolvedValue({ data: { maps_browser_key: KEY } });
  fakeGoogleScript();
  await loadGoogleMaps();
  const heard = jest.fn();
  const stop = onMapsFailure(heard);
  window.gm_authFailure();
  expect(heard).toHaveBeenCalledWith("auth_error");
  await expect(loadGoogleMaps()).rejects.toMatchObject({ status: "auth_error" });
  stop();
});

test("a listener added after the failure hears it, and a stopped listener does not", async () => {
  configApi.public.mockResolvedValue({ data: { maps_browser_key: KEY } });
  fakeGoogleScript();
  await loadGoogleMaps();
  const early = jest.fn();
  const stop = onMapsFailure(early);
  stop();
  window.gm_authFailure();
  expect(early).not.toHaveBeenCalled();
  const late = jest.fn();
  onMapsFailure(late);
  expect(late).toHaveBeenCalledWith("auth_error");
});

test("getMapsConfig caches the public config", async () => {
  configApi.public.mockResolvedValue({ data: { maps_browser_key: KEY } });
  expect(await getMapsConfig()).toEqual({ maps_browser_key: KEY });
  await getMapsConfig();
  expect(configApi.public).toHaveBeenCalledTimes(1);
});

test("the core, maps, marker and geometry libraries are all requested (LatLngBounds lives in core)", async () => {
  configApi.public.mockResolvedValue({ data: { maps_browser_key: KEY } });
  fakeGoogleScript();
  const loaded = await loadGoogleMaps();
  expect([...requested].sort()).toEqual(["core", "geometry", "maps", "marker"]);
  expect(loaded.geometry.encoding.decodePath).toBeDefined();
  expect(loaded.core.LatLngBounds).toBeDefined();
  expect(loaded.maps.LatLngBounds).toBeUndefined();
});
