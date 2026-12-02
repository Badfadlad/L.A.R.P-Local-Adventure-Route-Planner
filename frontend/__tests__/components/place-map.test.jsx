import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { GooglePlacePage, LocalPlacePage } from "@/components/places/PlacePages";
import { bookmarksApi, placesApi, reviewsApi, tripsApi } from "@/api/api";
import { loadGoogleMaps, onMapsFailure } from "@/lib/googleMaps";
import { balboa } from "@/stories/fixtures";

jest.mock("@/api/api", () => ({
  placesApi: { get: jest.fn(), googleDetails: jest.fn(), saveGoogle: jest.fn() },
  reviewsApi: { forPlace: jest.fn() },
  bookmarksApi: { list: jest.fn(), create: jest.fn(), remove: jest.fn() },
  tripsApi: { get: jest.fn(), create: jest.fn(), addStop: jest.fn() },
  getErrorMessage: (e, f) => e?.message ?? f ?? "Something went wrong",
}));
jest.mock("@/lib/googleMaps", () => ({ loadGoogleMaps: jest.fn(), onMapsFailure: jest.fn(() => () => {}) }));
jest.mock("@/context/AuthContext", () => ({ useAuth: () => ({ isAuthenticated: true, loading: false }) }));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => "/place",
  useSearchParams: () => new URLSearchParams(""),
}));

const GID = "ChIJmuseum_AAAA1111";
const details = {
  google_place_id: GID, available: true, name: "Museum of Art", maps_url: "https://maps.google.com/?cid=1", category: "museum",
  estimated_cost: 20, cost_is_estimate: true, latitude: 32.73, longitude: -117.15, local_place_id: null, photo: null,
  weekday_descriptions: [],
};

/** A fake google.maps that records the pins. */
function readyMaps() {
  const markers = [];
  const maps = [];
  const libs = {
    core: { LatLngBounds: class { extend() {} } }, // in core, as in the real dynamic import
    maps: {
      Map: class { constructor(el, options) { this.options = options; this.setCenter = jest.fn(); this.setZoom = jest.fn(); maps.push(this); } },
      InfoWindow: class { close() {} },
    },
    marker: {
      PinElement: class { constructor() { this.element = document.createElement("div"); } },
      AdvancedMarkerElement: class { constructor(o) { Object.assign(this, o); markers.push(this); } addEventListener() {} },
    },
  };
  loadGoogleMaps.mockResolvedValue(libs);
  return { markers, maps };
}

beforeEach(() => {
  jest.resetAllMocks();
  onMapsFailure.mockImplementation(() => () => {});
  localStorage.clear();
  bookmarksApi.list.mockResolvedValue({ data: [] });
  reviewsApi.forPlace.mockResolvedValue({ data: [] });
});

describe("local place page", () => {
  const local = { ...balboa, source: "local", display_name: "Balboa Park", cost_is_estimate: false };

  test("shows the place on a Google map when maps work", async () => {
    const { markers, maps } = readyMaps();
    placesApi.get.mockResolvedValue({ data: local });
    render(<LocalPlacePage id="1" />);
    await screen.findByRole("region", { name: "Map showing Balboa Park" });
    await waitFor(() => expect(markers).toHaveLength(1));
    expect(markers[0].position).toEqual({ lat: balboa.latitude, lng: balboa.longitude });
    expect(maps[0].setZoom).toHaveBeenCalledWith(15);
  });

  test("falls back to the built-in map, and the page still works", async () => {
    loadGoogleMaps.mockRejectedValue(new Error("no key"));
    placesApi.get.mockResolvedValue({ data: local });
    tripsApi.get.mockResolvedValue({ data: { id: 7, status: "planned", stops: [] } });
    tripsApi.addStop.mockResolvedValue({});
    localStorage.setItem("activeTripId", "7");
    render(<LocalPlacePage id="1" />);
    expect(await screen.findByRole("img", { name: "Map showing Balboa Park" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add to Trip" }));
    expect(await screen.findByText("Balboa Park was added to your trip.")).toBeInTheDocument();
  });

  test("no coordinates, no map", async () => {
    readyMaps();
    placesApi.get.mockResolvedValue({ data: { ...local, latitude: null, longitude: null } });
    render(<LocalPlacePage id="1" />);
    await screen.findByRole("heading", { level: 1, name: "Balboa Park" });
    expect(screen.queryByRole("region", { name: /Map showing/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /Map showing/ })).not.toBeInTheDocument();
  });
});

describe("Google place page", () => {
  test("shows the live coordinates on a Google map", async () => {
    const { markers } = readyMaps();
    placesApi.googleDetails.mockResolvedValue({ data: details });
    render(<GooglePlacePage placeId={GID} />);
    await screen.findByRole("region", { name: "Map showing Museum of Art" });
    await waitFor(() => expect(markers).toHaveLength(1));
    expect(markers[0].title).toBe("Museum of Art");
    expect(markers[0].position).toEqual({ lat: 32.73, lng: -117.15 });
  });

  test("when maps fail nothing is drawn, the Maps link stays, and bookmarking still works", async () => {
    loadGoogleMaps.mockRejectedValue(new Error("auth"));
    placesApi.googleDetails.mockResolvedValue({ data: details });
    placesApi.saveGoogle.mockResolvedValue({ data: { id: 42, display_name: "Museum of Art", source: "google" } });
    bookmarksApi.create.mockResolvedValue({ data: { id: 9 } });
    render(<GooglePlacePage placeId={GID} />);
    expect(await screen.findByRole("heading", { level: 1, name: "Museum of Art" })).toBeInTheDocument();
    await waitFor(() => expect(document.querySelector('[aria-busy="true"]')).not.toBeInTheDocument());
    expect(screen.queryByRole("img", { name: /Map showing/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /open in google maps/i })).toHaveAttribute("href", "https://maps.google.com/?cid=1");
    await userEvent.click(screen.getByRole("button", { name: "Bookmark" }));
    expect(await screen.findByText("Bookmarked Museum of Art.")).toBeInTheDocument();
  });

  test("an unavailable place without coordinates has no map at all", async () => {
    readyMaps();
    placesApi.googleDetails.mockResolvedValue({ data: { ...details, available: false, name: "Google place", latitude: null, longitude: null } });
    render(<GooglePlacePage placeId={GID} />);
    await screen.findByRole("heading", { level: 1, name: "Google place" });
    expect(screen.queryByRole("region", { name: /Map showing/ })).not.toBeInTheDocument();
  });
});
