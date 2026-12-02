import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import RouteBuilder from "@/components/route/RouteBuilder";
import { tripsApi } from "@/api/api";
import { getMapsConfig } from "@/lib/googleMaps";
import { balboa, coffee, prado } from "@/stories/fixtures";

jest.mock("@/api/api", () => ({
  tripsApi: { get: jest.fn(), update: jest.fn(), reorderStops: jest.fn(), removeStop: jest.fn(), computeRoute: jest.fn() },
  getErrorMessage: (e, f) => e?.message ?? f ?? "Something went wrong",
}));
jest.mock("@/lib/googleMaps", () => ({ getMapsConfig: jest.fn() }));
// The map itself is tested elsewhere; here we only look at which lines it is asked to draw.
jest.mock("@/components/maps/MapPanel", () => ({
  __esModule: true,
  default: ({ routeLegs }) => <div data-testid="map" data-legs={JSON.stringify(routeLegs ?? [])} />,
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => "/plan",
  useSearchParams: () => new URLSearchParams("trip=7"),
}));

const leg = (extra) => ({
  from_stop_id: 100,
  to_stop_id: 101,
  mode: "driving",
  miles: 2,
  minutes: 25,
  cost: 0,
  missing_coordinates: false,
  source: "estimate",
  encoded_polyline: null,
  fallback_reason: null,
  ...extra,
});

function makeTrip(places, extra = {}) {
  const stops = places.map((place, i) => ({ id: 100 + i, place, cost: place.estimated_cost }));
  return {
    id: 7,
    name: "Day",
    destination: "San Diego",
    trip_date: "2026-10-17",
    start_time: "09:00:00",
    transport_mode: "driving",
    budget: 100,
    status: "planned",
    stops,
    legs: stops.slice(1).map((s, i) => leg({ from_stop_id: stops[i].id, to_stop_id: s.id })),
    stops_total: 44,
    transport_cost: 3,
    estimated_total: 47,
    remaining_budget: 53,
    transport_cost_saved: true,
    ...extra,
  };
}

const route = (extra = {}) => ({
  legs: [leg({ source: "google", encoded_polyline: "abc", miles: 4.2, minutes: 18 }), leg({ source: "estimate", fallback_reason: "server" })],
  total_miles: 6.2,
  total_minutes: 43,
  transport_cost: 7.5,
  stops_total: 44,
  estimated_total: 51.5,
  remaining_budget: 48.5,
  source: "mixed",
  route_source: "mixed",
  route_label: "Partly estimated — some legs use our estimate",
  transit_note: null,
  estimated: true,
  ...extra,
});

// The label is also announced through the (screen-reader) status line, so look at the visible paragraph only.
const VISIBLE = { selector: "p:not([role=\"status\"])" };

const drawn = () => JSON.parse(screen.getByTestId("map").dataset.legs);

beforeEach(() => {
  jest.resetAllMocks();
  localStorage.clear();
  getMapsConfig.mockResolvedValue({ maps_browser_key: "test-browser-key" });
});

test("loading shows markers only: no real routes until they are asked for", async () => {
  tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa, prado]) });
  render(<RouteBuilder />);
  await screen.findByLabelText("Stop 1: Better Buzz Coffee");
  expect(tripsApi.computeRoute).not.toHaveBeenCalled(); // a stored cost: no request
  expect(drawn().every((l) => l.source !== "google")).toBe(true);
  expect(screen.getAllByText("estimated").length).toBeGreaterThan(0);
  expect(screen.getByRole("button", { name: "Show real routes" })).toBeEnabled();
});

test("Show real routes asks the backend, draws the Google legs and labels the result", async () => {
  tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa, prado]) });
  tripsApi.computeRoute.mockResolvedValue({ data: route() });
  render(<RouteBuilder />);
  await userEvent.click(await screen.findByRole("button", { name: "Show real routes" }));
  expect(tripsApi.computeRoute).toHaveBeenCalledWith(7);
  expect(await screen.findByText(/Partly estimated/, VISIBLE)).toBeInTheDocument();
  expect(drawn().filter((l) => l.source === "google").map((l) => l.encoded_polyline)).toEqual(["abc"]);
  // the budget follows the backend's numbers
  expect(screen.getByText("$51.50")).toBeInTheDocument();
  expect(screen.getByText("$48.50")).toBeInTheDocument();
  // each leg says where it came from
  const itinerary = screen.getByText("Your itinerary").closest('[data-slot="card"]');
  expect(within(itinerary).getByText("18 min · 4.2 mi")).toBeInTheDocument();
  expect(within(itinerary).getByLabelText("Google Maps")).toBeInTheDocument();
  expect(within(itinerary).getAllByText("estimated").filter((el) => el.className.includes("italic"))).toHaveLength(1);
});

test("a transit route shows the schedule note", async () => {
  tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa], { transport_mode: "transit" }) });
  tripsApi.computeRoute.mockResolvedValue({
    data: route({ route_source: "google", route_label: "Real routes from Google Maps", transit_note: "Based on current transit schedules" }),
  });
  render(<RouteBuilder />);
  await userEvent.click(await screen.findByRole("button", { name: "Show real routes" }));
  expect(await screen.findByText(/Real routes from Google Maps/, VISIBLE)).toHaveTextContent("Based on current transit schedules");
  const line = screen.getByText(/Real routes from Google Maps/, VISIBLE);
  expect(line).toHaveTextContent("Real routes from Google Maps · Based on current transit schedules");
  expect(line.textContent).not.toContain("00b7");
  expect(line.textContent).not.toContain(String.fromCharCode(92) + "u"); // no escape sequence written out as text
});

