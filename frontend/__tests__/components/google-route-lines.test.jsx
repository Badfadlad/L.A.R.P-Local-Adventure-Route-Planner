import { act, render, screen, waitFor } from "@testing-library/react";
import MapPanel from "@/components/maps/MapPanel";
import { loadGoogleMaps, onMapsFailure } from "@/lib/googleMaps";

jest.mock("@/lib/googleMaps", () => ({ loadGoogleMaps: jest.fn(), onMapsFailure: jest.fn(() => () => {}) }));

/** A stand-in for google.maps with Polyline and the geometry library. */
function fakeLibs() {
  const created = { maps: [], markers: [], bounds: [], lines: [] };
  const decodePath = jest.fn((encoded) => {
    if (encoded === "BAD") throw new Error("bad polyline");
    return [
      { lat: 32.7, lng: -117.1, from: encoded },
      { lat: 32.8, lng: -117.2, from: encoded },
    ];
  });
  const libs = {
    core: {
      LatLngBounds: class {
        constructor() {
          this.points = [];
          created.bounds.push(this);
        }
        extend(point) {
          this.points.push(point);
        }
      },
    },
    maps: {
      Map: class {
        constructor(el, options) {
          this.options = options;
          this.setCenter = jest.fn();
          this.setZoom = jest.fn();
          this.fitBounds = jest.fn();
          created.maps.push(this);
        }
      },
      InfoWindow: class {
        close() {}
      },
      Polyline: class {
        constructor(options) {
          this.options = options;
          this.setMap = jest.fn();
          created.lines.push(this);
        }
      },
    },
    marker: {
      PinElement: class {
        constructor() {
          this.element = document.createElement("div");
        }
      },
      AdvancedMarkerElement: class {
        constructor(options) {
          Object.assign(this, options);
          created.markers.push(this);
        }
        addEventListener() {}
      },
    },
    geometry: { encoding: { decodePath } },
  };
  return { libs, created, decodePath };
}

const museum = { id: 1, name: "Art Museum", display_name: "Art Museum", latitude: 32.73, longitude: -117.15, source: "local" };
const park = { id: 2, name: "Big Park", display_name: "Big Park", latitude: 32.74, longitude: -117.16, source: "local" };
const saved = { id: 3, name: null, display_name: "Taco Stand", latitude: 32.75, longitude: -117.17, source: "google", maps_url: "https://maps.google.com/?cid=3" };
const google = (code) => ({ source: "google", encoded_polyline: code });
const estimate = { source: "estimate", encoded_polyline: null };

beforeEach(() => {
  jest.resetAllMocks();
  onMapsFailure.mockImplementation(() => () => {});
});

async function renderRoute(routeLegs, places = [museum, park, saved]) {
  const fake = fakeLibs();
  loadGoogleMaps.mockResolvedValue(fake.libs);
  const view = render(<MapPanel mode="route" places={places} routeLegs={routeLegs} />);
  await screen.findByRole("region", { name: /Google map/ });
  await waitFor(() => expect(fake.created.markers.length).toBeGreaterThan(0));
  return { ...view, ...fake };
}

test("a line is decoded with the geometry library and drawn for each Google leg", async () => {
  const { created, decodePath } = await renderRoute([google("AAA"), google("BBB")]);
  expect(decodePath.mock.calls.map((c) => c[0])).toEqual(["AAA", "BBB"]);
  expect(created.lines).toHaveLength(2);
  expect(created.lines[0].options.path.map((p) => p.from)).toEqual(["AAA", "AAA"]);
  expect(created.lines[0].options.map).toBe(created.maps[0]);
});

test("estimate legs get no line, so a mixed route draws only the real legs", async () => {
  const { created, decodePath } = await renderRoute([google("AAA"), estimate]);
  expect(created.lines).toHaveLength(1);
  expect(created.lines[0].options.path[0].from).toBe("AAA");
  expect(decodePath).toHaveBeenCalledTimes(1);
});

test("only estimates, or no legs, means no line at all", async () => {
  const first = await renderRoute([estimate, estimate]);
  expect(first.created.lines).toHaveLength(0);
  expect(first.decodePath).not.toHaveBeenCalled();
  first.unmount();
  const second = await renderRoute(undefined);
  expect(second.created.lines).toHaveLength(0);
});

