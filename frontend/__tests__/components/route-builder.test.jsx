import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import RouteBuilder from "@/components/route/RouteBuilder";
import { tripsApi, placesApi } from "@/api/api";
import { balboa, coffee, prado } from "@/stories/fixtures";

jest.mock("@/api/api", () => ({
  tripsApi: { get: jest.fn(), update: jest.fn(), reorderStops: jest.fn(), removeStop: jest.fn() },
  placesApi: { list: jest.fn() },
  getErrorMessage: (e, f) => e?.message ?? f ?? "Something went wrong",
}));

const mockPush = jest.fn();
let mockSearch = "";
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush, replace: jest.fn() }),
  usePathname: () => "/plan",
  useSearchParams: () => new URLSearchParams(mockSearch),
}));

function makeTrip(places, extra = {}) {
  return {
    id: 7,
    name: "San Diego Saturday",
    destination: "San Diego, CA",
    trip_date: "2026-10-17",
    start_time: "09:00:00",
    transport_mode: "walking",
    budget: 100,
    status: "planned",
    stops: places.map((place, i) => ({ id: 100 + i, place, cost: place.estimated_cost })),
    ...extra,
  };
}

beforeEach(() => {
  jest.resetAllMocks();
  localStorage.clear();
  mockSearch = "trip=7";
  placesApi.list.mockResolvedValue({ data: [coffee, balboa, prado] });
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
    tripsApi.get.mockResolvedValue({ data: makeTrip([coffee]) });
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
    tripsApi.get.mockResolvedValue({ data: makeTrip([]) });
    render(<RouteBuilder />);
    expect(await screen.findByText(/no stops yet/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save this trip" })).toBeDisabled();
    expect(screen.getByText(/add at least two stops/i)).toBeInTheDocument();
  });

  test("moves a stop and saves the new order", async () => {
    tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa]) });
    tripsApi.reorderStops.mockResolvedValue({});
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: "Move Better Buzz Coffee later" }));
    expect(tripsApi.reorderStops).toHaveBeenCalledWith(7, [101, 100]);
    expect(await screen.findByText("Moved Better Buzz Coffee.")).toBeInTheDocument();
  });

  test("first stop cannot move earlier, last cannot move later", async () => {
    tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa]) });
    render(<RouteBuilder />);
    expect(await screen.findByRole("button", { name: "Move Better Buzz Coffee earlier" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move Balboa Park later" })).toBeDisabled();
  });

  test("removes a stop", async () => {
    tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa]) });
    tripsApi.removeStop.mockResolvedValue({});
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove Balboa Park" }));
    expect(tripsApi.removeStop).toHaveBeenCalledWith(7, 101);
    expect(await screen.findByText("Removed Balboa Park from your trip.")).toBeInTheDocument();
  });

  test("shows an API error when a change fails", async () => {
    tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa]) });
    tripsApi.removeStop.mockRejectedValue(new Error("Stop is gone"));
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove Balboa Park" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Stop is gone");
  });

  test("optimize reorders stops to the nearest-next order", async () => {
    tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa, prado]) });
    tripsApi.reorderStops.mockResolvedValue({});
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: /optimize my route/i }));
    expect(tripsApi.reorderStops).toHaveBeenCalledWith(7, [100, 102, 101]);
    expect(await screen.findByText(/route optimized/i)).toBeInTheDocument();
  });

  test("optimize says so when the order is already shortest", async () => {
    tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, prado, balboa]) });
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: /optimize my route/i }));
    expect(await screen.findByText(/already in the shortest order/i)).toBeInTheDocument();
    expect(tripsApi.reorderStops).not.toHaveBeenCalled();
  });

  test("no optimize button with only two stops", async () => {
    tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa]) });
    render(<RouteBuilder />);
    await screen.findByLabelText("Stop 1: Better Buzz Coffee");
    expect(screen.queryByRole("button", { name: /optimize/i })).not.toBeInTheDocument();
  });

  test("changing the travel mode updates the trip", async () => {
    tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa]) });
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
    tripsApi.get.mockResolvedValue({ data: trip });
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
    tripsApi.get.mockResolvedValue({ data: makeTrip([coffee]) });
    tripsApi.update.mockRejectedValue(new Error("Server said no"));
    render(<RouteBuilder />);
    await userEvent.click(await screen.findByRole("button", { name: "Save this trip" }));
    await userEvent.click(await screen.findByRole("button", { name: "Save trip" }));
    expect(await screen.findByText("Server said no")).toBeInTheDocument();
    expect(mockPush).not.toHaveBeenCalled();
  });

  test("editing trip details saves without leaving the page", async () => {
    const trip = makeTrip([coffee]);
    tripsApi.get.mockResolvedValue({ data: trip });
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

describe("RouteBuilder with a completed trip", () => {
  test("is read-only", async () => {
    tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa, prado], { status: "completed" }) });
    render(<RouteBuilder />);
    expect(await screen.findByRole("heading", { name: "Your completed route" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /add stop/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /optimize/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save this trip" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove Balboa Park" })).toBeDisabled();
    expect(localStorage.getItem("activeTripId")).toBeNull();
  });
});
