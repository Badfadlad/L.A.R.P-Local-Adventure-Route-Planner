import { render, screen } from "@testing-library/react";
import TripCard from "@/components/trips/TripCard";
import TripList from "@/components/TripList";

jest.mock("@/api/api", () => ({
  getErrorMessage: (_e, fallback) => fallback,
  tripsApi: {
    list: jest.fn(() =>
      Promise.resolve({ data: [{ id: 1, name: "Saturday", destination: "San Diego", status: "planned", stop_count: 3, estimated_total: 32.44 }] })
    ),
  },
}));
jest.mock("@/context/AuthContext", () => ({ useAuth: () => ({ isAuthenticated: true, loading: false }) }));

// The Route Builder shows $32.44; every other trip total must show the same cents.
test("the trip card shows the total with cents", () => {
  render(<TripCard trip={{ id: 1, name: "Saturday", status: "planned", stop_count: 3, estimated_total: 32.44 }} />);
  expect(screen.getByText("$32.44 Estimated")).toBeInTheDocument();
});

test("the home trip list shows the total with cents", async () => {
  render(<TripList />);
  expect(await screen.findByText("$32.44 estimated")).toBeInTheDocument();
});
