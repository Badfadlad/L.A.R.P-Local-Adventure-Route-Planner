import { act, render, screen, waitFor, within } from "@testing-library/react";
import MapPanel from "@/components/maps/MapPanel";
import GoogleMap from "@/components/maps/GoogleMap";
import { isValidLatLng, placesToMarkers } from "@/lib/mapMarkers";
import { loadGoogleMaps, onMapsFailure } from "@/lib/googleMaps";

jest.mock("@/lib/googleMaps", () => ({ loadGoogleMaps: jest.fn(), onMapsFailure: jest.fn() }));

/** A tiny stand-in for google.maps that records what the app asks of it. */
function fakeLibs() {
  const created = { maps: [], infos: [], markers: [], pins: [], bounds: [], lines: [], decodePath: null };
  class Map {
    constructor(element, options) {
      this.element = element;
      this.options = options;
      this.setCenter = jest.fn();
      this.setZoom = jest.fn();
      this.fitBounds = jest.fn();
      created.maps.push(this);
    }
  }
  class InfoWindow {
    constructor() {
      this.setContent = jest.fn();
      this.open = jest.fn();
      this.close = jest.fn();
      created.infos.push(this);
    }
  }
  class LatLngBounds {
    constructor() {
      this.points = [];
      created.bounds.push(this);
    }
    extend(point) {
      this.points.push(point);
    }
  }
  class Polyline {
    constructor(options) {
      this.options = options;
      this.setMap = jest.fn();
      created.lines.push(this);
    }
  }
  // "encoded" strings decode to two points each: enough to prove the geometry library is used.
  const decodePath = jest.fn((encoded) => {
    if (encoded === "BAD") throw new Error("bad polyline");
    return [{ lat: 32.7, lng: -117.1, from: encoded }, { lat: 32.8, lng: -117.2, from: encoded }];
  });
  class PinElement {
    constructor(options) {
      this.options = options;
      this.element = document.createElement("div");
      this.background = undefined;
      created.pins.push(this);
    }
  }
  class AdvancedMarkerElement {
    constructor(options) {
      Object.assign(this, options);
      this.listeners = {};
      created.markers.push(this);
    }
    addEventListener(name, fn) {
      this.listeners[name] = fn;
    }
  }
  // Like the real dynamic import: LatLngBounds is in core, not in maps.
  created.decodePath = decodePath;
  return {
    libs: {
      core: { LatLngBounds },
      maps: { Map, InfoWindow, Polyline },
      marker: { PinElement, AdvancedMarkerElement },
      geometry: { encoding: { decodePath } },
    },
    created,
  };
}

let failureListener;
beforeEach(() => {
  jest.resetAllMocks();
  failureListener = null;
  onMapsFailure.mockImplementation((cb) => {
    failureListener = cb;
    return () => {};
  });
});

const museum = { id: 1, name: "Art Museum", display_name: "Art Museum", latitude: 32.73, longitude: -117.15, source: "local" };
const park = { id: 2, name: "Big Park", display_name: "Big Park", latitude: 32.74, longitude: -117.16, source: "local" };
const saved = {
  id: 3, name: null, display_name: "Taco Stand", latitude: 32.75, longitude: -117.17, source: "google",
  maps_url: "https://maps.google.com/?cid=3",
};

describe("marker helpers", () => {
  test("only finite, in-range numbers are coordinates", () => {
    expect(isValidLatLng(32.7, -117.1)).toBe(true);
    for (const [lat, lng] of [[NaN, 1], [1, Infinity], [null, 1], [1, undefined], ["32", "-117"], [91, 0], [0, 181], [-91, 0], [0, -181]]) {
      expect(isValidLatLng(lat, lng)).toBe(false);
    }
  });

  test("places become markers, skipping bad coordinates but keeping stop numbers", () => {
    const markers = placesToMarkers([museum, { id: 9, latitude: null, longitude: 1 }, saved], { route: true });
    expect(markers.map((m) => [m.id, m.label, m.title, m.kind])).toEqual([
      [1, "1", "1. Art Museum", "local"],
      [3, "3", "3. Taco Stand", "google"],
    ]);
    expect(placesToMarkers([museum])[0]).toMatchObject({ label: undefined, title: "Art Museum" });
  });
});

