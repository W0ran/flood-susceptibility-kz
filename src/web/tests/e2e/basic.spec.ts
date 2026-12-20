import { expect, test } from "@playwright/test";
import { fixture, language, ready, sceneUrl, screenshot } from "./helpers";

test("real catalogue gives four cities and an honest empty map", async ({
  page,
}, info) => {
  const forbidden: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("synthetic_test")) forbidden.push(request.url());
  });
  await page.goto("http://127.0.0.1:5178/");
  await expect(page.locator(".application")).toHaveAttribute(
    "data-map-state",
    "empty",
  );
  await expect(page.locator(".city-buttons button")).toHaveCount(4);
  await expect(page.locator(".leaflet-tile")).toHaveCount(0);
  expect(forbidden).toEqual([]);
  await language(page, "ru");
  await expect(page.getByText("Реальных результатов пока нет")).toBeVisible();
  if (info.project.name === "chromium")
    await screenshot(page, "tg28-real-empty-ru");
});

test("real API tiles, legend, district ranking and pinned identity stay consistent", async ({
  page,
  request,
}, info) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(sceneUrl());
  await ready(page);
  const metadata = await request.get(
    "http://127.0.0.1:5179/api/v1/summary?city=petropavl&run_id=synthetic-web-petropavl&data_kind=synthetic_test",
  );
  expect(metadata.ok()).toBe(true);
  const summary = await metadata.json();
  await expect(page.locator(".application")).toHaveAttribute(
    "data-grid",
    summary.version.grid_sha256,
  );
  await expect(page.locator(".application")).toHaveAttribute(
    "data-classification",
    summary.version.classification_id,
  );
  await expect(page.locator(".legend-list li")).toHaveCount(5);
  const palette = await page
    .locator(".legend-list .swatch")
    .evaluateAll((elements) =>
      elements.map((element) => (element as HTMLElement).style.backgroundColor),
    );
  expect(palette).toHaveLength(5);
  const districts = summary.version.boundaries.filter(
    (boundary: { version: string }) => boundary.version === "synthetic-web-v1",
  );
  const rows = await Promise.all(
    districts.map(async (boundary: { boundary_id: number; name: string }) => {
      const response = await request.get(
        `http://127.0.0.1:5179/api/v1/summary?city=petropavl&run_id=synthetic-web-petropavl&data_kind=synthetic_test&boundary_id=${boundary.boundary_id}`,
      );
      return await response.json();
    }),
  );
  rows.sort(
    (a, b) => (b.high_very_high_share ?? -1) - (a.high_very_high_share ?? -1),
  );
  expect(await page.locator(".district-name").allTextContents()).toEqual(
    rows.map(
      (row, index) =>
        (row.high_very_high_share === null ? "" : `${index + 1}. `) +
        row.boundary.name,
    ),
  );
  await expect(page.locator(".district-missing")).toHaveCount(1);
  const selected = rows[0];
  await page
    .locator("#district-select")
    .selectOption(String(selected.boundary.boundary_id));
  await expect(page.locator(".statistics h2")).toHaveText(
    selected.boundary.name,
  );
  const shares = await page
    .locator(".statistics .area-table tr td:first-of-type")
    .allTextContents();
  expect(shares).toEqual(
    selected.classes.map((entry: { share_valid_area: number | null }) =>
      entry.share_valid_area === null
        ? "—"
        : new Intl.NumberFormat("en", {
            style: "percent",
            maximumFractionDigits: 1,
          }).format(entry.share_valid_area),
    ),
  );
  await expect(page).toHaveURL(/boundary_id=/);
  const mapDistrict = page.getByRole("button", {
    name: selected.boundary.name,
    exact: true,
  });
  await expect(mapDistrict).toHaveAttribute("aria-pressed", "true");
  await mapDistrict.press("Enter");
  await expect(page.locator(".statistics h2")).toHaveText(
    selected.boundary.name,
  );
  await page
    .getByLabel("District boundaries", { exact: true })
    .selectOption("synthetic-web-v2");
  await ready(page);
  await expect(page.locator("#district-select")).toHaveValue("");
  await expect(page.locator(".district-list li")).toHaveCount(3);
  expect(
    await page
      .locator(".site-header")
      .evaluate((element) => getComputedStyle(element).backgroundColor),
  ).toBe("rgb(255, 255, 255)");
  expect(
    await page
      .locator(".city-panel")
      .evaluate((element) => element.getBoundingClientRect().width),
  ).toBe(320);
  expect(errors).toEqual([]);
  if (info.project.name === "chromium") {
    await language(page, "ru");
    await screenshot(page, "tg28-synthetic-city-ru");
    await language(page, "kk");
    await screenshot(page, "tg28-synthetic-city-kk");
    await language(page, "en");
    await screenshot(page, "tg28-synthetic-city-en");
  }
});

test("city changes, navigation, zoom and language persistence work", async ({
  page,
}) => {
  await page.goto(sceneUrl());
  await ready(page);
  for (const scene of fixture.scenes) {
    await page
      .locator(`.city-buttons button`)
      .nth(["petropavl", "oral", "kulsary", "atyrau"].indexOf(scene.city))
      .click();
    await ready(page);
    await expect(page.locator(".application")).toHaveAttribute(
      "data-city",
      scene.city,
    );
    await expect(page.locator(".application")).toHaveAttribute(
      "data-run",
      scene.run_id,
    );
  }
  await page.goBack();
  await ready(page);
  await expect(page.locator(".application")).toHaveAttribute(
    "data-city",
    "kulsary",
  );
  await page.goForward();
  await ready(page);
  await expect(page.locator(".application")).toHaveAttribute(
    "data-city",
    "atyrau",
  );
  await page.getByRole("button", { name: "Zoom in", exact: true }).click();
  await ready(page);
  await page.getByRole("button", { name: "Zoom out", exact: true }).click();
  await ready(page);
  const map = page.locator(".leaflet-surface");
  await expect(map).not.toHaveClass(/leaflet-zoom-anim/);
  const beforePan = await page
    .locator(".leaflet-map-pane")
    .getAttribute("style");
  const box = await map.boundingBox();
  expect(box).not.toBeNull();
  await page.mouse.move(box!.x + 80, box!.y + box!.height / 2);
  await page.mouse.down();
  await page.mouse.move(box!.x + 140, box!.y + box!.height / 2 + 30, {
    steps: 6,
  });
  await expect(page.locator(".leaflet-map-pane")).not.toHaveAttribute(
    "style",
    beforePan || "",
  );
  await page.mouse.up();
  await page.getByRole("button", { name: "Show full mapped area" }).click();
  await ready(page);
  await language(page, "kk");
  await page.reload();
  await ready(page);
  await expect(page.locator("html")).toHaveAttribute("lang", "kk");
});
