import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { language, ready, sceneUrl, screenshot } from "./helpers";

test("production build refuses synthetic URL even when API permits test data", async ({
  page,
}) => {
  const requests: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/")) requests.push(request.url());
  });
  await page.goto("http://127.0.0.1:5178/?data_kind=synthetic_test");
  await expect(page.getByRole("alert")).toBeVisible();
  expect(requests).toEqual([]);
});

test("tile failure is visible and does not become a successful empty overlay", async ({
  page,
}) => {
  await page.route(/\/tiles\/petropavl\/\d+\/\d+\/\d+\.png/, (route) =>
    route.fulfill({ status: 503, contentType: "application/json", body: "{}" }),
  );
  await page.goto(sceneUrl());
  await expect(page.locator(".application")).toHaveAttribute(
    "data-map-state",
    "error",
  );
  await expect(page.locator(".tile-notice")).toBeVisible();
  await screenshot(page, "tg28-tile-error");
});

test("version mismatch withholds the map and ignores credential-bearing error content", async ({
  page,
}) => {
  await page.route("**/api/v1/tiles/petropavl/legend?**", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    data.version.run_id = "incorrect-run";
    await route.fulfill({ response, json: data });
  });
  await page.goto(sceneUrl());
  await expect(page.locator(".error-card")).toBeVisible();
  await expect(page.locator(".leaflet-tile")).toHaveCount(0);
  await expect(page.locator(".application")).toHaveAttribute("data-run", "");
});

test("API errors can be retried and server text is never rendered", async ({
  page,
}) => {
  await page.route("**/api/v1/cities?**", (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      body: '{"password":"private","uri":"file:///C:/private.tif"}',
    }),
  );
  await page.goto(sceneUrl());
  await expect(page.getByRole("alert")).toBeVisible();
  expect(await page.locator("body").innerText()).not.toContain("private");
  await page.unroute("**/api/v1/cities?**");
  await page.getByRole("button", { name: "Try again", exact: true }).click();
  await ready(page);
});

test("rapid city change does not apply a delayed previous city response", async ({
  page,
}) => {
  await page.route("**/api/v1/summary?city=petropavl&**", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 350));
    try {
      await route.continue();
    } catch {
      return;
    }
  });
  await page.goto(sceneUrl());
  await expect(page.locator(".city-buttons button").nth(1)).toBeEnabled();
  await page.locator(".city-buttons button").nth(1).click();
  await ready(page);
  await expect(page.locator(".application")).toHaveAttribute(
    "data-city",
    "oral",
  );
  await expect(page.locator(".application")).toHaveAttribute(
    "data-run",
    "synthetic-web-oral",
  );
  await expect(page.locator(".legend-list")).toBeVisible();
});

test("responsive layout and accessible controls retain the approved desktop hierarchy", async ({
  page,
}) => {
  await page.goto(sceneUrl());
  await ready(page);
  await language(page, "ru");
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(results.violations).toEqual([]);
  await page.setViewportSize({ width: 760, height: 900 });
  await expect(page.locator(".map-stage")).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await screenshot(page, "tg28-responsive-760");
  await page.setViewportSize({ width: 375, height: 812 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await expect(page.locator(".city-buttons button")).toHaveCount(4);
});