test("the button is disabled while it works, and a failure keeps the numbers and says so", async () => {
  tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa]) });
  let fail;
  tripsApi.computeRoute.mockReturnValue(new Promise((_, reject) => (fail = reject)));
  render(<RouteBuilder />);
  await userEvent.click(await screen.findByRole("button", { name: "Show real routes" }));
  expect(screen.getByRole("button", { name: "Getting real routes..." })).toBeDisabled();
  fail(new Error("Could not get real routes right now."));
  expect(await screen.findByRole("alert")).toHaveTextContent("Could not get real routes right now.");
  expect(screen.getByRole("button", { name: "Show real routes" })).toBeEnabled();
  expect(screen.getByText("$47")).toBeInTheDocument(); // the estimate is unchanged
  expect(drawn().some((l) => l.source === "google")).toBe(false);
});

test("no button for completed trips or with fewer than two stops, and a completed trip never posts", async () => {
  tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa], { status: "completed", transport_cost_saved: false }) });
  const { unmount } = render(<RouteBuilder />);
  await screen.findByRole("heading", { name: "Your completed route" });
  expect(screen.queryByRole("button", { name: "Show real routes" })).not.toBeInTheDocument();
  expect(tripsApi.computeRoute).not.toHaveBeenCalled();
  unmount();
  tripsApi.get.mockResolvedValue({ data: makeTrip([coffee]) });
  render(<RouteBuilder />);
  await screen.findByLabelText("Stop 1: Better Buzz Coffee");
  expect(screen.queryByRole("button", { name: "Show real routes" })).not.toBeInTheDocument();
});

test("changing the travel mode clears the old lines first, then the new route replaces them", async () => {
  tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa]) });
  tripsApi.computeRoute.mockResolvedValueOnce({ data: route({ route_source: "google", route_label: "Real routes from Google Maps" }) });
  let finish;
  tripsApi.update.mockReturnValue(new Promise((resolve) => (finish = resolve)));
  render(<RouteBuilder />);
  await userEvent.click(await screen.findByRole("button", { name: "Show real routes" }));
  await screen.findByText(/Real routes from Google Maps/, VISIBLE);
  expect(drawn().some((l) => l.source === "google")).toBe(true);

  const [group] = screen.getAllByRole("radiogroup", { name: "How you'll get around" });
  await userEvent.click(within(group).getByRole("radio", { name: /biking/i }));
  await waitFor(() => expect(drawn().some((l) => l.source === "google")).toBe(false)); // cleared while the change is saved
  expect(screen.queryByText(/Real routes from Google Maps/, VISIBLE)).not.toBeInTheDocument();

  tripsApi.computeRoute.mockResolvedValue({
    data: route({ legs: [leg({ source: "google", encoded_polyline: "new" })], route_source: "google", route_label: "Real routes from Google Maps" }),
  });
  finish({});
  await waitFor(() => expect(drawn().map((l) => l.encoded_polyline)).toContain("new"));
});

test("removing a stop redraws from the new response", async () => {
  tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa, prado], { transport_cost_saved: false }) });
  tripsApi.computeRoute.mockResolvedValue({ data: route({ legs: [leg({ source: "google", encoded_polyline: "first" })] }) });
  tripsApi.removeStop.mockResolvedValue({});
  render(<RouteBuilder />);
  await waitFor(() => expect(drawn().map((l) => l.encoded_polyline)).toContain("first"));
  tripsApi.computeRoute.mockResolvedValue({ data: route({ legs: [leg({ source: "google", encoded_polyline: "second" })] }) });
  await userEvent.click(screen.getByRole("button", { name: "Remove Balboa Park" }));
  await waitFor(() => expect(drawn().map((l) => l.encoded_polyline)).toEqual(["second"]));
});

test("no Show real routes button without a Maps key (no key, or external APIs switched off)", async () => {
  getMapsConfig.mockResolvedValue({ maps_browser_key: null });
  tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa]) });
  render(<RouteBuilder />);
  await screen.findByLabelText("Stop 1: Better Buzz Coffee");
  await waitFor(() => expect(getMapsConfig).toHaveBeenCalled());
  expect(screen.queryByRole("button", { name: "Show real routes" })).not.toBeInTheDocument();
});

test("an estimate-only answer says real routes are unavailable", async () => {
  tripsApi.get.mockResolvedValue({ data: makeTrip([coffee, balboa]) });
  tripsApi.computeRoute.mockResolvedValue({
    data: route({ legs: [leg({ fallback_reason: "server" })], route_source: "estimate", route_label: "Estimated" }),
  });
  render(<RouteBuilder />);
  await userEvent.click(await screen.findByRole("button", { name: "Show real routes" }));
  expect(await screen.findByText("Real routes unavailable — showing estimates", VISIBLE)).toBeInTheDocument();
  expect(screen.queryByText("Estimated", VISIBLE)).not.toBeInTheDocument();
});
