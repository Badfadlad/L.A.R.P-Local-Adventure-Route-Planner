// Google Maps must load on a map page reached by a click inside the app, not only on a fresh
// page load: Next.js keeps the first page's Content-Security-Policy during client-side navigation.
// Google is stubbed: the browser key comes from a mocked /config/public, and the Maps script is a
// tiny local stub, so no real Google request is ever made. A script the CSP blocks never reaches
// the network, so "the stub was requested" proves the policy allowed it.
import { expect, test } from "@playwright/test";
import { API, signUpWithApi, uniqueUser } from "./helpers";

const STUB_MAPS_SCRIPT = `
  window.google.maps.importLibrary = () => Promise.reject(new Error("stubbed Google Maps"));
  window.google.maps.__ib__();
`;

async function stubGoogleMaps(page) {
  const state = { scriptRequests: 0 };
  await page.addInitScript(() => {
    window.__cspViolations = [];
    document.addEventListener("securitypolicyviolation", (e) => window.__cspViolations.push(`${e.violatedDirective} ${e.blockedURI}`));
  });
  await page.route(`${API}/config/public`, (route) =>
    route.fulfill({ json: { maps_browser_key: "test-browser-key", maps_map_id: null } })
  );
  await page.route("https://maps.googleapis.com/**", (route) => {
    state.scriptRequests += 1;
    return route.fulfill({ contentType: "text/javascript", body: STUB_MAPS_SCRIPT });
  });
  return state;
}

const cspViolations = (page) => page.evaluate(() => window.__cspViolations);

test("a map page reached by client-side navigation may load Google Maps", async ({ page, request }) => {
  const maps = await stubGoogleMaps(page);

  // Home -> place details, by clicking a result (logged out: logged in, the prompt plans a trip instead)
  await page.goto("/");
  await page.waitForLoadState("networkidle");
  await expect(page.getByText("La Jolla Cove").first()).toBeVisible(); // the page is ready (its place list loaded)
  await page.getByLabel("What kind of day do you want?").fill("Parks and lunch under $60");
  await page.getByRole("button", { name: "Plan my day" }).click();
  const results = page.getByRole("region", { name: "Recommended for you" });
  await results.getByRole("link", { name: "Balboa Park" }).click();
  await expect(page).toHaveURL(/\/place\?id=/);
  await expect(page.getByRole("heading", { level: 1, name: "Balboa Park" })).toBeVisible();
  await expect.poll(() => maps.scriptRequests).toBeGreaterThan(0);
  expect(await cspViolations(page)).toEqual([]);

  // Log in with a trip, then Home -> Plan a Trip, by clicking the header link (a fresh document so the loader starts over)
  const user = uniqueUser("csp");
  const token = await signUpWithApi(page, request, user);
  const headers = { Authorization: `Bearer ${token}` };
  const places = await (await request.get(`${API}/places`)).json();
  const balboa = places.find((p) => p.name === "Balboa Park");
  const trip = await (
    await request.post(`${API}/trips`, { headers, data: { name: "CSP trip", stops: [{ place_id: balboa.id }] } })
  ).json();
  await page.addInitScript((id) => localStorage.setItem("activeTripId", String(id)), trip.id);
  maps.scriptRequests = 0;
  await page.goto("/");
  await page.waitForLoadState("networkidle");
  // The header link on desktop, the tab bar on phones.
  await page.locator('a[href="/plan"]:visible').first().click();
  await expect(page.getByRole("heading", { name: "Build your route" })).toBeVisible();
  await expect.poll(() => maps.scriptRequests).toBeGreaterThan(0);
  expect(await cspViolations(page)).toEqual([]);
});
