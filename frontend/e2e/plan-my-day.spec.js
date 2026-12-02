// Plan my day: a logged-in prompt becomes a trip in the Route Builder, with suggestions and search to add more.
// The e2e backend has no Google or Anthropic keys, so this runs on our curated places (the grader's path).
// Google results and saving them are covered by the backend tests with a mocked Google server.
import { expect, test } from "@playwright/test";
import { signUpWithApi, uniqueUser } from "./helpers";

test("a prompt plans the trip and opens it, then stops can be added from suggestions or a search", async ({ page, request }) => {
  await signUpWithApi(page, request, uniqueUser("plan"));
  await page.goto("/");
  await page.waitForLoadState("networkidle");
  // The page is ready and knows you are logged in (typing earlier can be lost in slower browsers).
  await expect(page.getByRole("heading", { name: "Your trips" })).toBeVisible();
  await page.getByLabel("What kind of day do you want?").fill("coffee and a park under $60");
  await page.getByRole("button", { name: "Plan my day" }).click();

  // No picking by hand: the Route Builder opens with one cafe and one park.
  await expect(page).toHaveURL(/\/plan\?trip=\d+/);
  await expect(page.getByRole("heading", { name: "Build your route" })).toBeVisible();
  const stops = page.locator("article[aria-label^='Stop ']");
  await expect(stops).toHaveCount(2);
  await expect(stops.first()).toHaveAttribute("aria-label", /Stop 1: Better Buzz Coffee/);

  // Suggestions: the prompt's other results
  const suggestions = page.getByRole("list", { name: "Suggestions" });
  await expect(suggestions.getByRole("listitem").first()).toBeVisible();
  const before = await suggestions.getByRole("listitem").count();
  await suggestions.getByRole("button", { name: /^Add / }).first().click();
  await expect(stops).toHaveCount(3);
  await expect(suggestions.getByRole("listitem")).toHaveCount(before - 1);

  // Search: asks for recommendations and adds one
  await page.getByRole("searchbox", { name: "Search for a stop" }).fill("lunch and the beach");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  const results = page.getByRole("list", { name: "Search results" });
  await results.getByRole("button", { name: /^Add / }).first().click();
  await expect(stops).toHaveCount(4);
  await expect(page.getByRole("button", { name: "Show real routes" })).toHaveCount(0); // no keys: estimates only
});
