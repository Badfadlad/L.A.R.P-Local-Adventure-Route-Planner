import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Home from "@/app/page";
import AddStopPanel from "@/components/route/AddStopPanel";
import { placesApi, recommendationsApi, tripsApi } from "@/api/api";
import { loadSuggestions, saveSuggestions } from "@/lib/planMyDay";
import { balboa, coffee, prado } from "@/stories/fixtures";

jest.mock("@/api/api", () => ({
  recommendationsApi: { create: jest.fn() },
  placesApi: { list: jest.fn(), saveGoogle: jest.fn() },
  tripsApi: { list: jest.fn(), plan: jest.fn() },
  bookmarksApi: { create: jest.fn() },
  getErrorMessage: (e, f) => e?.response?.data?.detail ?? f ?? "Something went wrong",
}));

let mockAuthed = true;
jest.mock("@/context/AuthContext", () => ({ useAuth: () => ({ isAuthenticated: mockAuthed, loading: false }) }));

const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush, replace: jest.fn() }),
  usePathname: () => "/",
  useSearchParams: () => new URLSearchParams(""),
}));

const GID = "ChIJbar_____AAAA1111";
const googleBar = {
  kind: "google",
  google: {
    google_place_id: GID, name: "Moonshine Bar", category: "nightlife", primary_type_display: "Bar",
    estimated_cost: 20, cost_is_estimate: true, maps_url: "https://maps.google.com/?cid=1",
  },
  score: 4,
  reasons: [],
};
const local = (place) => ({ kind: "local", place: { ...place, source: "local" }, score: 3, reasons: [] });
const intent = { city: "San Diego", categories: ["food", "nightlife"], keywords: [], vibe: [], meal: "dinner", budget_total: 100, party_size: 1 };
const response = { intent, intent_source: "rules", results_source: "google", results: [local(prado), googleBar, local(balboa)] };
const PROMPT = "a dinner plus a bar crawl under 100 dollars";

async function submit() {
  await userEvent.type(screen.getByLabelText("What kind of day do you want?"), PROMPT);
  await userEvent.click(screen.getByRole("button", { name: "Plan my day" }));
}

beforeEach(() => {
  jest.resetAllMocks();
  mockAuthed = true;
  localStorage.clear();
  sessionStorage.clear();
  placesApi.list.mockResolvedValue({ data: [] });
  tripsApi.list.mockResolvedValue({ data: [] });
  recommendationsApi.create.mockResolvedValue({ data: response });
});

