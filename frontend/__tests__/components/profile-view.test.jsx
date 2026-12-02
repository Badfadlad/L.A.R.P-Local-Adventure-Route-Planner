import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import ProfileView from "@/components/profile/ProfileView";
import { usersApi, tripsApi, bookmarksApi, reviewsApi } from "@/api/api";
import { balboa, coffee, trip as baseTrip } from "@/stories/fixtures";

jest.mock("@/api/api", () => ({
  usersApi: { profile: jest.fn(), updateProfile: jest.fn() },
  tripsApi: { list: jest.fn(), get: jest.fn(), create: jest.fn(), addStop: jest.fn() },
  bookmarksApi: { list: jest.fn(), remove: jest.fn() },
  reviewsApi: { mine: jest.fn(), create: jest.fn() },
  getErrorMessage: (e, f) => e?.message ?? f ?? "Something went wrong",
}));

let mockSearch = "";
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => "/profile",
  useSearchParams: () => new URLSearchParams(mockSearch),
}));

const me = {
  id: 1,
  username: "anay",
  display_name: "Anay P",
  home_city: "San Diego",
  bio: "Loves tacos",
  trip_count: 1,
  bookmark_count: 1,
  review_count: 0,
};
const completedTrip = { ...baseTrip, id: 8, name: "Beach day", status: "completed", stop_count: 1 };
const bookmark = { id: 5, place_id: balboa.id, place: balboa, note: null };

function mockData({ profile = me, trips = [completedTrip], bookmarks = [bookmark], reviews = [] } = {}) {
  usersApi.profile.mockResolvedValue({ data: profile });
  tripsApi.list.mockResolvedValue({ data: trips });
  bookmarksApi.list.mockResolvedValue({ data: bookmarks });
  reviewsApi.mine.mockResolvedValue({ data: reviews });
  tripsApi.get.mockResolvedValue({ data: { id: 8, stops: [{ id: 1, place: coffee }] } });
}

beforeEach(() => {
  jest.resetAllMocks();
  localStorage.clear();
  mockSearch = "";
});

test("shows the profile header, stats and tab counts", async () => {
  mockData();
  render(<ProfileView />);
  expect(await screen.findByRole("heading", { name: "Anay P" })).toBeInTheDocument();
  expect(screen.getByText("@anay · San Diego")).toBeInTheDocument();
  expect(screen.getByText("Loves tacos")).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "Trips (1)" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "Bookmarks (1)" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "Reviews (0)" })).toBeInTheDocument();
});

test("falls back to the username when there is no display name", async () => {
  mockData({ profile: { ...me, display_name: null, home_city: null } });
  render(<ProfileView />);
  expect(await screen.findByRole("heading", { name: "anay" })).toBeInTheDocument();
  expect(screen.getByText("@anay")).toBeInTheDocument();
});

test("shows an error when the profile cannot be loaded", async () => {
  usersApi.profile.mockRejectedValue(new Error("Unable to load your profile."));
  tripsApi.list.mockResolvedValue({ data: [] });
  bookmarksApi.list.mockResolvedValue({ data: [] });
  reviewsApi.mine.mockResolvedValue({ data: [] });
  render(<ProfileView />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Unable to load your profile.");
});

test("editing the profile sends the cleaned values and confirms", async () => {
  mockData();
  usersApi.updateProfile.mockResolvedValue({});
  render(<ProfileView />);
  await userEvent.click(await screen.findByRole("button", { name: /edit profile/i }));
  const name = await screen.findByLabelText("Display name");
  expect(name).toHaveValue("Anay P");
  await userEvent.clear(name);
  await userEvent.type(name, "Anay Papavadze");
  await userEvent.clear(screen.getByLabelText("Bio"));
  await userEvent.click(screen.getByRole("button", { name: "Save profile" }));
  expect(usersApi.updateProfile).toHaveBeenCalledWith({
    display_name: "Anay Papavadze",
    home_city: "San Diego",
    bio: null,
  });
  expect(await screen.findByText("Profile updated.")).toBeInTheDocument();
});

test("a failed profile save shows the error in the dialog", async () => {
  mockData();
  usersApi.updateProfile.mockRejectedValue(new Error("Profile rejected"));
  render(<ProfileView />);
  await userEvent.click(await screen.findByRole("button", { name: /edit profile/i }));
  await userEvent.click(await screen.findByRole("button", { name: "Save profile" }));
  expect(await screen.findByText("Profile rejected")).toBeInTheDocument();
});

test("removing a bookmark calls the API and updates the counts", async () => {
  mockData();
  bookmarksApi.remove.mockResolvedValue({});
  mockSearch = "tab=bookmarks";
  render(<ProfileView />);
  await userEvent.click(await screen.findByRole("button", { name: "Remove bookmark for Balboa Park" }));
  expect(bookmarksApi.remove).toHaveBeenCalledWith(5);
  expect(await screen.findByText("Removed Balboa Park from your bookmarks.")).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "Bookmarks (0)" })).toBeInTheDocument();
});

test("adding a bookmarked place to the active trip", async () => {
  mockData();
  tripsApi.create.mockResolvedValue({ data: { id: 9 } });
  tripsApi.addStop.mockResolvedValue({});
  mockSearch = "tab=bookmarks";
  render(<ProfileView />);
  await userEvent.click(await screen.findByRole("button", { name: "Add Balboa Park to your trip" }));
  expect(tripsApi.addStop).toHaveBeenCalledWith(9, { place_id: balboa.id });
  expect(await screen.findByText("Balboa Park was added to your trip.")).toBeInTheDocument();
  expect(localStorage.getItem("activeTripId")).toBe("9");
});

