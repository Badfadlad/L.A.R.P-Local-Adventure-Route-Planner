import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import RouteBuilder from "@/components/route/RouteBuilder";
import { tripsApi } from "@/api/api";
import { balboa, coffee, prado } from "@/stories/fixtures";

jest.mock("@/api/api", () => ({
  tripsApi: {
    get: jest.fn(),
    update: jest.fn(),
    reorderStops: jest.fn(),
    removeStop: jest.fn(),
    computeRoute: jest.fn(),
  },
  getErrorMessage: (e, f) => e?.message ?? f ?? "Something went wrong",
}));

const mockPush = jest.fn();
let mockSearch = "";
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush, replace: jest.fn() }),
  usePathname: () => "/plan",
  useSearchParams: () => new URLSearchParams(mockSearch),
}));

/** What POST /trips/{id}/route returns for these stops (numbers are the backend's, not ours). */
function legsFor(stops, mode) {
  return stops.slice(1).map((stop, i) => ({
    from_stop_id: stops[i].id,
    to_stop_id: stop.id,
    mode,
    miles: 2,
    minutes: 25,
    cost: 0,
    missing_coordinates: false,
    source: "estimate",
  }));
}

function makeRoute(trip, extra = {}) {
  const legs = legsFor(trip.stops, trip.transport_mode);
  const stopsTotal = trip.stops.reduce((sum, s) => sum + s.cost, 0);
  return {
    legs,
    total_miles: legs.length * 2,
    total_minutes: legs.length * 25,
    transport_cost: 0,
    stops_total: stopsTotal,
    estimated_total: stopsTotal,
    remaining_budget: trip.budget == null ? null : trip.budget - stopsTotal,
    source: "estimate",
    estimated: true,
    ...extra,
  };
}

/** tripsApi.get returns `trip`; computeRoute answers for whatever trip was last returned. */
function serve(trip, routeExtra) {
  tripsApi.get.mockResolvedValue({ data: trip });
  tripsApi.computeRoute.mockImplementation(async () => ({ data: makeRoute(trip, routeExtra) }));
}

function makeTrip(places, extra = {}) {
  const stops = places.map((place, i) => ({ id: 100 + i, place, cost: place.estimated_cost }));
  return {
    id: 7,
    name: "San Diego Saturday",
    destination: "San Diego, CA",
    trip_date: "2026-10-17",
    start_time: "09:00:00",
    transport_mode: "walking",
    budget: 100,
    status: "planned",
    stops,
    legs: legsFor(stops, extra.transport_mode ?? "walking"),
    transport_cost_saved: false,
    stops_total: places.reduce((sum, p) => sum + p.estimated_cost, 0),
    transport_cost: 0,
    estimated_total: places.reduce((sum, p) => sum + p.estimated_cost, 0),
    remaining_budget: 100 - places.reduce((sum, p) => sum + p.estimated_cost, 0),
    ...extra,
  };
}

beforeEach(() => {
  jest.resetAllMocks();
  localStorage.clear();
  mockSearch = "trip=7";
});

