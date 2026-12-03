import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Home from "@/app/page";
import { bookmarksApi, recommendationsApi, placesApi, tripsApi } from "@/api/api";
import { discoverHref, summarizeIntent } from "@/lib/intent";
import { balboa, prado } from "@/stories/fixtures";

jest.mock("@/api/api", () => ({
  recommendationsApi: { create: jest.fn() },
  placesApi: { list: jest.fn(), saveGoogle: jest.fn() },
  tripsApi: { list: jest.fn(), get: jest.fn(), create: jest.fn(), addStop: jest.fn() },
  bookmarksApi: { create: jest.fn() },
  getErrorMessage: (e, f) => e?.message ?? f ?? "Something went wrong",
}));

let mockAuthed = false;
jest.mock("@/context/AuthContext", () => ({ useAuth: () => ({ isAuthenticated: mockAuthed, loading: false }) }));

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => "/",
  useSearchParams: () => new URLSearchParams(""),
}));

const intent = {
  city: "San Diego",
  area: "North Park",
  categories: ["food", "museum"],
  keywords: [],
  meal: "dinner",
  vibe: ["romantic"],
  budget_total: 70,
  party_size: 1,
};

const response = {
  intent,
  intent_source: "rules",
  intent_fallback_reason: "anonymous",
  results_source: "curated",
  results: [
    { place: { ...prado, source: "local" }, score: 5, reasons: ["Matches food", "In North Park"] },
    { place: { ...balboa, source: "local" }, score: 2, reasons: ["Within your $70 budget"] },
  ],
};

const PROMPT_LABEL = "What kind of day do you want?";

beforeEach(() => {
  jest.resetAllMocks();
  mockAuthed = false;
  localStorage.clear();
  placesApi.list.mockResolvedValue({ data: [] });
  tripsApi.list.mockResolvedValue({ data: [] });
});

test("submitting sends the prompt and shows the recommendations inline", async () => {
  recommendationsApi.create.mockResolvedValue({ data: response });
  render(<Home />);
  expect(screen.queryByRole("region", { name: "Recommended for you" })).not.toBeInTheDocument();

  await userEvent.type(screen.getByLabelText(PROMPT_LABEL), "romantic dinner and a museum in north park under $70");
  await userEvent.click(screen.getByRole("button", { name: "Plan my day" }));

  expect(recommendationsApi.create).toHaveBeenCalledWith("romantic dinner and a museum in north park under $70");
  const region = await screen.findByRole("region", { name: "Recommended for you" });
  expect(within(region).getByText("North Park · Food, Museum · Dinner · Romantic · Under $70")).toBeInTheDocument();
  const names = within(region).getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
  expect(names).toEqual(["The Prado", "Balboa Park"]);
  expect(within(region).getByText("Matches food · In North Park")).toBeInTheDocument();
  expect(within(region).getByText("Showing our curated picks")).toBeInTheDocument();
  expect(within(region).getByRole("link", { name: /see more in discover/i })).toHaveAttribute(
    "href",
    "/discover?chips=food&budget=70"
  );
  expect(localStorage.getItem("pendingBudget")).toBe("70");
});

test("the Discover link keeps the old chips and budget behaviour", async () => {
  recommendationsApi.create.mockResolvedValue({
    data: { ...response, intent: { ...intent, categories: ["park", "food"], budget_total: 60 } },
  });
  render(<Home />);
  await userEvent.type(screen.getByLabelText(PROMPT_LABEL), "Parks and lunch under $60");
  await userEvent.click(screen.getByRole("button", { name: "Plan my day" }));
  expect(await screen.findByRole("link", { name: /see more in discover/i })).toHaveAttribute(
    "href",
    "/discover?chips=park&budget=60"
  );
});