test("a Google leg without a polyline draws nothing", async () => {
  const { created } = await renderRoute([{ source: "google", encoded_polyline: null }]);
  expect(created.lines).toHaveLength(0);
});

test("the fit includes the line points as well as the pins", async () => {
  const { created } = await renderRoute([google("AAA")], [museum, park]);
  expect(created.maps[0].fitBounds.mock.calls[0][0].points).toHaveLength(2 + 2);
});

test("a single pin with a line is fitted to the line instead of zoomed to 15", async () => {
  const { created } = await renderRoute([google("AAA")], [museum]);
  expect(created.maps[0].fitBounds).toHaveBeenCalled();
  expect(created.maps[0].setZoom).not.toHaveBeenCalledWith(15);
});

test("new legs replace the old lines; all-estimate legs clear them; unmounting removes them", async () => {
  const { created, rerender, unmount } = await renderRoute([google("AAA")]);
  const first = created.lines[0];
  rerender(<MapPanel mode="route" places={[museum, park, saved]} routeLegs={[google("CCC")]} />);
  await waitFor(() => expect(created.lines).toHaveLength(2));
  expect(first.setMap).toHaveBeenCalledWith(null);
  expect(created.lines[1].options.path[0].from).toBe("CCC");

  rerender(<MapPanel mode="route" places={[museum, park, saved]} routeLegs={[estimate]} />);
  await waitFor(() => expect(created.lines[1].setMap).toHaveBeenCalledWith(null));
  expect(created.lines).toHaveLength(2); // nothing new was drawn

  rerender(<MapPanel mode="route" places={[museum, park, saved]} routeLegs={[google("DDD")]} />);
  await waitFor(() => expect(created.lines).toHaveLength(3));
  unmount();
  expect(created.lines[2].setMap).toHaveBeenCalledWith(null);
});

test("the same lines in a new array do not redraw", async () => {
  const { created, decodePath, rerender } = await renderRoute([google("AAA")]);
  rerender(<MapPanel mode="route" places={[museum, park, saved]} routeLegs={[google("AAA")]} />);
  await act(async () => {});
  expect(created.lines).toHaveLength(1);
  expect(decodePath).toHaveBeenCalledTimes(1);
});

test("a line that cannot be decoded is skipped; the map and the other lines stay", async () => {
  const warn = jest.spyOn(console, "warn").mockImplementation(() => {});
  const { created } = await renderRoute([google("BAD"), google("GOOD")]);
  expect(created.lines).toHaveLength(1);
  expect(warn).toHaveBeenCalledWith("Map route line skipped:", "bad polyline");
  expect(screen.queryByRole("img", { name: /^Map with/ })).not.toBeInTheDocument();
  warn.mockRestore();
});

test("without the geometry library no line is drawn and nothing breaks", async () => {
  const { libs, created } = fakeLibs();
  delete libs.geometry;
  loadGoogleMaps.mockResolvedValue(libs);
  render(<MapPanel mode="route" places={[museum, park]} routeLegs={[google("AAA")]} />);
  await waitFor(() => expect(created.markers).toHaveLength(2));
  expect(created.lines).toHaveLength(0);
});

test("a line that Google rejects does not take the map down", async () => {
  const warn = jest.spyOn(console, "warn").mockImplementation(() => {});
  const { libs, created } = fakeLibs();
  libs.maps.Polyline = class {
    constructor() {
      throw new Error("no line for you");
    }
  };
  loadGoogleMaps.mockResolvedValue(libs);
  render(<MapPanel mode="route" places={[museum, park]} routeLegs={[google("AAA")]} />);
  await waitFor(() => expect(created.markers).toHaveLength(2));
  expect(warn).toHaveBeenCalledWith("Map route line skipped:", "no line for you");
  expect(screen.getByRole("region", { name: /Google map/ })).toBeInTheDocument();
  warn.mockRestore();
});

test("the built-in map never receives Google geometry", async () => {
  loadGoogleMaps.mockRejectedValue(new Error("no key"));
  const { container } = render(<MapPanel mode="route" places={[museum, park]} routeLegs={[google("AAA_encoded_line")]} />);
  await screen.findByRole("img", { name: /map with 2 places in route order/i });
  expect(container.innerHTML).not.toContain("AAA_encoded_line");
  expect(container.querySelectorAll("polyline")).toHaveLength(1); // its own straight estimate line, as before
});
