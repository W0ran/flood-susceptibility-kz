import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { fixture, language, ready, sceneUrl, screenshot } from "./helpers";
import type { Location } from "../../app/geocoder";

async function search(page: Page, value: string) {
  const field = page.locator(".search-box input");
  await field.fill(value);
  await field.press("Enter");
}

test("coordinates bypass address lookup and return the exact source pixel", async ({
  page,
}, info) => {
  const lookups: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes("/geocoder/")) lookups.push(r.url());
  });
  await page.goto(
    "/?city=petropavl&run_id=synthetic-maps-v1&data_kind=synthetic_test",
  );
  await ready(page);
  const [lon, lat] = fixture.point;
  await search(page, "91, 69");
  await expect(page.getByRole("alert")).toContainText("latitude");
  const response = page.waitForResponse((r) =>
    r.url().includes("/api/v1/explain?"),
  );
  await search(page, lat + ", " + lon);
  const cell = await (await response).json();
  expect(cell.version.run_id).toBe("synthetic-maps-v1");
  expect(cell.version.data_kind).toBe("synthetic_test");
  expect([cell.lat, cell.lon]).toEqual([lat, lon]);
  const card = page.locator(".point-card");
  await expect(card.locator("strong")).toHaveText(
    ["Very low", "Low", "Moderate", "High", "Very high"][cell.class_id - 1]!,
  );
  await expect(card).toContainText(
    new Intl.NumberFormat("en", { maximumFractionDigits: 4 }).format(
      cell.score,
    ),
  );
  await expect(page.locator(".location-marker")).toBeVisible();
  if (info.project.name === "chromium")
    await screenshot(page, "tg29-coordinate-en");
  await search(page, "0,0");
  await expect(card).toContainText("No point result");
  await expect(card.locator("strong")).toHaveCount(0);
  expect(lookups).toEqual([]);
  await page.getByRole("button", { name: "Close", exact: true }).click();
  await expect(page.locator(".location-marker")).toHaveCount(0);
});

test("address ambiguity, local network failure, retry and city isolation", async ({
  page,
}, info) => {
  await page.goto(sceneUrl());
  await ready(page);
  await language(page, "ru");
  let requests = 0;
  await page.route("**/geocoder/**", async (route) => {
    requests++;
    expect(new URL(route.request().url()).pathname).toBe(
      "/geocoder/petropavl.json.gz",
    );
    if (requests === 1) await route.abort();
    else await route.continue();
  });
  const box = page.locator(".search-box input");
  await box.fill("Пушкина, 86");
  expect(requests).toBe(0);
  await box.press("Enter");
  await expect(page.getByRole("alert")).toContainText("Проверьте соединение");
  await page.getByRole("button", { name: "Повторить" }).click();
  const choices = page.locator(".address-choice");
  await expect(choices).toHaveCount(3);
  if (info.project.name === "chromium")
    await screenshot(page, "tg29-choices-ru");
  const explain = page.waitForRequest((r) =>
    r.url().includes("/api/v1/explain?"),
  );
  await choices.nth(1).click();
  const params = new URL((await explain).url()).searchParams;
  expect(params.get("run_id")).toBe("synthetic-web-petropavl");
  expect(params.get("data_kind")).toBe("synthetic_test");
  expect(params.get("lat")).toBe("54.8783972");
  await expect(page.locator(".location-detail")).toContainText(
    "Пушкин көшесі, 86",
  );
  await expect(page.locator(".location-marker")).toBeVisible();
  const map = await page.locator(".leaflet-surface").boundingBox();
  const marker = await page.locator(".location-marker").boundingBox();
  expect(
    Math.abs(marker!.x + marker!.width / 2 - map!.x - map!.width / 2),
  ).toBeLessThan(2);
  expect(
    Math.abs(marker!.y + marker!.height / 2 - map!.y - map!.height / 2),
  ).toBeLessThan(2);
  await page.locator(".city-buttons button").nth(1).click();
  await ready(page);
  await expect(page.locator(".location-marker")).toHaveCount(0);
  await expect(page.locator(".point-card")).toHaveCount(0);
  await expect(box).toHaveValue("");
  expect(requests).toBe(2);
});

test("production catalogue searches the fixed public sample without model data", async ({
  page,
}, info) => {
  const sample = JSON.parse(
    readFileSync("../../docs/tg29-sample.json", "utf8"),
  ) as { cases: { city: string; query: string; language: "ru" | "kk" }[] };
  const results = JSON.parse(
    readFileSync("../../docs/tg29-top1.json", "utf8"),
  ) as (Location | null)[];
  const forbidden: string[] = [];
  page.on("request", (r) => {
    if (
      /explain|synthetic_test/.test(r.url()) ||
      new URL(r.url()).hostname !== "127.0.0.1"
    )
      forbidden.push(r.url());
  });
  const home = "http://127.0.0.1:5178/";
  await page.route(home, async (route) => {
    const response = await route.fetch();
    expect(response.status()).toBe(200);
    expect(await response.body()).toEqual(readFileSync("dist/index.html"));
    await route.fulfill({ response });
  });
  await page.goto(home);
  const card = page.locator(".point-card");
  let current = "petropavl";
  for (const [i, item] of sample.cases.entries()) {
    if (current !== item.city) {
      await page
        .locator(".city-buttons button")
        .nth(["petropavl", "oral", "kulsary", "atyrau"].indexOf(item.city))
        .click();
      current = item.city;
    }
    await expect(page.locator(".application")).toHaveAttribute(
      "data-map-state",
      "empty",
    );
    await language(page, item.language);
    await search(page, item.query);
    const expected = results[i];
    if (!expected) {
      await expect(page.getByRole("alert")).toContainText("Мекенжай табылмады");
      if (info.project.name === "chromium")
        await screenshot(page, "tg29-no-address-kk");
      continue;
    }
    const first = page.locator(".address-choice").first();
    await expect(first.or(card)).toBeVisible();
    if (await first.isVisible()) await first.click();
    await expect(card).toContainText(expected.address!);
    await expect(card).toContainText(
      expected.lat.toFixed(6) + ", " + expected.lon.toFixed(6),
    );
    await expect(card.locator("strong")).toHaveCount(0);
    await expect(page.locator(".location-marker")).toBeVisible();
    if (info.project.name === "chromium" && i === 3)
      await screenshot(page, "tg29-address-ru");
  }
  expect(forbidden).toEqual([]);
});