test("a failed request shows an error and no results", async () => {
  recommendationsApi.create.mockRejectedValue(new Error("Can't reach the server."));
  render(<Home />);
  await userEvent.type(screen.getByLabelText(PROMPT_LABEL), "lunch");
  await userEvent.click(screen.getByRole("button", { name: "Plan my day" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Can't reach the server.");
  expect(screen.queryByRole("link", { name: /see more in discover/i })).not.toBeInTheDocument();
});

test("no matching places explains how to keep going", async () => {
  recommendationsApi.create.mockResolvedValue({ data: { ...response, results: [] } });
  render(<Home />);
  await userEvent.type(screen.getByLabelText(PROMPT_LABEL), "lunch");
  await userEvent.click(screen.getByRole("button", { name: "Plan my day" }));
  expect(await screen.findByText(/couldn't find places for that yet/i)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /see more in discover/i })).toBeInTheDocument();
});

test("an empty prompt does nothing", async () => {
  render(<Home />);
  await userEvent.click(screen.getByRole("button", { name: "Plan my day" }));
  expect(recommendationsApi.create).not.toHaveBeenCalled();
});

test("the button is disabled while the request is running", async () => {
  let finish;
  recommendationsApi.create.mockReturnValue(new Promise((resolve) => (finish = resolve)));
  render(<Home />);
  await userEvent.type(screen.getByLabelText(PROMPT_LABEL), "lunch");
  await userEvent.click(screen.getByRole("button", { name: "Plan my day" }));
  expect(screen.getByRole("button", { name: "Plan my day" })).toBeDisabled();
  expect(document.querySelector('[aria-busy="true"]')).toBeInTheDocument();
  finish({ data: response });
  expect(await screen.findByRole("region", { name: "Recommended for you" })).toBeInTheDocument();
  await waitFor(() => expect(screen.getByRole("button", { name: "Plan my day" })).toBeEnabled());
  expect(await screen.findByText("North Park · Food, Museum · Dinner · Romantic · Under $70")).toBeInTheDocument();
});

test("a quick pick fills the text box and plans the day right away", async () => {
  recommendationsApi.create.mockResolvedValue({ data: response });
  render(<Home />);
  await userEvent.click(screen.getByRole("button", { name: "Date night" }));
  expect(screen.getByLabelText(PROMPT_LABEL)).toHaveValue("Date night with dinner and a sunset view under $100");
  expect(recommendationsApi.create).toHaveBeenCalledWith("Date night with dinner and a sunset view under $100");
  expect(await screen.findByRole("region", { name: "Recommended for you" })).toBeInTheDocument();
});

test("the tagline links to Discover, the Route Builder and Trips", () => {
  render(<Home />);
  expect(screen.getByRole("link", { name: "Find places" })).toHaveAttribute("href", "/discover");
  expect(screen.getByRole("link", { name: "Build a route" })).toHaveAttribute("href", "/plan");
  expect(screen.getByRole("link", { name: "Keep your spending in view" })).toHaveAttribute("href", "/trips");
});

describe("intent helpers", () => {
  test("summarizeIntent", () => {
    expect(summarizeIntent(null)).toBe("");
    expect(summarizeIntent({ categories: [], budget_total: 0, party_size: 2 })).toBe("Free · 2 people");
    expect(summarizeIntent({ area: "Hillcrest", keywords: ["tacos"], categories: ["cafe"] })).toBe(
      "Hillcrest · Cafe · Tacos"
    );
  });

  test("discoverHref", () => {
    expect(discoverHref({ categories: ["museum"], budget_total: null })).toBe("/discover?chips=museum");
    expect(discoverHref({ categories: [], budget_total: null })).toBe("/discover");
    expect(discoverHref({ categories: ["beach"], budget_total: 0 })).toBe("/discover?chips=beach%2Cfree");
    expect(discoverHref({ categories: ["cafe", "food"], budget_total: 25 })).toBe("/discover?chips=food&budget=25");
    expect(discoverHref(undefined)).toBe("/discover");
  });
});

describe("Google results", () => {
  const googleItem = {
    kind: "google",
    google: {
      google_place_id: "ChIJmuseum_AAAA1111",
      name: "Museum of Art",
      address: "1450 El Prado, San Diego, CA",
      primary_type_display: "Museum",
      category: "museum",
      rating: 4.6,
      rating_count: 1203,
      open_now: true,
      estimated_cost: 20,
      cost_is_estimate: true,
      maps_url: "https://www.google.com/maps/search/?api=1&query=Google&query_place_id=x",
    },
    score: 6,
    reasons: ["Matches museum", "Rated 4.6 (1,203)"],
  };
  const googleResponse = { ...response, results_source: "google", results: [googleItem, response.results[0]] };

  async function search() {
    await userEvent.type(screen.getByLabelText(PROMPT_LABEL), "a museum");
    await userEvent.click(screen.getByRole("button", { name: "Plan my day" }));
    return screen.findByRole("region", { name: "Recommended for you" });
  }

  test("renders live Google results with their details, credit and label", async () => {
    recommendationsApi.create.mockResolvedValue({ data: googleResponse });
    render(<Home />);
    const region = await search();
    const link = within(region).getByRole("link", { name: "Museum of Art" });
    expect(link).toHaveAttribute("href", "/place?google=ChIJmuseum_AAAA1111");
    expect(within(region).getAllByLabelText("Google Maps").length).toBeGreaterThan(0);
    expect(within(region).getByText("Museum")).toBeInTheDocument();
    expect(within(region).getByText("1450 El Prado, San Diego, CA")).toBeInTheDocument();
    expect(within(region).getByText("4.6")).toBeInTheDocument();
    expect(within(region).getByText("Open now")).toBeInTheDocument();
    expect(within(region).getByText("Matches museum · Rated 4.6 (1,203)")).toBeInTheDocument();
    expect(within(region).getByText(/Results from Google Maps/)).toBeInTheDocument();
    expect(within(region).queryByText("Showing our curated picks")).not.toBeInTheDocument();
    // our own place in the same list links to its page
    expect(within(region).getByRole("link", { name: "The Prado" })).toHaveAttribute("href", "/place?id=3");
  });

  test("curated results are labelled as ours", async () => {
    recommendationsApi.create.mockResolvedValue({ data: response });
    render(<Home />);
    const region = await search();
    expect(within(region).getByText("Showing our curated picks")).toBeInTheDocument();
    expect(within(region).queryByText(/Results from Google Maps/)).not.toBeInTheDocument();
    expect(within(region).queryByLabelText("Google Maps")).not.toBeInTheDocument();
  });

  test("Add Stop saves the Google place first and then adds our row to the trip", async () => {
    mockAuthed = true;
    localStorage.setItem("activeTripId", "7");
    recommendationsApi.create.mockResolvedValue({ data: googleResponse });
    placesApi.saveGoogle.mockResolvedValue({ data: { id: 42, display_name: "Museum of Art", source: "google" } });
    tripsApi.get.mockResolvedValue({ data: { id: 7, status: "planned", stops: [] } });
    tripsApi.addStop.mockResolvedValue({});
    render(<Home />);
    await search();
    await userEvent.click(await screen.findByRole("button", { name: "Add Museum of Art as a stop" }));
    expect(placesApi.saveGoogle).toHaveBeenCalledWith("ChIJmuseum_AAAA1111");
    expect(tripsApi.addStop).toHaveBeenCalledWith(7, { place_id: 42 });
    expect(await screen.findByText("Museum of Art was added to your trip.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Museum of Art is in your trip" })).toBeDisabled();
  });

  test("a place already in the trip says so", async () => {
    mockAuthed = true;
    localStorage.setItem("activeTripId", "7");
    recommendationsApi.create.mockResolvedValue({ data: googleResponse });
    placesApi.saveGoogle.mockResolvedValue({ data: { id: 42, display_name: "Museum of Art", source: "google" } });
    tripsApi.get.mockResolvedValue({ data: { id: 7, status: "planned", stops: [] } });
    tripsApi.addStop.mockRejectedValue({ response: { status: 409, data: { detail: "Already in your trip" } } });
    render(<Home />);
    await search();
    await userEvent.click(await screen.findByRole("button", { name: "Add Museum of Art as a stop" }));
    expect(await screen.findByText("Already in your trip")).toBeInTheDocument();
  });

  test("Bookmark saves first, then bookmarks our row", async () => {
    mockAuthed = true;
    recommendationsApi.create.mockResolvedValue({ data: googleResponse });
    placesApi.saveGoogle.mockResolvedValue({ data: { id: 42, display_name: "Museum of Art", source: "google" } });
    bookmarksApi.create.mockResolvedValue({ data: { id: 9 } });
    render(<Home />);
    await search();
    await userEvent.click(await screen.findByRole("button", { name: "Bookmark Museum of Art" }));
    expect(bookmarksApi.create).toHaveBeenCalledWith(42);
    expect(await screen.findByText("Bookmarked Museum of Art.")).toBeInTheDocument();
  });

  test("a failed save shows the error and keeps the card", async () => {
    mockAuthed = true;
    recommendationsApi.create.mockResolvedValue({ data: googleResponse });
    placesApi.saveGoogle.mockRejectedValue(new Error("Couldn't save this Google place right now"));
    render(<Home />);
    await search();
    await userEvent.click(await screen.findByRole("button", { name: "Add Museum of Art as a stop" }));
    expect(await screen.findByText("Couldn't save this Google place right now")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add Museum of Art as a stop" })).toBeEnabled();
  });

  test("anonymous visitors see no Add or Bookmark buttons on Google cards", async () => {
    recommendationsApi.create.mockResolvedValue({ data: googleResponse });
    render(<Home />);
    await search();
    expect(screen.queryByRole("button", { name: /add museum of art/i })).not.toBeInTheDocument();
  });

  test("an empty request says so, and an uncategorised place gets a friendly label", async () => {
    const empty = { city: "San Diego", area: null, categories: [], keywords: [], meal: null, vibe: [], budget_total: null, party_size: 1 };
    const other = { ...googleItem, google: { ...googleItem.google, primary_type_display: null, category: "other" } };
    recommendationsApi.create.mockResolvedValue({ data: { ...googleResponse, intent: empty, results: [other] } });
    render(<Home />);
    const region = await search();
    expect(within(region).getByText("We couldn't pick out details, so here are popular spots.")).toBeInTheDocument();
    expect(within(region).getByText("Place to visit")).toBeInTheDocument();
    expect(within(region).queryByText(/^other$/i)).not.toBeInTheDocument();
  });

  test("a request we understood shows its summary, not the hint", async () => {
    recommendationsApi.create.mockResolvedValue({ data: googleResponse });
    render(<Home />);
    const region = await search();
    expect(within(region).getByText(summarizeIntent(intent))).toBeInTheDocument();
    expect(within(region).queryByText(/couldn't pick out details/)).not.toBeInTheDocument();
  });
});