describe("RouteBuilder without a trip", () => {
  test("invites the user to discover places", async () => {
    mockSearch = "";
    render(<RouteBuilder />);
    expect(await screen.findByRole("heading", { name: "Build your route" })).toBeInTheDocument();
    expect(screen.getByText(/haven't started a trip yet/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /discover places/i })).toHaveAttribute("href", "/discover");
    expect(tripsApi.get).not.toHaveBeenCalled();
  });

  test("uses the active trip id from localStorage", async () => {
    mockSearch = "";
    localStorage.setItem("activeTripId", "7");
    serve(makeTrip([coffee]));
    render(<RouteBuilder />);
    expect(await screen.findByLabelText("Stop 1: Better Buzz Coffee")).toBeInTheDocument();
    expect(tripsApi.get).toHaveBeenCalledWith(7);
  });

  test("shows the error and forgets a stale active trip", async () => {
    mockSearch = "";
    localStorage.setItem("activeTripId", "7");
    tripsApi.get.mockRejectedValue(new Error("Trip not found"));
    render(<RouteBuilder />);
    expect(await screen.findByText("Trip not found")).toBeInTheDocument();
    expect(localStorage.getItem("activeTripId")).toBeNull();
  });
});

describe("RouteBuilder with a planned trip", () => {
  test("renders an empty itinerary", async () => {
    serve(makeTrip([]));
    render(<RouteBuilder />);
    expect(await screen.findByText(/no stops yet/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save this trip" })).toBeDisabled();
    expect(screen.getByText(/add at least two stops/i)).toBeInTheDocument();
  });

  test("moves a stop and saves the new order", async () => {
    serve(makeTrip([coffee, balboa]));
    tripsApi.reorderStops.mockResolvedValue({});
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: "Move Better Buzz Coffee later" }));
    expect(tripsApi.reorderStops).toHaveBeenCalledWith(7, [101, 100]);
    expect(await screen.findByText("Moved Better Buzz Coffee.")).toBeInTheDocument();
  });

  test("first stop cannot move earlier, last cannot move later", async () => {
    serve(makeTrip([coffee, balboa]));
    render(<RouteBuilder />);
    expect(await screen.findByRole("button", { name: "Move Better Buzz Coffee earlier" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move Balboa Park later" })).toBeDisabled();
  });

  test("removes a stop", async () => {
    serve(makeTrip([coffee, balboa]));
    tripsApi.removeStop.mockResolvedValue({});
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove Balboa Park" }));
    expect(tripsApi.removeStop).toHaveBeenCalledWith(7, 101);
    expect(await screen.findByText("Removed Balboa Park from your trip.")).toBeInTheDocument();
  });

  test("shows an API error when a change fails", async () => {
    serve(makeTrip([coffee, balboa]));
    tripsApi.removeStop.mockRejectedValue(new Error("Stop is gone"));
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove Balboa Park" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Stop is gone");
  });

  test("optimize reorders stops to the nearest-next order", async () => {
    serve(makeTrip([coffee, balboa, prado]));
    tripsApi.reorderStops.mockResolvedValue({});
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: /optimize my route/i }));
    expect(tripsApi.reorderStops).toHaveBeenCalledWith(7, [100, 102, 101]);
    expect(await screen.findByText(/route optimized/i)).toBeInTheDocument();
  });

  test("optimize says so when the order is already shortest", async () => {
    serve(makeTrip([coffee, prado, balboa]));
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: /optimize my route/i }));
    expect(await screen.findByText(/already in the shortest order/i)).toBeInTheDocument();
    expect(tripsApi.reorderStops).not.toHaveBeenCalled();
  });

  test("no optimize button with only two stops", async () => {
    serve(makeTrip([coffee, balboa]));
    render(<RouteBuilder />);
    await screen.findByLabelText("Stop 1: Better Buzz Coffee");
    expect(screen.queryByRole("button", { name: /optimize/i })).not.toBeInTheDocument();
  });

  test("changing the travel mode updates the trip", async () => {
    serve(makeTrip([coffee, balboa]));
    tripsApi.update.mockResolvedValue({});
    render(<RouteBuilder />);
    await screen.findByLabelText("Stop 1: Better Buzz Coffee");
    const [firstGroup] = screen.getAllByRole("radiogroup", { name: "How you'll get around" });
    await userEvent.click(within(firstGroup).getByRole("radio", { name: /driving/i }));
    expect(tripsApi.update).toHaveBeenCalledWith(7, { transport_mode: "driving" });
    expect(await screen.findByText("Travel mode set to driving.")).toBeInTheDocument();
  });

  test("Save this trip validates the name, saves, and goes to My Trips", async () => {
    localStorage.setItem("activeTripId", "7");
    const trip = makeTrip([coffee, balboa]);
    serve(trip);
    tripsApi.update.mockResolvedValue({ data: trip });
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: "Save this trip" }));
    const name = await screen.findByLabelText("Trip name");
    expect(name).toHaveValue("San Diego Saturday");

    await userEvent.clear(name);
    await userEvent.click(screen.getByRole("button", { name: "Save trip" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Give your trip a name.");
    expect(tripsApi.update).not.toHaveBeenCalled();

    await userEvent.type(name, "Weekend loop");
    await userEvent.click(screen.getByRole("button", { name: "Save trip" }));
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/trips?saved=1"));
    expect(tripsApi.update).toHaveBeenCalledWith(
      7,
      expect.objectContaining({ name: "Weekend loop", destination: "San Diego, CA", trip_date: "2026-10-17", start_time: "09:00", budget: 100 })
    );
    expect(localStorage.getItem("activeTripId")).toBeNull();
  });

  test("a failed save keeps the dialog open with the error", async () => {
    serve(makeTrip([coffee]));
    tripsApi.update.mockRejectedValue(new Error("Server said no"));
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: "Save this trip" }));
    await userEvent.click(await screen.findByRole("button", { name: "Save trip" }));
    expect(await screen.findByText("Server said no")).toBeInTheDocument();
    expect(mockPush).not.toHaveBeenCalled();
  });

  test("editing trip details saves without leaving the page", async () => {
    const trip = makeTrip([coffee]);
    serve(trip);
    tripsApi.update.mockResolvedValue({ data: { ...trip, destination: "La Jolla" } });
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: "Edit trip details" }));
    const dest = await screen.findByLabelText("Destination");
    await userEvent.clear(dest);
    await userEvent.type(dest, "La Jolla");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(tripsApi.update).toHaveBeenCalledWith(7, expect.objectContaining({ destination: "La Jolla" })));
    expect(await screen.findByText("Trip details saved.")).toBeInTheDocument();
    expect(mockPush).not.toHaveBeenCalled();
  });
});

