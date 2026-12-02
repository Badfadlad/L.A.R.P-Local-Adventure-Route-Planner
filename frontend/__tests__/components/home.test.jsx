import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Home from "@/app/page";
import { recommendationsApi, placesApi, tripsApi } from "@/api/api";
import { discoverHref, summarizeIntent } from "@/lib/intent";
import { balboa, prado } from "@/stories/fixtures";

jest.mock("@/api/api", () => ({
  recommendationsApi: { create: jest.fn() },
  placesApi: { list: jest.fn() },
  tripsApi: { list: jest.fn() },
  getErrorMessage: (e, f) => e?.message ?? f ?? "Something went wrong",
}));

jest.mock("@/context/AuthContext", () => ({ useAuth: () => ({ isAuthenticated: false, loading: false }) }));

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
  expect(within(region).getByText(/curated San Diego list/i)).toBeInTheDocument();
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

test("quick picks still fill the text box", async () => {
  render(<Home />);
  await userEvent.click(screen.getByRole("button", { name: "Date night" }));
  expect(screen.getByLabelText(PROMPT_LABEL)).toHaveValue("Date night with dinner and a sunset view under $100");
  expect(recommendationsApi.create).not.toHaveBeenCalled();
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
    expect(discoverHref({ categories: ["museum"], budget_total: null })).toBe("/discover");
    expect(discoverHref({ categories: ["beach"], budget_total: 0 })).toBe("/discover?chips=beach%2Cfree");
    expect(discoverHref({ categories: ["cafe", "food"], budget_total: 25 })).toBe("/discover?chips=food&budget=25");
    expect(discoverHref(undefined)).toBe("/discover");
  });
});