describe("Home: plan my day", () => {
  test("logged in: builds the trip from the results it already has and opens the Route Builder", async () => {
    tripsApi.plan.mockResolvedValue({ data: { id: 42, stops: [{ id: 1, place: { ...prado } }, { id: 2, place: { id: 9, google_place_id: GID } }] } });
    render(<Home />);
    await submit();
    expect(await screen.findByText("Planning your day…")).toBeInTheDocument();
    expect(recommendationsApi.create).toHaveBeenCalledTimes(1); // no second search
    const body = tripsApi.plan.mock.calls[0][0];
    expect(body.prompt).toBe(PROMPT);
    expect(body.candidates).toEqual([{ place_id: prado.id }, { google_place_id: GID }, { place_id: balboa.id }]);
    expect(body.intent).toMatchObject({ meal: "dinner", budget_total: 100, start_time: "09:00" });
    expect(body.intent.date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(mockPush).toHaveBeenCalledWith("/plan?trip=42");
    expect(localStorage.getItem("activeTripId")).toBe("42");
    // the unused result is kept for the Route Builder, in this tab only
    expect(loadSuggestions(42).map((i) => i.place.name)).toEqual(["Balboa Park"]);
  });

  test("a failed plan shows an error and keeps the results", async () => {
    tripsApi.plan.mockRejectedValue({ response: { data: { detail: "Couldn't save this Google place right now" } } });
    render(<Home />);
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't save this Google place right now");
    const region = screen.getByRole("region", { name: "Recommended for you" });
    expect(within(region).getByText("Moonshine Bar")).toBeInTheDocument();
    expect(mockPush).not.toHaveBeenCalled();
    expect(localStorage.getItem("activeTripId")).toBeNull();
  });

  test("logged out: the results stay, with a button to log in", async () => {
    mockAuthed = false;
    render(<Home />);
    await submit();
    const region = await screen.findByRole("region", { name: "Recommended for you" });
    expect(within(region).getByRole("link", { name: /log in to plan your day/i })).toHaveAttribute("href", "/login");
    expect(within(region).getByText("Moonshine Bar")).toBeInTheDocument();
    expect(tripsApi.plan).not.toHaveBeenCalled();
    expect(mockPush).not.toHaveBeenCalled();
  });

  test("nothing found: no trip is made", async () => {
    recommendationsApi.create.mockResolvedValue({ data: { ...response, results: [] } });
    render(<Home />);
    await submit();
    await screen.findByText(/couldn't find places for that yet/i);
    expect(tripsApi.plan).not.toHaveBeenCalled();
  });
});

describe("Route Builder: Add a stop", () => {
  const trip = { id: 42, stops: [{ id: 1, place: { ...prado } }] };

  test("suggestions come from the prompt's unused results, with the Google credit", async () => {
    saveSuggestions(42, [googleBar, local(balboa), local(prado)]);
    placesApi.saveGoogle.mockResolvedValue({ data: { id: 9 } });
    const addStop = jest.fn().mockResolvedValue(true);
    render(<AddStopPanel trip={trip} addStop={addStop} />);
    const list = screen.getByRole("list", { name: "Suggestions" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2); // The Prado is already a stop
    expect(within(list).getByLabelText("Google Maps")).toBeInTheDocument();

    await userEvent.click(within(list).getByRole("button", { name: "Add Moonshine Bar" }));
    expect(placesApi.saveGoogle).toHaveBeenCalledWith(GID);
    expect(addStop).toHaveBeenCalledWith(9);
    expect(within(list).queryByText("Moonshine Bar")).not.toBeInTheDocument();
    expect(loadSuggestions(42)).toHaveLength(2);

    await userEvent.click(within(list).getByRole("button", { name: "Add Balboa Park" }));
    expect(addStop).toHaveBeenLastCalledWith(balboa.id);
  });

  test("other trips don't see these suggestions, and a failed add keeps the suggestion", async () => {
    saveSuggestions(7, [local(balboa)]);
    render(<AddStopPanel trip={trip} addStop={jest.fn()} />);
    expect(screen.queryByRole("list", { name: "Suggestions" })).not.toBeInTheDocument();

    saveSuggestions(42, [local(balboa)]);
    const addStop = jest.fn().mockResolvedValue(false);
    render(<AddStopPanel trip={trip} addStop={addStop} />);
    await userEvent.click(screen.getByRole("button", { name: "Add Balboa Park" }));
    expect(screen.getByRole("button", { name: "Add Balboa Park" })).toBeInTheDocument();
  });

  test("search asks POST /recommendations and lists new places to add", async () => {
    recommendationsApi.create.mockResolvedValue({ data: { ...response, results: [local(prado), local(coffee), googleBar] } });
    const addStop = jest.fn().mockResolvedValue(true);
    render(<AddStopPanel trip={trip} addStop={addStop} />);
    await userEvent.type(screen.getByRole("searchbox", { name: "Search for a stop" }), "coffee");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(recommendationsApi.create).toHaveBeenCalledWith("coffee");
    const results = await screen.findByRole("list", { name: "Search results" });
    expect(within(results).getAllByRole("listitem")).toHaveLength(2); // not The Prado: already a stop
    expect(within(results).getByLabelText("Google Maps")).toBeInTheDocument();
    await userEvent.click(within(results).getByRole("button", { name: "Add Better Buzz Coffee" }));
    expect(addStop).toHaveBeenCalledWith(coffee.id);
  });

  test("a failed search says so", async () => {
    recommendationsApi.create.mockRejectedValue(new Error("down"));
    render(<AddStopPanel trip={trip} addStop={jest.fn()} />);
    await userEvent.type(screen.getByRole("searchbox", { name: "Search for a stop" }), "tacos");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("We couldn't search right now.");
  });

  test("a search with nothing new says so", async () => {
    recommendationsApi.create.mockResolvedValue({ data: { ...response, results: [local(prado)] } });
    render(<AddStopPanel trip={trip} addStop={jest.fn()} />);
    await userEvent.type(screen.getByRole("searchbox", { name: "Search for a stop" }), "dinner");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("No new places found. Try other words.")).toBeInTheDocument();
  });
});