test("lists existing reviews", async () => {
  mockData({
    reviews: [{ id: 1, place_id: 2, place: coffee, rating: 4, comment: "Great flat white", created_at: "2026-10-18T10:00:00Z" }],
  });
  mockSearch = "tab=reviews";
  render(<ProfileView />);
  expect(await screen.findByText("Great flat white")).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "Reviews (1)" })).toBeInTheDocument();
});

test("reviewing a visited place posts the review and moves on", async () => {
  mockData();
  const created = { id: 2, place_id: coffee.id, place: coffee, rating: 5, comment: "Lovely", created_at: "2026-10-18T10:00:00Z" };
  reviewsApi.create.mockResolvedValue({ data: created });
  render(<ProfileView />);
  const form = await screen.findByRole("form", { name: "Review Better Buzz Coffee" });
  await userEvent.click(within(form).getByRole("radio", { name: /5/ }));
  await userEvent.type(within(form).getByLabelText("Write a short review"), "Lovely");
  await userEvent.click(within(form).getByRole("button", { name: "Submit Review" }));
  expect(reviewsApi.create).toHaveBeenCalledWith({ place_id: coffee.id, trip_id: 8, rating: 5, comment: "Lovely" });
  expect(await screen.findByText("Thanks! Your review of Better Buzz Coffee was posted.")).toBeInTheDocument();
  expect(await screen.findByText(/all caught up/i)).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "Reviews (1)" })).toBeInTheDocument();
});

test("review requires a rating", async () => {
  mockData();
  render(<ProfileView />);
  const form = await screen.findByRole("form", { name: "Review Better Buzz Coffee" });
  await userEvent.click(within(form).getByRole("button", { name: "Submit Review" }));
  expect(await within(form).findByRole("alert")).toBeInTheDocument();
  expect(reviewsApi.create).not.toHaveBeenCalled();
});

test("skipping a review hides it for this visit", async () => {
  mockData();
  render(<ProfileView />);
  await userEvent.click(await screen.findByRole("button", { name: "Skip for now" }));
  expect(await screen.findByText(/all caught up/i)).toBeInTheDocument();
});

test("without completed trips the review section explains how to get started", async () => {
  mockData({ trips: [], bookmarks: [] });
  render(<ProfileView />);
  expect(await screen.findByText(/mark a trip as completed/i)).toBeInTheDocument();
  expect(tripsApi.get).not.toHaveBeenCalled();
});

test("a bookmarked place that is already a stop says so and is marked as added", async () => {
  mockData();
  tripsApi.create.mockResolvedValue({ data: { id: 9 } });
  tripsApi.addStop.mockRejectedValue({ response: { status: 409, data: { detail: "Already in your trip" } } });
  mockSearch = "tab=bookmarks";
  render(<ProfileView />);
  await userEvent.click(await screen.findByRole("button", { name: "Add Balboa Park to your trip" }));
  expect(await screen.findByText("Already in your trip")).toBeInTheDocument();
  expect(screen.queryByText(/was added to your trip/)).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Balboa Park is in your trip" })).toBeDisabled();
});

test("other errors when adding to the trip still show the real message", async () => {
  mockData();
  tripsApi.create.mockResolvedValue({ data: { id: 9 } });
  tripsApi.addStop.mockRejectedValue(new Error("Trip is full"));
  mockSearch = "tab=bookmarks";
  render(<ProfileView />);
  await userEvent.click(await screen.findByRole("button", { name: "Add Balboa Park to your trip" }));
  expect(await screen.findByText("Trip is full")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Add Balboa Park to your trip" })).toBeEnabled();
});

test("saved Google places show their live name, a Maps link and the credit in bookmarks", async () => {
  const googlePlace = {
    id: 42, name: null, display_name: "Museum of Art", source: "google", attribution: "Google Maps",
    maps_url: "https://maps.google.com/?cid=1", category: "museum", estimated_cost: 20,
  };
  mockData({ bookmarks: [{ id: 6, place_id: 42, place: googlePlace, note: null }] });
  mockSearch = "tab=bookmarks";
  render(<ProfileView />);
  const card = (await screen.findByRole("heading", { level: 3, name: /Museum of Art/ })).closest("article");
  expect(within(card).getByRole("link", { name: "Museum of Art" })).toHaveAttribute("href", "https://maps.google.com/?cid=1");
  expect(within(card).getByLabelText("Google Maps")).toBeInTheDocument();
  expect(within(card).getByRole("button", { name: "Remove bookmark for Museum of Art" })).toBeInTheDocument();
});

test("a saved Google place in a review shows its live name with the credit", async () => {
  const googlePlace = {
    id: 42, name: null, display_name: "Google place", source: "google", attribution: "Google Maps",
    maps_url: "https://www.google.com/maps/search/?api=1&query=Google&query_place_id=x", category: "museum",
  };
  mockData({ reviews: [{ id: 1, place_id: 42, place: googlePlace, rating: 4, comment: "Nice", created_at: "2026-10-18T10:00:00Z" }] });
  mockSearch = "tab=reviews";
  render(<ProfileView />);
  const item = (await screen.findByText("Nice")).closest("li");
  expect(within(item).getByText("Google place")).toBeInTheDocument();
  expect(within(item).getByLabelText("Google Maps")).toBeInTheDocument();
});
