import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import PlaceRoute, { GooglePlacePage, LocalPlacePage } from "@/components/places/PlacePages";
import GoogleAttribution from "@/components/places/GoogleAttribution";
import PlaceTitle from "@/components/places/PlaceTitle";
import { bookmarksApi, placesApi, reviewsApi, tripsApi } from "@/api/api";
import { balboa } from "@/stories/fixtures";

jest.mock("@/api/api", () => ({
  placesApi: { get: jest.fn(), googleDetails: jest.fn(), saveGoogle: jest.fn() },
  reviewsApi: { forPlace: jest.fn() },
  bookmarksApi: { list: jest.fn(), create: jest.fn(), remove: jest.fn() },
  tripsApi: { get: jest.fn(), create: jest.fn(), addStop: jest.fn() },
  getErrorMessage: (e, f) => e?.message ?? f ?? "Something went wrong",
}));

let mockAuth = { isAuthenticated: true, loading: false };
jest.mock("@/context/AuthContext", () => ({ useAuth: () => mockAuth }));

const mockPush = jest.fn();
let mockParams = {};
let mockSearch = "";
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush, replace: jest.fn() }),
  usePathname: () => "/place",
  useSearchParams: () => new URLSearchParams(mockSearch),
}));

const GID = "ChIJmuseum_AAAA1111";
const details = {
  google_place_id: GID,
  available: true,
  name: "Museum of Art",
  maps_url: "https://maps.google.com/?cid=123",
  category: "museum",
  estimated_cost: 20,
  cost_is_estimate: true,
  local_place_id: null,
  address: "1450 El Prado, San Diego, CA",
  primary_type_display: "Museum",
  rating: 4.6,
  rating_count: 1203,
  price_level: "PRICE_LEVEL_MODERATE",
  weekday_descriptions: ["Monday: 9 AM - 5 PM", "Tuesday: Closed"],
  website_uri: "https://museum.example.test/",
  photo: {
    uri: "https://lh3.example.test/photo.jpg",
    width: 800,
    height: 600,
    attributions: [{ display_name: "Sam P", uri: "https://maps.google.com/contrib/1" }],
  },
};
const saved = { id: 42, source: "google", google_place_id: GID, display_name: "Museum of Art", attribution: "Google Maps" };

beforeEach(() => {
  jest.resetAllMocks();
  localStorage.clear();
  mockAuth = { isAuthenticated: true, loading: false };
  mockSearch = "";
  mockParams = { placeId: GID, id: "1" };
  bookmarksApi.list.mockResolvedValue({ data: [] });
  reviewsApi.forPlace.mockResolvedValue({ data: [] });
});

