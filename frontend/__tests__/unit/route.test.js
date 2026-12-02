import {
  buildBudget,
  buildSchedule,
  formatClock,
  formatDuration,
  haversineMiles,
  moveItem,
  optimizeOrder,
  parseTime,
  routeFromTrip,
  toApiTime,
} from "@/lib/route";

const balboa = { id: 1, name: "Balboa Park", latitude: 32.7341, longitude: -117.1446, estimated_cost: 0 };
const prado = { id: 2, name: "The Prado", latitude: 32.7314, longitude: -117.1505, estimated_cost: 32 };
const coffee = { id: 3, name: "Better Buzz Coffee", latitude: 32.748, longitude: -117.2181, estimated_cost: 12 };
const garden = { id: 4, name: "Japanese Friendship Garden", latitude: 32.7301, longitude: -117.149, estimated_cost: 16 };

const stop = (id, place, extra = {}) => ({ id, place, cost: place.estimated_cost, ...extra });

describe("distance", () => {
  test("same point is 0 miles", () => {
    expect(haversineMiles(balboa, balboa)).toBe(0);
  });

  test("Balboa Park to The Prado is a short walk (~0.4 mi)", () => {
    expect(haversineMiles(balboa, prado)).toBeGreaterThan(0.3);
    expect(haversineMiles(balboa, prado)).toBeLessThan(0.5);
  });

  test("missing coordinates count as 0 instead of crashing", () => {
    expect(haversineMiles(balboa, { name: "Nowhere" })).toBe(0);
  });
});

describe("time helpers", () => {
  test.each([
    ["09:00:00", 540],
    ["13:05", 785],
    ["", null],
    ["nope", null],
  ])("parseTime(%p) -> %p", (input, expected) => {
    expect(parseTime(input)).toBe(expected);
  });

  test.each([
    [0, "12:00 AM"],
    [540, "9:00 AM"],
    [720, "12:00 PM"],
    [810, "1:30 PM"],
  ])("formatClock(%p) -> %p", (minutes, expected) => {
    expect(formatClock(minutes)).toBe(expected);
  });

  test("toApiTime pads hours and minutes", () => {
    expect(toApiTime(9 * 60 + 5)).toBe("09:05");
  });

  test.each([
    [45, "45 min"],
    [60, "1 hr"],
    [75, "1 hr 15 min"],
    [0, "0 min"],
  ])("formatDuration(%p) -> %p", (minutes, expected) => {
    expect(formatDuration(minutes)).toBe(expected);
  });
});

describe("buildSchedule", () => {
  const legs = [{ minutes: 15, miles: 0.5, cost: 0 }];

  test("each stop starts after the last one ends plus the backend's travel time", () => {
    const stops = [stop(10, balboa, { duration_minutes: 60 }), stop(11, prado, { duration_minutes: 30 })];
    const [first, second] = buildSchedule(stops, { startTime: "09:00", legs });
    expect(first.arrive).toBe(540);
    expect(first.depart).toBe(600);
    expect(first.legBefore).toBeNull();
    expect(second.legBefore).toBe(legs[0]);
    expect(second.arrive).toBe(615);
    expect(second.depart).toBe(645);
  });

  test("without legs there is no travel time", () => {
    const stops = [stop(10, balboa, { duration_minutes: 60 }), stop(11, prado)];
    expect(buildSchedule(stops, { startTime: "09:00" })[1].arrive).toBe(600);
  });

  test("a later planned arrival time is respected", () => {
    const stops = [stop(10, balboa, { duration_minutes: 30 }), stop(11, prado, { arrival_time: "12:30:00" })];
    expect(buildSchedule(stops, { startTime: "09:00", legs })[1].arrive).toBe(750);
  });

  test("stay length: the stop override, then the place's typical time, then 60 minutes", () => {
    const stops = [
      stop(1, { ...balboa, typical_duration_minutes: 120 }),
      stop(2, prado, { duration_minutes: 20 }),
      stop(3, coffee),
    ];
    expect(buildSchedule(stops).map((s) => s.duration)).toEqual([120, 20, 60]);
  });
});

describe("buildBudget (the backend does the math)", () => {
  test("shapes the backend numbers for the card without recalculating", () => {
    const stops = [stop(1, coffee), stop(2, prado)];
    const budget = buildBudget(stops, { budget: 100, stopsTotal: 44, transportCost: 7.5, total: 51.5, remaining: 48.5 });
    expect(budget.items).toEqual([
      { id: 1, name: "Better Buzz Coffee", cost: 12 },
      { id: 2, name: "The Prado", cost: 32 },
    ]);
    expect(budget).toMatchObject({ stopsTotal: 44, transportCost: 7.5, total: 51.5, budget: 100, remaining: 48.5 });
  });

  test("no budget set -> budget and remaining are null", () => {
    const budget = buildBudget([stop(1, prado)], { stopsTotal: 32, total: 32 });
    expect(budget.budget).toBeNull();
    expect(budget.remaining).toBeNull();
  });
});

describe("reordering", () => {
  test("moveItem moves without changing the original", () => {
    const list = ["a", "b", "c"];
    expect(moveItem(list, 0, 2)).toEqual(["b", "c", "a"]);
    expect(list).toEqual(["a", "b", "c"]);
    expect(moveItem(list, 0, 5)).toBe(list);
  });

  test("optimizeOrder keeps the first stop and visits the closest next", () => {
    // coffee -> garden -> balboa -> prado zig-zags; optimized should group the Balboa Park stops.
    const stops = [stop(1, coffee), stop(2, balboa), stop(3, garden), stop(4, prado)];
    const ordered = optimizeOrder(stops);
    expect(ordered[0].id).toBe(1);
    expect(ordered).toHaveLength(4);
    const total = (list) => list.slice(1).reduce((sum, s, i) => sum + haversineMiles(list[i].place, s.place), 0);
    expect(total(ordered)).toBeLessThanOrEqual(total(stops));
  });
});

describe("routeFromTrip", () => {
  test("builds the route-estimate shape from a trip detail without recalculating money", () => {
    const trip = {
      legs: [
        { miles: 1.2, minutes: 10 },
        { miles: 0.5, minutes: 5 },
      ],
      transport_cost: 3.5,
      stops_total: 44,
      estimated_total: 47.5,
      remaining_budget: 52.5,
    };
    expect(routeFromTrip(trip)).toMatchObject({
      total_miles: 1.7,
      total_minutes: 15,
      transport_cost: 3.5,
      stops_total: 44,
      estimated_total: 47.5,
      remaining_budget: 52.5,
      estimated: true,
    });
    expect(routeFromTrip({ transport_cost: 0 }).legs).toEqual([]);
  });
});
