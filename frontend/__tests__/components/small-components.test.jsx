import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import RequireLogin from "@/components/RequireLogin";
import MobileTabBar from "@/components/layout/MobileTabBar";
import StopCard from "@/components/route/StopCard";
import TravelDetails from "@/components/route/TravelDetails";
import TripSummaryCard from "@/components/route/TripSummaryCard";
import DaySchedule from "@/components/route/DaySchedule";
import BookmarkCard from "@/components/profile/BookmarkCard";
import TripCard from "@/components/trips/TripCard";
import BudgetCard from "@/components/route/BudgetCard";
import { buildBudget, buildSchedule } from "@/lib/route";
import { balboa, coffee, prado, stops, trip } from "@/stories/fixtures";

let mockAuth = {};
jest.mock("@/context/AuthContext", () => ({ useAuth: () => mockAuth }));

let mockPath = "/";
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => mockPath,
  useSearchParams: () => new URLSearchParams(""),
}));

afterEach(() => {
  jest.restoreAllMocks();
});

describe("RequireLogin", () => {
  test("shows a loading skeleton while the saved token is checked", () => {
    mockAuth = { loading: true, isAuthenticated: false };
    const { container } = render(<RequireLogin>secret</RequireLogin>);
    expect(container.querySelector('[aria-busy="true"]')).toBeInTheDocument();
    expect(screen.queryByText("secret")).not.toBeInTheDocument();
  });

  test("logged-out visitors get login and sign-up links, not the page", () => {
    mockAuth = { loading: false, isAuthenticated: false };
    render(<RequireLogin message="Log in to see your trips.">secret</RequireLogin>);
    expect(screen.getByRole("heading", { name: /not logged in/i })).toBeInTheDocument();
    expect(screen.getByText("Log in to see your trips.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Log in" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "Sign up" })).toHaveAttribute("href", "/register");
    expect(screen.queryByText("secret")).not.toBeInTheDocument();
  });

  test("logged-in users see the page", () => {
    mockAuth = { loading: false, isAuthenticated: true };
    render(<RequireLogin>secret</RequireLogin>);
    expect(screen.getByText("secret")).toBeInTheDocument();
  });
});