describe("the Google map", () => {
  async function renderMap(props) {
    const { libs, created } = fakeLibs();
    loadGoogleMaps.mockResolvedValue(libs);
    const view = render(<MapPanel mode="places" {...props} />);
    await screen.findByRole("region");
    await waitFor(() => expect(created.maps).toHaveLength(1));
    return { ...view, created };
  }

  test("shows local and Google places together, with the Map options we promise", async () => {
    const { created } = await renderMap({ places: [museum, saved] });
    expect(created.markers.map((m) => m.title)).toEqual(["Art Museum", "Taco Stand"]);
    expect(created.markers[0].map).toBe(created.maps[0]);
    expect(created.markers[0].position).toEqual({ lat: 32.73, lng: -117.15 });
    expect(created.maps[0].options).toMatchObject({ mapId: "DEMO_MAP_ID", gestureHandling: "cooperative" });
    // Google's own controls and attribution are not turned off.
    expect(Object.keys(created.maps[0].options)).not.toEqual(expect.arrayContaining(["disableDefaultUI"]));
    expect(screen.getByRole("region", { name: "Google map with 2 places" })).toBeInTheDocument();
  });

  test("ignores places with unusable coordinates", async () => {
    const { created } = await renderMap({
      places: [museum, { id: 5, latitude: NaN, longitude: 1 }, { id: 6, latitude: null, longitude: null }, { id: 7, latitude: 99, longitude: 0 }, park],
    });
    expect(created.markers.map((m) => m.title)).toEqual(["Art Museum", "Big Park"]);
  });

  test("two or more places: fit the bounds with padding", async () => {
    const { created } = await renderMap({ places: [museum, park, saved] });
    const map = created.maps[0];
    expect(map.fitBounds).toHaveBeenCalledTimes(1);
    expect(map.fitBounds.mock.calls[0][0].points).toHaveLength(3);
    expect(map.fitBounds.mock.calls[0][1]).toBe(48);
    expect(map.setZoom).not.toHaveBeenCalled();
  });

  test("one place: centre on it and zoom to 15", async () => {
    const { created } = await renderMap({ places: [museum], mode: "single" });
    expect(created.maps[0].setCenter).toHaveBeenCalledWith({ lat: 32.73, lng: -117.15 });
    expect(created.maps[0].setZoom).toHaveBeenCalledWith(15);
    expect(created.maps[0].fitBounds).not.toHaveBeenCalled();
  });

  test("no places: San Diego at zoom 11", async () => {
    const { created } = await renderMap({ places: [] });
    expect(created.maps[0].setCenter).toHaveBeenCalledWith({ lat: 32.7157, lng: -117.1611 });
    expect(created.maps[0].setZoom).toHaveBeenCalledWith(11);
  });

  test("route mode numbers the pins; other modes use the default pin", async () => {
    const route = await renderMap({ places: [museum, park], mode: "route" });
    expect(route.created.pins.map((p) => p.options)).toEqual([{ glyphText: "1" }, { glyphText: "2" }]);
    expect(route.created.markers.map((m) => m.title)).toEqual(["1. Art Museum", "2. Big Park"]);
    route.unmount();
    const list = await renderMap({ places: [museum, park], mode: "places" });
    expect(list.created.pins.map((p) => p.options)).toEqual([{}, {}]);
  });

  test("pins use the current Maps API: the PinElement itself as content, clickable, glyphText, gmp-click", async () => {
    const { created } = await renderMap({ places: [museum, park], mode: "route" });
    created.markers.forEach((marker, i) => {
      expect(marker.content).toBe(created.pins[i]); // not pin.element
      expect(marker.gmpClickable).toBe(true);
      expect(typeof marker.listeners["gmp-click"]).toBe("function");
      expect(marker.listeners.click).toBeUndefined(); // the old addListener event is not used
    });
    expect(created.pins.every((pin) => !("glyph" in pin.options))).toBe(true);
  });

  test("a pin Google rejects is skipped, the other pins and the map stay", async () => {
    const warn = jest.spyOn(console, "warn").mockImplementation(() => {});
    const { libs, created } = fakeLibs();
    const Real = libs.marker.AdvancedMarkerElement;
    libs.marker.AdvancedMarkerElement = class extends Real {
      constructor(options) {
        if (options.title === "Big Park") throw new Error("this version rejects it");
        super(options);
      }
    };
    loadGoogleMaps.mockResolvedValue(libs);
    render(<MapPanel mode="places" places={[museum, park, saved]} />);
    await screen.findByRole("region", { name: /Google map/ });
    await waitFor(() => expect(created.markers).toHaveLength(2));
    expect(created.markers.map((m) => m.title)).toEqual(["Art Museum", "Taco Stand"]);
    expect(screen.queryByRole("img", { name: /^Map with/ })).not.toBeInTheDocument(); // no fallback
    expect(warn).toHaveBeenCalledWith("Map marker skipped:", "this version rejects it");
    warn.mockRestore();
  });

  test("a pin that cannot be styled still gets a default marker", async () => {
    const warn = jest.spyOn(console, "warn").mockImplementation(() => {});
    const { libs, created } = fakeLibs();
    libs.marker.PinElement = class {
      constructor() {
        throw new Error("no pin");
      }
    };
    loadGoogleMaps.mockResolvedValue(libs);
    render(<MapPanel mode="route" places={[museum]} />);
    await waitFor(() => expect(created.markers).toHaveLength(1));
    expect(created.markers[0]).not.toHaveProperty("content");
    warn.mockRestore();
  });

  test("an info window failure never reaches the page", async () => {
    const warn = jest.spyOn(console, "warn").mockImplementation(() => {});
    const { created } = await renderMap({ places: [museum] });
    created.infos[0].open.mockImplementation(() => {
      throw new Error("no anchor");
    });
    expect(() => created.markers[0].listeners["gmp-click"]()).not.toThrow();
    expect(warn).toHaveBeenCalledWith("Map info window failed:", "no anchor");
    warn.mockRestore();
  });

  test("clicking a pin opens an info window with its title as plain text", async () => {
    const { created } = await renderMap({ places: [{ ...museum, display_name: "<b>Bold</b> Museum" }] });
    created.markers[0].listeners["gmp-click"]();
    const info = created.infos[0];
    expect(info.open).toHaveBeenCalledWith({ map: created.maps[0], anchor: created.markers[0] });
    const content = info.setContent.mock.calls[0][0];
    expect(content.textContent).toBe("<b>Bold</b> Museum");
    expect(content.querySelector("b")).toBeNull(); // text, not HTML
  });

  test("changing the places replaces the pins and drops the old ones", async () => {
    const { created, rerender } = await renderMap({ places: [museum, park] });
    const first = [...created.markers];
    rerender(<MapPanel mode="places" places={[saved]} />);
    await waitFor(() => expect(created.markers).toHaveLength(3));
    expect(first.every((m) => m.map === null)).toBe(true);
    expect(created.markers[2].title).toBe("Taco Stand");
    expect(created.maps).toHaveLength(1); // the same map, not a new one
  });

  test("the same places in a new array do not rebuild the pins", async () => {
    const { created, rerender } = await renderMap({ places: [museum, park] });
    rerender(<MapPanel mode="places" places={[{ ...museum }, { ...park }]} />);
    await act(async () => {});
    expect(created.markers).toHaveLength(2);
    expect(created.maps[0].fitBounds).toHaveBeenCalledTimes(1);
  });

  test("unmounting removes the pins and closes the info window", async () => {
    const { created, unmount } = await renderMap({ places: [museum, park] });
    unmount();
    expect(created.markers.every((m) => m.map === null)).toBe(true);
    expect(created.infos[0].close).toHaveBeenCalled();
  });

  test("the hovered place gets a highlighted pin without rebuilding", async () => {
    const { created, rerender } = await renderMap({ places: [museum, park], highlightId: 1 });
    expect(created.pins[0].background).toBe("#7c3aed");
    expect(created.pins[1].background).toBeNull();
    rerender(<MapPanel mode="places" places={[museum, park]} highlightId={2} />);
    await waitFor(() => expect(created.pins[1].background).toBe("#7c3aed"));
    expect(created.pins[0].background).toBeNull();
    expect(created.markers).toHaveLength(2);
  });

  test("a hidden container is not fitted until it is shown", async () => {
    const { libs, created } = fakeLibs();
    loadGoogleMaps.mockResolvedValue(libs);
    const box = document.createElement("div");
    box.style.display = "none";
    document.body.append(box);
    const view = render(<MapPanel mode="places" places={[museum, park]} />, { container: box.appendChild(document.createElement("div")) });
    await waitFor(() => expect(created.maps).toHaveLength(1));
    expect(created.maps[0].fitBounds).not.toHaveBeenCalled();
    view.unmount();
    box.remove();
  });

  test("an error inside the map falls back to the built-in map and says why (message only)", async () => {
    const warn = jest.spyOn(console, "warn").mockImplementation(() => {});
    const { libs } = fakeLibs();
    libs.marker.AdvancedMarkerElement = class {
      constructor() {
        throw new Error("boom");
      }
    };
    loadGoogleMaps.mockResolvedValue(libs);
    render(<MapPanel mode="places" places={[museum]} />);
    expect(await screen.findByRole("img", { name: /^Map with 1 place/ })).toBeInTheDocument();
    expect(warn).toHaveBeenCalledWith("Map fallback:", "No markers could be created");
    warn.mockRestore();
  });
});