describe("RouteBuilder uses the backend estimate", () => {
  test("legs, totals and the budget card come from POST /trips/{id}/route", async () => {
    serve(makeTrip([coffee, balboa], { transport_mode: "driving" }), {
      transport_cost: 7.5,
      estimated_total: 19.5,
      remaining_budget: 80.5,
      total_minutes: 25,
      total_miles: 2,
    });
    render(<RouteBuilder />);
    await screen.findByLabelText("Stop 1: Better Buzz Coffee");
    expect(tripsApi.computeRoute).toHaveBeenCalledWith(7);
    expect(await screen.findByText("$7.50")).toBeInTheDocument();
    expect(screen.getByText(/Transportation/)).toHaveTextContent("estimated");
    expect(screen.getByText("$19.50")).toBeInTheDocument();
    expect(screen.getByText("$80.50")).toBeInTheDocument();
    expect(screen.getByText("25 min travel")).toBeInTheDocument();
    expect(screen.getByText("2 miles")).toBeInTheDocument();
    expect(screen.getAllByText("25 min · 2 mi").length).toBeGreaterThan(0);
  });

  test("the schedule uses the backend leg minutes", async () => {
    serve(makeTrip([coffee, balboa]));
    render(<RouteBuilder />);
    // 9:00 start + 60 min at the coffee shop (no typical time) + 25 min leg = 10:25 arrival.
    expect(await screen.findAllByText("10:25 AM")).not.toHaveLength(0);
  });

  test("the route is estimated again after every change", async () => {
    serve(makeTrip([coffee, balboa]));
    tripsApi.removeStop.mockResolvedValue({});
    render(<RouteBuilder />);
    await screen.findByLabelText("Stop 1: Better Buzz Coffee");
    expect(tripsApi.computeRoute).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Remove Balboa Park" }));
    await screen.findByText("Removed Balboa Park from your trip.");
    expect(tripsApi.computeRoute).toHaveBeenCalledTimes(2);
  });

  test("if the estimate fails the page still works from the trip numbers", async () => {
    serve(makeTrip([coffee, prado]));
    tripsApi.computeRoute.mockRejectedValue(new Error("Estimate unavailable"));
    render(<RouteBuilder />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Estimate unavailable");
    expect(screen.getByLabelText("Stop 2: The Prado")).toBeInTheDocument();
    expect(screen.getByText("$44")).toBeInTheDocument();
  });

  test("stops are placed from their own coordinates (no places list needed)", async () => {
    serve(makeTrip([coffee, balboa]));
    render(<RouteBuilder />);
    expect(await screen.findByRole("img", { name: /map with 2 places in route order/i })).toBeInTheDocument();
  });
});

describe("RouteBuilder only asks for an estimate when it needs one", () => {
  test("a planned trip with no stored transport cost is estimated on load", async () => {
    serve(makeTrip([coffee, balboa]));
    render(<RouteBuilder />);
    await screen.findByLabelText("Stop 1: Better Buzz Coffee");
    expect(tripsApi.computeRoute).toHaveBeenCalledTimes(1);
  });

  test("a planned trip with a stored cost renders from the trip itself", async () => {
    serve(makeTrip([coffee, balboa], { transport_cost_saved: true, transport_cost: 3.5, estimated_total: 15.5, remaining_budget: 84.5 }));
    render(<RouteBuilder />);
    expect(await screen.findByText("$3.50")).toBeInTheDocument();
    expect(screen.getByText("$84.50")).toBeInTheDocument();
    expect(screen.getAllByText("25 min · 2 mi").length).toBeGreaterThan(0);
    expect(tripsApi.computeRoute).not.toHaveBeenCalled();
  });

  test("...but a change to its stops asks for a new estimate", async () => {
    serve(makeTrip([coffee, balboa], { transport_cost_saved: true }));
    tripsApi.removeStop.mockResolvedValue({});
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove Balboa Park" }));
    await screen.findByText("Removed Balboa Park from your trip.");
    expect(tripsApi.computeRoute).toHaveBeenCalledTimes(1);
  });

  test("...and so does a travel mode change", async () => {
    serve(makeTrip([coffee, balboa], { transport_cost_saved: true }));
    tripsApi.update.mockResolvedValue({});
    render(<RouteBuilder />);
    await screen.findByLabelText("Stop 1: Better Buzz Coffee");
    expect(tripsApi.computeRoute).not.toHaveBeenCalled();
    const [group] = screen.getAllByRole("radiogroup", { name: "How you'll get around" });
    await userEvent.click(within(group).getByRole("radio", { name: /biking/i }));
    await screen.findByText("Travel mode set to biking.");
    expect(tripsApi.computeRoute).toHaveBeenCalledTimes(1);
  });

  test("editing only the trip details does not ask for an estimate", async () => {
    const trip = makeTrip([coffee], { transport_cost_saved: true });
    serve(trip);
    tripsApi.update.mockResolvedValue({ data: { ...trip, budget: 200, remaining_budget: 188 } });
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: "Edit trip details" }));
    await userEvent.click(await screen.findByRole("button", { name: "Save" }));
    await screen.findByText("Trip details saved.");
    expect(tripsApi.computeRoute).not.toHaveBeenCalled();
    expect(screen.getByText("$188")).toBeInTheDocument();
  });

  test("a completed trip never asks for an estimate, even with nothing stored", async () => {
    serve(makeTrip([coffee, balboa], { status: "completed", transport_cost_saved: false }));
    render(<RouteBuilder />);
    expect(await screen.findByRole("heading", { name: "Your completed route" })).toBeInTheDocument();
    expect(screen.getAllByText("25 min · 2 mi").length).toBeGreaterThan(0);
    expect(tripsApi.computeRoute).not.toHaveBeenCalled();
  });
});

