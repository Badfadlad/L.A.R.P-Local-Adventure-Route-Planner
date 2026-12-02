import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import TripsView from "@/components/trips/TripsView";
import { tripsApi } from "@/api/api";
import { trip as baseTrip } from "@/stories/fixtures";

jest.mock("@/api/api", () => ({
  tripsApi: { list: jest.fn(), complete: jest.fn(), remove: jest.fn() },
  getErrorMessage: (e, f) => e?.message ?? f ?? "Something went wrong",
}));

let mockSearch = "";
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => "/trips",
  useSearchParams: () => new URLSearchParams(mockSearch),
}));

const planned = { ...baseTrip, id: 7, name: "San Diego Saturday", status: "planned" };
const done = { ...baseTrip, id: 8, name: "Beach day", status: "completed", stop_count: 1 };

beforeEach(() => {
  jest.clearAllMocks();
  localStorage.clear();
  mockSearch = "";
});

test("splits trips into Planned and Travel history", async () => {
  tripsApi.list.mockResolvedValue({ data: [planned, done] });
  render(<TripsView />);
  const plannedSection = await screen.findByRole("region", { name: "Planned" });
  const history = screen.getByRole("region", { name: "Travel history" });
  expect(within(plannedSection).getByText("San Diego Saturday")).toBeInTheDocument();
  expect(within(history).getByText("Beach day")).toBeInTheDocument();
  expect(within(history).getByText("1 Stop")).toBeInTheDocument();
  expect(within(history).queryByRole("button", { name: /mark completed/i })).not.toBeInTheDocument();
});

test("shows empty states", async () => {
  tripsApi.list.mockResolvedValue({ data: [] });
  render(<TripsView />);
  expect(await screen.findByText("No planned trips. Start one from Discover!")).toBeInTheDocument();
  expect(screen.getByText("Completed trips show up here.")).toBeInTheDocument();
});

test("confirms a just-saved trip", async () => {
  mockSearch = "saved=1";
  tripsApi.list.mockResolvedValue({ data: [planned] });
  render(<TripsView />);
  expect(await screen.findByText("Trip saved! You can find it here any time.")).toBeInTheDocument();
});

test("shows a load error", async () => {
  tripsApi.list.mockRejectedValue(new Error("Unable to load your trips."));
  render(<TripsView />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Unable to load your trips.");
});

test("marks a trip completed, clears it as the active trip and reloads", async () => {
  localStorage.setItem("activeTripId", "7");
  tripsApi.list
    .mockResolvedValueOnce({ data: [planned] })
    .mockResolvedValueOnce({ data: [{ ...planned, status: "completed" }] });
  tripsApi.complete.mockResolvedValue({});
  render(<TripsView />);
  await userEvent.click(await screen.findByRole("button", { name: /mark completed/i }));
  expect(tripsApi.complete).toHaveBeenCalledWith(7);
  expect(await screen.findByText(/"San Diego Saturday" is completed/)).toBeInTheDocument();
  expect(localStorage.getItem("activeTripId")).toBeNull();
  expect(tripsApi.list).toHaveBeenCalledTimes(2);
  expect(within(screen.getByRole("region", { name: "Travel history" })).getByText("San Diego Saturday")).toBeInTheDocument();
});

test("a trip with no stops cannot be completed", async () => {
  tripsApi.list.mockResolvedValue({ data: [{ ...planned, stop_count: 0 }] });
  render(<TripsView />);
  expect(await screen.findByRole("button", { name: /mark completed/i })).toBeDisabled();
});

test("shows an error when completing fails", async () => {
  tripsApi.list.mockResolvedValue({ data: [planned] });
  tripsApi.complete.mockRejectedValue(new Error("Add a stop first"));
  render(<TripsView />);
  await userEvent.click(await screen.findByRole("button", { name: /mark completed/i }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Add a stop first");
});

test("deleting asks for confirmation first", async () => {
  tripsApi.list.mockResolvedValueOnce({ data: [planned] }).mockResolvedValueOnce({ data: [] });
  tripsApi.remove.mockResolvedValue({});
  render(<TripsView />);
  await userEvent.click(await screen.findByRole("button", { name: "Delete trip San Diego Saturday" }));
  expect(await screen.findByText("Delete this trip?")).toBeInTheDocument();
  expect(tripsApi.remove).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Delete trip" }));
  expect(tripsApi.remove).toHaveBeenCalledWith(7);
  expect(await screen.findByText('Deleted "San Diego Saturday".')).toBeInTheDocument();
  expect(await screen.findByText("No planned trips. Start one from Discover!")).toBeInTheDocument();
});

test("cancelling the delete dialog keeps the trip", async () => {
  tripsApi.list.mockResolvedValue({ data: [planned] });
  render(<TripsView />);
  await userEvent.click(await screen.findByRole("button", { name: "Delete trip San Diego Saturday" }));
  await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
  expect(tripsApi.remove).not.toHaveBeenCalled();
  expect(screen.getByText("San Diego Saturday")).toBeInTheDocument();
});