describe("MobileTabBar", () => {
  test("has five links and marks only the current page", () => {
    mockPath = "/trips";
    render(<MobileTabBar />);
    const nav = screen.getByRole("navigation", { name: "Tabs" });
    expect(within(nav).getAllByRole("link")).toHaveLength(5);
    expect(within(nav).getByRole("link", { name: "Trips" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Home" })).not.toHaveAttribute("aria-current");
  });

  test("nested paths keep their section active but Home only matches /", () => {
    mockPath = "/discover/12";
    render(<MobileTabBar />);
    expect(screen.getByRole("link", { name: "Explore" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Home" })).not.toHaveAttribute("aria-current");
  });
});

describe("StopCard", () => {
  const stop = { id: 1, place: balboa, cost: 0 };

  test("shows the place, a Free cost and calls back with the right arguments", async () => {
    const onMove = jest.fn();
    const onRemove = jest.fn();
    render(
      <ul>
        <StopCard stop={stop} index={1} total={3} onMove={onMove} onRemove={onRemove} />
      </ul>
    );
    expect(screen.getByRole("heading", { name: "Balboa Park" })).toBeInTheDocument();
    expect(screen.getByText("Free")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Move Balboa Park earlier" }));
    await userEvent.click(screen.getByRole("button", { name: "Move Balboa Park later" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove Balboa Park" }));
    expect(onMove).toHaveBeenNthCalledWith(1, 1, 0);
    expect(onMove).toHaveBeenNthCalledWith(2, 1, 2);
    expect(onRemove).toHaveBeenCalledWith(stop);
  });

  test("end positions and disabled state block the buttons", () => {
    const { rerender } = render(
      <ul>
        <StopCard stop={stop} index={0} total={1} onMove={jest.fn()} onRemove={jest.fn()} />
      </ul>
    );
    expect(screen.getByRole("button", { name: /earlier/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /later/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Remove/ })).toBeEnabled();
    rerender(
      <ul>
        <StopCard stop={stop} index={0} total={1} onMove={jest.fn()} onRemove={jest.fn()} disabled />
      </ul>
    );
    expect(screen.getByRole("button", { name: /Remove/ })).toBeDisabled();
  });
});

describe("TripSummaryCard", () => {
  test("pluralises stops and shows a dash with no finish time", () => {
    const { rerender } = render(<TripSummaryCard stopCount={1} minutes={30} miles={1.2} finish={null} />);
    expect(screen.getByText("stop")).toBeInTheDocument();
    expect(screen.getByText("-")).toBeInTheDocument();
    expect(screen.getByText("1.2 mi")).toBeInTheDocument();
    rerender(<TripSummaryCard stopCount={3} minutes={90} miles={4} finish={17 * 60} dateLabel="Saturday, Oct 17" />);
    expect(screen.getByText("stops")).toBeInTheDocument();
    expect(screen.getByText("Saturday, Oct 17")).toBeInTheDocument();
    expect(screen.getByText("5:00 PM")).toBeInTheDocument();
  });
});

describe("TravelDetails", () => {
  const list = [coffee, balboa, prado].map((place, i) => ({ id: i, place, cost: place.estimated_cost }));
  const legs = [
    { minutes: 114, miles: 5.7, cost: 0 },
    { minutes: 10, miles: 0.5, cost: 0 },
  ];
  const schedule = buildSchedule(list, { startTime: "09:00", legs });

  test("asks for at least two stops", () => {
    render(<TravelDetails stops={[list[0]]} schedule={schedule.slice(0, 1)} mode="walking" modeLabel="Walking" onModeChange={jest.fn()} />);
    expect(screen.getByText(/add at least two stops/i)).toBeInTheDocument();
  });

  test("lists each leg and reports a mode change", async () => {
    const onModeChange = jest.fn();
    render(<TravelDetails stops={list} schedule={schedule} mode="walking" modeLabel="Walking" onModeChange={onModeChange} />);
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getAllByText(/^Walking .* mi$/, { selector: "p" })).toHaveLength(2);
    await userEvent.click(screen.getByRole("radio", { name: /transit/i }));
    expect(onModeChange).toHaveBeenCalledWith("transit");
  });

  test("does not crash while the route estimate has not arrived", () => {
    const noLegs = buildSchedule(list, { startTime: "09:00" });
    render(<TravelDetails stops={list} schedule={noLegs} mode="walking" modeLabel="Walking" onModeChange={jest.fn()} />);
    expect(screen.getAllByText(/^Walking 0 min · 0 mi$/, { selector: "p" })).toHaveLength(2);
  });
});

describe("DaySchedule", () => {
  test("Export opens the print dialog", async () => {
    const print = jest.spyOn(window, "print").mockImplementation(() => {});
    const list = [coffee, balboa].map((place, i) => ({ id: i, place, cost: place.estimated_cost }));
    render(<DaySchedule stops={list} schedule={buildSchedule(list, { startTime: "09:00" })} />);
    await userEvent.click(screen.getByRole("button", { name: /export/i }));
    expect(print).toHaveBeenCalledTimes(1);
  });
});

describe("BookmarkCard", () => {
  const bookmark = { id: 5, place: balboa };

  test("passes the place or bookmark to the callbacks and honours busy", async () => {
    const onAddToTrip = jest.fn();
    const onRemove = jest.fn();
    const { rerender } = render(<BookmarkCard bookmark={bookmark} onAddToTrip={onAddToTrip} onRemove={onRemove} />);
    await userEvent.click(screen.getByRole("button", { name: "Add Balboa Park to your trip" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove bookmark for Balboa Park" }));
    expect(onAddToTrip).toHaveBeenCalledWith(balboa);
    expect(onRemove).toHaveBeenCalledWith(bookmark);
    rerender(<BookmarkCard bookmark={bookmark} onAddToTrip={onAddToTrip} onRemove={onRemove} busy />);
    expect(screen.getByRole("button", { name: /Add Balboa Park/ })).toBeDisabled();
  });

  test("buttons are omitted without callbacks", () => {
    render(<BookmarkCard bookmark={bookmark} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("TripCard", () => {
  test("compact cards only offer Open Trip", () => {
    render(<TripCard trip={trip} onComplete={jest.fn()} onDelete={jest.fn()} compact />);
    expect(screen.getByRole("link", { name: "Open trip San Diego Saturday" })).toHaveAttribute("href", "/plan?trip=7");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  test("shows 'No date yet' and passes the trip to the callbacks", async () => {
    const onComplete = jest.fn();
    const onDelete = jest.fn();
    const noDate = { ...trip, trip_date: null, destination: null };
    render(<TripCard trip={noDate} onComplete={onComplete} onDelete={onDelete} />);
    expect(screen.getByText("No date yet")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /mark completed/i }));
    await userEvent.click(screen.getByRole("button", { name: /delete trip/i }));
    expect(onComplete).toHaveBeenCalledWith(noDate);
    expect(onDelete).toHaveBeenCalledWith(noDate);
  });
});

// keep the shared fixture list referenced so a rename there is caught here
test("fixtures export the stop list used by stories", () => {
  expect(stops).toHaveLength(3);
});

describe("BudgetCard transport line", () => {
  test("labels transportation as an estimate and shows the backend's numbers", () => {
    const budget = buildBudget([{ id: 1, place: { name: "The Prado" }, cost: 32 }], {
      budget: 100,
      stopsTotal: 32,
      transportCost: 7.5,
      total: 39.5,
      remaining: 60.5,
    });
    render(<BudgetCard budget={budget} modeLabel="Driving" />);
    expect(screen.getByText(/Transportation/)).toHaveTextContent("Transportation (driving, estimated)");
    expect(screen.getByText("$7.50")).toBeInTheDocument();
    expect(screen.getByText("$39.50")).toBeInTheDocument();
    expect(screen.getByText("$60.50")).toBeInTheDocument();
  });
});
