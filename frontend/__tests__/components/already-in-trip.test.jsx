import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import DiscoverView from "@/components/places/DiscoverView";
import MapPreview from "@/components/places/MapPreview";
import { addPlaceToActiveTrip } from "@/lib/activeTrip";
import { bookmarksApi, placesApi, tripsApi } from "@/api/api";
import { balboa, coffee } from "@/stories/fixtures";

jest.mock("@/api/api", () => ({
  placesApi: { list: jest.fn() },
  tripsApi: { get: jest.fn(), create: jest.fn(), addStop: jest.fn() },
  bookmarksApi: { list: jest.fn(), create: jest.fn(), remove: jest.fn() },
  getErrorMessage: (e, f) => e?.message ?? f ?? "Something went wrong",
}));

jest.mock("@/context/AuthContext", () => ({ useAuth: () => ({ isAuthenticated: true, loading: false }) }));

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => "/discover",
  useSearchParams: () => new URLSearchParams(""),
}));

const conflict = { response: { status: 409, data: { detail: "Already in your trip" } } };

beforeEach(() => {
  jest.resetAllMocks();
  localStorage.clear();
  localStorage.setItem("activeTripId", "7");
  placesApi.list.mockResolvedValue({ data: [balboa, coffee] });
  bookmarksApi.list.mockResolvedValue({ data: [] });
  tripsApi.get.mockResolvedValue({ data: { id: 7, status: "planned", stops: [] } });
});

describe("addPlaceToActiveTrip", () => {
  test("reports a 409 as 'already in the trip' instead of failing", async () => {
    tripsApi.addStop.mockRejectedValue(conflict);
    await expect(addPlaceToActiveTrip(balboa)).resolves.toEqual({ tripId: 7, alreadyInTrip: true });
    expect(tripsApi.addStop).toHaveBeenCalledWith(7, { place_id: 1 });
  });

  test("a normal add reports alreadyInTrip false", async () => {
    tripsApi.addStop.mockResolvedValue({});
    await expect(addPlaceToActiveTrip(balboa)).resolves.toEqual({ tripId: 7, alreadyInTrip: false });
  });

  test("other errors still throw", async () => {
    tripsApi.addStop.mockRejectedValue({ response: { status: 500 } });
    await expect(addPlaceToActiveTrip(balboa)).rejects.toBeDefined();
  });
});

describe("Discover", () => {
  test("adding a place that is already a stop shows 'Already in your trip' and marks it added", async () => {
    tripsApi.addStop.mockRejectedValue(conflict);
    render(<DiscoverView />);
    await userEvent.click(await screen.findByRole("button", { name: /add balboa park as a stop/i }));
    expect(await screen.findByText("Already in your trip")).toBeInTheDocument();
    expect(screen.queryByText(/could not add/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /balboa park is in your trip/i })).toBeDisabled();
  });

  test("a normal add still says the place was added", async () => {
    tripsApi.addStop.mockResolvedValue({});
    render(<DiscoverView />);
    await userEvent.click(await screen.findByRole("button", { name: /add balboa park as a stop/i }));
    expect(await screen.findByText("Balboa Park was added to your trip.")).toBeInTheDocument();
  });
});

describe("MapPreview", () => {
  test("never plots Google-sourced places", () => {
    const google = { id: 9, source: "google", google_place_id: "g-1", latitude: 32.74, longitude: -117.15 };
    render(<MapPreview places={[balboa, coffee, google]} route />);
    expect(screen.getByRole("img", { name: /map with 2 places in route order/i })).toBeInTheDocument();
  });

  test("a map with only Google places looks empty", () => {
    const google = { id: 9, source: "google", google_place_id: "g-1", latitude: 32.74, longitude: -117.15 };
    render(<MapPreview places={[google]} />);
    expect(screen.getByRole("img", { name: /no places to show yet/i })).toBeInTheDocument();
  });

  test("local places are still plotted", () => {
    render(<MapPreview places={[{ ...balboa, source: "local" }]} />);
    expect(screen.getByRole("img", { name: /map with 1 place/i })).toBeInTheDocument();
  });
});