describe("Google place page", () => {
  test("shows live details, one photo with its author credit, and the Google Maps link", async () => {
    placesApi.googleDetails.mockResolvedValue({ data: details });
    render(<GooglePlacePage placeId={GID} />);
    expect(await screen.findByRole("heading", { level: 1, name: /Museum of Art/ })).toBeInTheDocument();
    expect(placesApi.googleDetails).toHaveBeenCalledWith(GID);
    expect(screen.getAllByLabelText("Google Maps").length).toBeGreaterThan(0);
    expect(screen.getByText("Museum")).toBeInTheDocument();
    expect(screen.getByText("1450 El Prado, San Diego, CA")).toBeInTheDocument();
    expect(screen.getByText("4.6")).toBeInTheDocument();
    expect(screen.getByText(/1,203 ratings/)).toBeInTheDocument();
    expect(screen.getByText("Moderate ($$)")).toBeInTheDocument();
    expect(screen.getByText("Monday: 9 AM - 5 PM")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Visit website" })).toHaveAttribute("href", "https://museum.example.test/");
    expect(screen.getByRole("link", { name: /open in google maps/i })).toHaveAttribute("href", "https://maps.google.com/?cid=123");
    expect(screen.getByRole("img", { name: "Museum of Art" })).toHaveAttribute("src", "https://lh3.example.test/photo.jpg");
    expect(screen.getByRole("link", { name: "Sam P" })).toHaveAttribute("href", "https://maps.google.com/contrib/1");
    expect(screen.getByText("$20")).toBeInTheDocument();
    expect(screen.getByText(/our estimate/)).toBeInTheDocument();
  });

  test("the heading is exactly the place name; the Google credit sits beside it, not inside it", async () => {
    placesApi.googleDetails.mockResolvedValue({ data: details });
    render(<GooglePlacePage placeId={GID} />);
    const heading = await screen.findByRole("heading", { level: 1, name: "Museum of Art" });
    expect(heading).toHaveTextContent(/^Museum of Art$/);
    expect(within(heading).queryByLabelText("Google Maps")).not.toBeInTheDocument();
    expect(within(heading.parentElement).getByLabelText("Google Maps")).toBeInTheDocument();
  });

  test("one page load asks only for the details; the bookmark check skips live-name lookups", async () => {
    placesApi.googleDetails.mockResolvedValue({ data: { ...details, local_place_id: 42 } });
    render(<GooglePlacePage placeId={GID} />);
    await screen.findByRole("heading", { level: 1, name: "Museum of Art" });
    expect(placesApi.googleDetails).toHaveBeenCalledTimes(1);
    expect(placesApi.get).not.toHaveBeenCalled(); // the saved row is not fetched just for state we already have
    expect(bookmarksApi.list).toHaveBeenCalledWith({ liveNames: false });
  });

  test("when Google is unavailable it shows 'Google place' and the built Maps link", async () => {
    placesApi.googleDetails.mockResolvedValue({
      data: { ...details, available: false, name: "Google place", maps_url: "https://www.google.com/maps/search/?api=1&query=Google&query_place_id=" + GID,
        photo: null, address: null, rating: null, weekday_descriptions: [], website_uri: null, price_level: null },
    });
    render(<GooglePlacePage placeId={GID} />);
    expect(await screen.findByRole("heading", { level: 1, name: /Google place/ })).toBeInTheDocument();
    expect(screen.getByText(/aren't available right now/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /open in google maps/i })).toHaveAttribute("href", expect.stringContaining("query_place_id="));
    expect(screen.queryByRole("img", { name: "Google place" })).not.toBeInTheDocument();
  });

  test("a photo without author names still credits Google Maps", async () => {
    placesApi.googleDetails.mockResolvedValue({ data: { ...details, photo: { ...details.photo, attributions: [] } } });
    render(<GooglePlacePage placeId={GID} />);
    const caption = (await screen.findByRole("img", { name: "Museum of Art" })).closest("figure");
    expect(within(caption).getByLabelText("Google Maps")).toBeInTheDocument();
  });

  test("a load error is shown", async () => {
    placesApi.googleDetails.mockRejectedValue(new Error("Could not validate credentials"));
    render(<GooglePlacePage placeId={GID} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not validate credentials");
  });

  test("Add to Trip saves the Google place first, then uses the normal add-stop call", async () => {
    localStorage.setItem("activeTripId", "7");
    placesApi.googleDetails.mockResolvedValue({ data: details });
    placesApi.saveGoogle.mockResolvedValue({ data: saved });
    tripsApi.get.mockResolvedValue({ data: { id: 7, status: "planned", stops: [] } });
    tripsApi.addStop.mockResolvedValue({});
    render(<GooglePlacePage placeId={GID} />);
    await userEvent.click(await screen.findByRole("button", { name: "Add to Trip" }));
    expect(placesApi.saveGoogle).toHaveBeenCalledWith(GID);
    expect(tripsApi.addStop).toHaveBeenCalledWith(7, { place_id: 42 });
    expect(await screen.findByText("Museum of Art was added to your trip.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "In your trip" })).toBeDisabled();
  });

  test("a place already in the trip says so", async () => {
    localStorage.setItem("activeTripId", "7");
    placesApi.googleDetails.mockResolvedValue({ data: details });
    placesApi.saveGoogle.mockResolvedValue({ data: saved });
    tripsApi.get.mockResolvedValue({ data: { id: 7, status: "planned", stops: [] } });
    tripsApi.addStop.mockRejectedValue({ response: { status: 409, data: { detail: "Already in your trip" } } });
    render(<GooglePlacePage placeId={GID} />);
    await userEvent.click(await screen.findByRole("button", { name: "Add to Trip" }));
    expect(await screen.findByText("Already in your trip")).toBeInTheDocument();
  });

  test("Bookmark saves the place first and can be undone", async () => {
    placesApi.googleDetails.mockResolvedValue({ data: details });
    placesApi.saveGoogle.mockResolvedValue({ data: saved });
    bookmarksApi.create.mockResolvedValue({ data: { id: 9 } });
    bookmarksApi.remove.mockResolvedValue({});
    render(<GooglePlacePage placeId={GID} />);
    await userEvent.click(await screen.findByRole("button", { name: "Bookmark" }));
    expect(bookmarksApi.create).toHaveBeenCalledWith(42);
    expect(await screen.findByRole("button", { name: "Bookmarked" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "Bookmarked" }));
    expect(bookmarksApi.remove).toHaveBeenCalledWith(9);
  });

  test("a failed save shows the server's message and nothing is added", async () => {
    placesApi.googleDetails.mockResolvedValue({ data: details });
    placesApi.saveGoogle.mockRejectedValue(new Error("Couldn't save this Google place right now"));
    render(<GooglePlacePage placeId={GID} />);
    await userEvent.click(await screen.findByRole("button", { name: "Add to Trip" }));
    expect(await screen.findByText("Couldn't save this Google place right now")).toBeInTheDocument();
    expect(tripsApi.addStop).not.toHaveBeenCalled();
  });

  test("an existing bookmark is recognised through the local row", async () => {
    placesApi.googleDetails.mockResolvedValue({ data: { ...details, local_place_id: 42 } });
    bookmarksApi.list.mockResolvedValue({ data: [{ id: 3, place_id: 42 }] });
    render(<GooglePlacePage placeId={GID} />);
    expect(await screen.findByRole("button", { name: "Bookmarked" })).toBeInTheDocument();
  });
});

describe("local place page", () => {
  const local = {
    ...balboa,
    source: "local",
    display_name: "Balboa Park",
    attribution: null,
    maps_url: null,
    description: "Gardens and museums.",
    cost_is_estimate: false,
    average_rating: 4.5,
    review_count: 2,
  };

  test("shows our data and reviews, with no Google credit", async () => {
    mockParams = { id: "1" };
    placesApi.get.mockResolvedValue({ data: local });
    reviewsApi.forPlace.mockResolvedValue({ data: [{ id: 1, rating: 5, comment: "Lovely" }] });
    render(<LocalPlacePage id={mockParams.id} />);
    expect(await screen.findByRole("heading", { level: 1, name: "Balboa Park" })).toBeInTheDocument();
    expect(screen.getByText("Gardens and museums.")).toBeInTheDocument();
    expect(screen.getByText("Lovely")).toBeInTheDocument();
    expect(screen.getByText("Free")).toBeInTheDocument();
    expect(screen.queryByLabelText("Google Maps")).not.toBeInTheDocument();
    // Our own places get a plain Google Maps search link (no API key, no Google data stored).
    expect(screen.getByRole("link", { name: /open in google maps/i })).toHaveAttribute(
      "href",
      `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`Balboa Park, ${local.city || "San Diego"}`)}`
    );
    expect(placesApi.get).toHaveBeenCalledWith("1");
  });

  test("anonymous visitors are sent to log in when they try to add", async () => {
    mockParams = { id: "1" };
    mockAuth = { isAuthenticated: false, loading: false };
    placesApi.get.mockResolvedValue({ data: local });
    render(<LocalPlacePage id={mockParams.id} />);
    await userEvent.click(await screen.findByRole("button", { name: "Add to Trip" }));
    expect(mockPush).toHaveBeenCalledWith("/login");
    expect(tripsApi.addStop).not.toHaveBeenCalled();
  });

  test("Add to Trip uses our place directly (no saving step)", async () => {
    mockParams = { id: "1" };
    localStorage.setItem("activeTripId", "7");
    placesApi.get.mockResolvedValue({ data: local });
    tripsApi.get.mockResolvedValue({ data: { id: 7, status: "planned", stops: [] } });
    tripsApi.addStop.mockResolvedValue({});
    render(<LocalPlacePage id={mockParams.id} />);
    await userEvent.click(await screen.findByRole("button", { name: "Add to Trip" }));
    expect(tripsApi.addStop).toHaveBeenCalledWith(7, { place_id: 1 });
    expect(placesApi.saveGoogle).not.toHaveBeenCalled();
    expect(await screen.findByText("Balboa Park was added to your trip.")).toBeInTheDocument();
  });

  test("an unknown place shows an error", async () => {
    mockParams = { id: "999" };
    placesApi.get.mockRejectedValue(new Error("Place not found"));
    render(<LocalPlacePage id={mockParams.id} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Place not found");
  });

  test("a saved Google place opened by its local id shows the live name with the credit", async () => {
    mockParams = { id: "42" };
    placesApi.get.mockResolvedValue({
      data: { ...saved, category: "museum", estimated_cost: 20, cost_is_estimate: true, maps_url: "https://maps.google.com/?cid=1" },
    });
    render(<LocalPlacePage id={mockParams.id} />);
    expect(await screen.findByRole("heading", { level: 1, name: /Museum of Art/ })).toBeInTheDocument();
    expect(screen.getAllByLabelText("Google Maps").length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: /open in google maps/i })).toHaveAttribute("href", "https://maps.google.com/?cid=1");
  });
});

describe("attribution pieces", () => {
  test("GoogleAttribution is a non-translated, unwrapped credit", () => {
    render(<GoogleAttribution />);
    const credit = screen.getByLabelText("Google Maps");
    expect(credit).toHaveAttribute("translate", "no");
    expect(credit).toHaveTextContent("Google Maps");
    expect(credit.className).toMatch(/whitespace-nowrap/);
  });

  test("PlaceTitle links a saved Google place to its map and credits Google; local names are plain text", () => {
    const { container, rerender } = render(
      <PlaceTitle place={{ display_name: "Museum of Art", attribution: "Google Maps", maps_url: "https://maps.google.com/?cid=1" }} />
    );
    expect(screen.getByRole("link", { name: "Museum of Art" })).toHaveAttribute("href", "https://maps.google.com/?cid=1");
    expect(screen.getByLabelText("Google Maps")).toBeInTheDocument();
    rerender(<PlaceTitle place={{ name: "Balboa Park", display_name: "Balboa Park", attribution: null }} />);
    expect(container).toHaveTextContent("Balboa Park");
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Google Maps")).not.toBeInTheDocument();
  });
});

describe("the /place route", () => {
  test("?google=ID opens the Google page behind login and checks the id first", async () => {
    mockSearch = `google=${GID}`;
    placesApi.googleDetails.mockResolvedValue({ data: details });
    render(<PlaceRoute />);
    expect(await screen.findByRole("heading", { level: 1, name: "Museum of Art" })).toBeInTheDocument();
    expect(placesApi.googleDetails).toHaveBeenCalledWith(GID);
  });

  test("logged-out visitors are asked to log in and nothing is fetched", async () => {
    mockSearch = `google=${GID}`;
    mockAuth = { isAuthenticated: false, loading: false };
    render(<PlaceRoute />);
    expect(await screen.findByRole("heading", { name: /not logged in/i })).toBeInTheDocument();
    expect(placesApi.googleDetails).not.toHaveBeenCalled();
  });

  test.each(["short", "has space in id", "bad$id__________", "x".repeat(300), ""])("a bad Google id (%j) is rejected before any API call", async (bad) => {
    mockSearch = `google=${encodeURIComponent(bad)}`;
    render(<PlaceRoute />);
    expect(await screen.findByRole("alert")).toHaveTextContent("valid place link");
    expect(placesApi.googleDetails).not.toHaveBeenCalled();
  });

  test("?id=N opens one of our places", async () => {
    mockSearch = "id=1";
    placesApi.get.mockResolvedValue({ data: { ...balboa, source: "local", display_name: "Balboa Park", cost_is_estimate: false } });
    render(<PlaceRoute />);
    expect(await screen.findByRole("heading", { level: 1, name: "Balboa Park" })).toBeInTheDocument();
    expect(placesApi.get).toHaveBeenCalledWith("1");
  });

  test.each(["", "id=abc", "id=1;drop", "id=-3"])("a missing or bad id (%j) shows a friendly error", async (search) => {
    mockSearch = search;
    render(<PlaceRoute />);
    expect(await screen.findByRole("alert")).toHaveTextContent("couldn't find that place");
    expect(placesApi.get).not.toHaveBeenCalled();
  });
});