describe("the built-in map fallback", () => {
  test.each([["missing_key"], ["config_error"], ["load_error"], ["auth_error"]])("%s shows the SVG map", async (status) => {
    const { MapsUnavailableError } = jest.requireActual("@/lib/googleMaps");
    loadGoogleMaps.mockRejectedValue(new MapsUnavailableError(status));
    render(<MapPanel mode="route" places={[museum, park]} />);
    expect(await screen.findByRole("img", { name: /map with 2 places in route order/i })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: /Google map/ })).not.toBeInTheDocument();
  });

  test("shows a placeholder while the loader is working", () => {
    loadGoogleMaps.mockReturnValue(new Promise(() => {}));
    const { container } = render(<MapPanel mode="places" places={[museum]} />);
    expect(container.querySelector('[aria-busy="true"]')).toBeInTheDocument();
  });

  test("Google places are never drawn on it, and each gets an Open in Google Maps link", async () => {
    loadGoogleMaps.mockRejectedValue(new Error("no key"));
    render(<MapPanel mode="places" places={[museum, saved]} />);
    const map = await screen.findByRole("img", { name: /map with 1 place/i });
    expect(map).toBeInTheDocument();
    expect(within(map).queryByText("Taco Stand")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Taco Stand in Google Maps" })).toHaveAttribute("href", "https://maps.google.com/?cid=3");
  });

  test("only local places: no note", async () => {
    loadGoogleMaps.mockRejectedValue(new Error("no key"));
    render(<MapPanel mode="places" places={[museum]} />);
    await screen.findByRole("img", { name: /map with 1 place/i });
    expect(screen.queryByText(/aren't drawn on this map/)).not.toBeInTheDocument();
  });

  test("a single Google-only place shows no empty map", async () => {
    loadGoogleMaps.mockRejectedValue(new Error("no key"));
    const { container } = render(<MapPanel mode="single" places={[saved]} />);
    await waitFor(() => expect(container.querySelector('[aria-busy="true"]')).not.toBeInTheDocument());
    expect(container).toBeEmptyDOMElement();
  });

  test("a key rejected after the map is on screen switches to the fallback", async () => {
    const { libs } = fakeLibs();
    loadGoogleMaps.mockResolvedValue(libs);
    render(<MapPanel mode="places" places={[museum, saved]} />);
    await screen.findByRole("region", { name: /Google map/ });
    act(() => failureListener("auth_error"));
    expect(await screen.findByRole("img", { name: /map with 1 place/i })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: /Google map/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Taco Stand in Google Maps" })).toBeInTheDocument();
  });

  test("GoogleMap alone reports a loader failure through onError", async () => {
    loadGoogleMaps.mockRejectedValue(new Error("no key"));
    const onError = jest.fn();
    render(<GoogleMap markers={[]} onError={onError} />);
    await waitFor(() => expect(onError).toHaveBeenCalled());
  });
});

describe("diagnostics", () => {
  test("a Map that cannot be created falls back and warns with the message only", async () => {
    const warn = jest.spyOn(console, "warn").mockImplementation(() => {});
    const { libs } = fakeLibs();
    libs.maps.Map = class {
      constructor() {
        throw new Error("Invalid mapId for https://example.test/?key=SECRET");
      }
    };
    loadGoogleMaps.mockResolvedValue(libs);
    render(<MapPanel mode="places" places={[museum]} />);
    expect(await screen.findByRole("img", { name: /^Map with 1 place/ })).toBeInTheDocument();
    expect(warn).toHaveBeenCalledWith("Map fallback:", "Invalid mapId for [url]");
    expect(JSON.stringify(warn.mock.calls)).not.toContain("SECRET");
    warn.mockRestore();
  });

  test("a loader failure reaching GoogleMap is logged by message too", async () => {
    const warn = jest.spyOn(console, "warn").mockImplementation(() => {});
    loadGoogleMaps.mockRejectedValue(new Error("Google Maps unavailable: auth_error"));
    const onError = jest.fn();
    render(<GoogleMap markers={[]} onError={onError} />);
    await waitFor(() => expect(onError).toHaveBeenCalled());
    expect(warn).toHaveBeenCalledWith("Map fallback:", "Google Maps unavailable: auth_error");
    warn.mockRestore();
  });
});

describe("libraries", () => {
  test("every class comes from the library that really provides it", async () => {
    const { libs, created } = fakeLibs();
    expect(libs.maps.LatLngBounds).toBeUndefined(); // as in the real "maps" library
    expect(libs.maps.LatLng).toBeUndefined();
    loadGoogleMaps.mockResolvedValue(libs);
    render(<MapPanel mode="places" places={[museum, park]} />);
    await screen.findByRole("region", { name: /Google map/ });
    await waitFor(() => expect(created.bounds).toHaveLength(1)); // LatLngBounds from core
    expect(created.maps).toHaveLength(1); // Map from maps
    expect(created.infos).toHaveLength(1); // InfoWindow from maps
    expect(created.markers).toHaveLength(2); // AdvancedMarkerElement from marker
    expect(created.pins).toHaveLength(2); // PinElement from marker
  });
});