describe("RouteBuilder with a completed trip", () => {
  test("is read-only", async () => {
    serve(makeTrip([coffee, balboa, prado], { status: "completed" }));
    render(<RouteBuilder />);
    expect(await screen.findByRole("heading", { name: "Your completed route" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /add stop/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /optimize/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save this trip" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove Balboa Park" })).toBeDisabled();
    expect(localStorage.getItem("activeTripId")).toBeNull();
  });
});

describe("RouteBuilder with a saved Google place", () => {
  const googleStopPlace = {
    id: 42,
    name: null,
    display_name: "Museum of Art",
    source: "google",
    attribution: "Google Maps",
    maps_url: "https://maps.google.com/?cid=1",
    category: "museum",
    estimated_cost: 20,
    latitude: 32.73,
    longitude: -117.15,
  };

  test("stops show the live name, a link to Google Maps and the credit; actions use that name", async () => {
    serve(makeTrip([coffee, googleStopPlace]));
    tripsApi.removeStop.mockResolvedValue({});
    render(<RouteBuilder />);
    const card = await screen.findByLabelText("Stop 2: Museum of Art");
    expect(within(card).getByRole("link", { name: "Museum of Art" })).toHaveAttribute("href", "https://maps.google.com/?cid=1");
    expect(within(card).getByLabelText("Google Maps")).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: "Remove Museum of Art" }));
    expect(await screen.findByText("Removed Museum of Art from your trip.")).toBeInTheDocument();
  });

  test("it falls back to 'Google place' and the budget lists that name", async () => {
    serve(makeTrip([coffee, { ...googleStopPlace, display_name: "Google place" }]));
    render(<RouteBuilder />);
    expect(await screen.findByLabelText("Stop 2: Google place")).toBeInTheDocument();
    expect(screen.getAllByText("Google place").length).toBeGreaterThan(0);
  });

  test("a saved Google place is never drawn on the map", async () => {
    serve(makeTrip([coffee, googleStopPlace]));
    render(<RouteBuilder />);
    await screen.findByLabelText("Stop 2: Museum of Art");
    expect(await screen.findByRole("img", { name: /map with 1 place in route order/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Museum of Art in Google Maps" })).toHaveAttribute("href", "https://maps.google.com/?cid=1");
  });
});
