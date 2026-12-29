import { writeFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { fixture, language, ready, screenshot, sceneUrl } from "./helpers";
import type { PointResult } from "../../app/contracts";

const run =
  "/?city=petropavl&run_id=synthetic-maps-v1&data_kind=synthetic_test";
const coords = [...fixture.point].reverse().join(", ");
async function submit(page: Page, text = coords) {
  const input = page.locator(".search-box input");
  await input.fill(text);
  await input.press("Enter");
}
test("an indexed address opens the exact synthetic SHAP cell", async ({
  page,
}) => {
  await page.goto(run);
  await ready(page);
  await language(page, "ru");
  const requests: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/v1/explain")
      requests.push(request.url());
  });
  const index = page.waitForResponse((r) =>
    r.url().endsWith("/geocoder/petropavl.json.gz"),
  );
  await submit(page, "Пушкина, 86");
  expect((await index).ok()).toBe(true);
  const choices = page.locator(".address-choice");
  await expect(choices).toHaveCount(3);
  expect(requests).toHaveLength(0);
  const pending = page.waitForResponse(
    (r) => new URL(r.url()).pathname === "/api/v1/explain",
  );
  await choices.nth(1).click();
  const response = await pending;
  expect(response.status()).toBe(200);
  expect(requests).toHaveLength(1);
  const source = (await response.json()) as PointResult;
  expect(source.version).toMatchObject({
    city: "petropavl",
    data_kind: "synthetic_test",
    run_id: "synthetic-maps-v1",
  });
  expect([source.lat, source.lon]).toEqual([54.8783972, 69.1326474]);
  expect([source.row, source.column]).toEqual([5, 3]);
  expect(source.factors.map((f) => f.value)).toEqual([2, 23]);
  const sum = source.factors.reduce((n, f) => n + f.shap, 0);
  expect(Math.abs(source.base_value + sum - source.score)).toBeLessThanOrEqual(
    source.additivity_tolerance,
  );
  const panel = page.locator(".point-card");
  await expect(panel).toHaveAttribute("data-status", "ready");
  await expect(panel.locator(".location-detail")).toContainText(
    "Пушкин көшесі, 86",
  );
  await expect(page.locator(".location-marker")).toBeVisible();
  await expect(panel.locator(".shap-list li")).toHaveCount(2);
  await expect(panel.locator(".shap-score b")).toHaveText(
    new Intl.NumberFormat("ru", { maximumFractionDigits: 4 }).format(
      source.score,
    ),
  );
  await panel.locator("summary").click();
  const number = new Intl.NumberFormat("ru", {
    maximumSignificantDigits: 17,
    useGrouping: false,
  });
  await expect(panel.locator(".shap-equation")).toHaveText(
    number.format(source.base_value) +
      " + (" +
      number.format(sum) +
      ") ≈ " +
      number.format(source.score),
  );
});
test("source cell, signed chart, keyboard, languages and reopen", async ({
  page,
}, info) => {
  await page.goto(run);
  await ready(page);
  const panel = page.locator(".point-card");
  const pending = page.waitForResponse((r) => r.url().includes("/explain?"));
  await submit(page);
  const source = (await (await pending).json()) as PointResult;
  await expect(panel).toHaveAttribute("data-status", "ready");
  expect(source.feature_order).toEqual(source.factors.map((f) => f.name));
  const ordered = [...source.factors].sort(
    (a, b) => b.importance - a.importance,
  );
  const rows = panel.locator(".shap-list li");
  await expect(rows).toHaveCount(ordered.length);
  for (const [i, f] of ordered.entries()) {
    const row = rows.nth(i);
    await expect(row).toHaveAttribute("data-feature", f.name);
    await expect(row).toHaveAttribute(
      "data-direction",
      String(Math.sign(f.shap)),
    );
    await expect(row.locator(".shap-delta")).toHaveText(
      (f.shap > 0 ? "+" : f.shap < 0 ? "−" : "") +
        new Intl.NumberFormat("en", { maximumFractionDigits: 6 }).format(
          Math.abs(f.shap),
        ),
    );
    await expect(row.locator(".shap-share")).toContainText("%");
    await expect(row.locator("small")).toContainText(String(f.value));
  }
  for (const [lang, title] of [
    ["en", "Why?"],
    ["kk", "Неліктен?"],
    ["ru", "Почему?"],
  ] as const) {
    await language(page, lang);
    await expect(
      panel.getByRole("heading", { name: title, exact: true }),
    ).toBeVisible();
    if (info.project.name === "chromium")
      await screenshot(page, "tg30-" + lang);
  }
  const factor = rows.first().getByRole("button");
  await factor.focus();
  await page.keyboard.press("Enter");
  await expect(factor).toHaveAttribute("aria-expanded", "true");
  await expect(panel.locator(".shap-factor-info")).toContainText(
    ordered[0]!.name,
  );
  if (info.project.name === "chromium") await screenshot(page, "tg30-factor");
  await page.keyboard.press("Space");
  await expect(factor).toHaveAttribute("aria-expanded", "false");
  await panel.locator("summary").focus();
  await page.keyboard.press("Enter");
  await expect(panel.locator("details")).toHaveAttribute("open", "");
  const sum = source.factors.reduce((n, f) => n + f.shap, 0);
  const number = new Intl.NumberFormat("ru", {
    maximumSignificantDigits: 17,
    useGrouping: false,
  });
  await expect(panel.locator(".shap-equation")).toHaveText(
    number.format(source.base_value) +
      " + (" +
      number.format(sum) +
      ") ≈ " +
      number.format(source.score),
  );
  expect(Math.abs(source.base_value + sum - source.score)).toBeLessThanOrEqual(
    source.additivity_tolerance,
  );
  await panel.getByRole("checkbox").check();
  for (const [i, f] of ordered.entries()) {
    if (f.shap !== 0)
      await expect(rows.nth(i).locator(".shap-track div")).toHaveCSS(
        "background-color",
        f.shap > 0 ? "rgb(213, 43, 55)" : "rgb(24, 130, 81)",
      );
  }
  await panel.getByRole("button", { name: "Сравнение городов" }).click();
  await expect(panel).toContainText("Нет второго города");
  const href = await panel.locator(".shap-actions>a").getAttribute("href");
  const exportUrl = new URL(href!, page.url());
  expect(exportUrl.searchParams.get("run_id")).toBe(source.version.run_id);
  expect(exportUrl.searchParams.get("data_kind")).toBe(
    source.version.data_kind,
  );
  const geotiff = await page.request.get(exportUrl.href);
  expect(geotiff.ok()).toBe(true);
  expect((await geotiff.body()).subarray(0, 4)).toEqual(
    Buffer.from([73, 73, 42, 0]),
  );
  await expect(panel).toContainText(source.row + ", " + source.column);
  if (info.project.name === "chromium") await screenshot(page, "tg30-details");
  await page.keyboard.press("Escape");
  await expect(panel).toHaveCount(0);
  await submit(page, "0,0");
  await expect(panel).toHaveAttribute("data-status", "missing");
  await expect(rows).toHaveCount(0);
  if (info.project.name === "chromium") await screenshot(page, "tg30-outside");
  await page.setViewportSize({ width: 390, height: 844 });
  await submit(page);
  await expect(panel).toHaveAttribute("data-status", "ready");
  expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(
    true,
  );
  if (info.project.name === "chromium") await screenshot(page, "tg30-narrow");
});
test("no model, unavailable SHAP and failed requests do not reuse values", async ({
  page,
}, info) => {
  await page.goto("http://127.0.0.1:5178/?lang=ru");
  await expect(page.locator(".application")).toHaveAttribute(
    "data-map-state",
    "empty",
  );
  await submit(page, "54.875, 69.13");
  const panel = page.locator(".point-card");
  await expect(panel).toHaveAttribute("data-status", "empty");
  await expect(panel.locator(".shap-score")).toHaveCount(0);
  if (info.project.name === "chromium") await screenshot(page, "tg30-empty");
  await page.goto(sceneUrl());
  await ready(page);
  await language(page, "ru");
  await submit(page);
  await expect(panel).toContainText("нет точечных данных SHAP");
  if (info.project.name === "chromium") await screenshot(page, "tg30-no-shap");
  await page.goto(run);
  await ready(page);
  await page.route("**/api/v1/explain?*", (route) => route.abort(), {
    times: 1,
  });
  await submit(page);
  await expect(panel).toHaveAttribute("data-status", "error");
  if (info.project.name === "chromium") await screenshot(page, "tg30-error");
  await panel.locator(".shap-retry").click();
  await expect(panel).toHaveAttribute("data-status", "ready");
});
test("synthetic explanation from Enter to rendered chart", async ({
  page,
  browser,
}, info) => {
  await page.goto(run);
  await ready(page);
  const input = page.locator(".search-box input");
  const measurements: number[] = [];
  const errors: number[] = [];
  page.on("response", (r) => {
    if (r.url().includes("/explain?") && !r.ok()) errors.push(r.status());
  });
  for (let i = 0; i < 22; i++) {
    await input.fill(coords);
    const start = performance.now();
    await input.press("Enter");
    await expect(
      page.locator('.point-card[data-status="ready"] .shap-track').first(),
    ).toBeVisible();
    await page.evaluate(
      () =>
        new Promise<void>((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
        ),
    );
    measurements.push(performance.now() - start);
    await page.keyboard.press("Escape");
    await expect(page.locator(".point-card")).toHaveCount(0);
  }
  expect(errors).toEqual([]);
  const samples = measurements.slice(2).sort((a, b) => a - b);
  const report = {
    kind: "synthetic_test",
    browser: browser.version(),
    warmup_ms: measurements.slice(0, 2),
    samples_ms: samples,
    median_ms: (samples[9]! + samples[10]!) / 2,
    p95_ms: samples[18],
    max_ms: samples[19],
    concurrency: 1,
    errors,
  };
  if (info.project.name === "chromium" && process.env.TG30_BROWSER_REPORT)
    writeFileSync(
      process.env.TG30_BROWSER_REPORT,
      JSON.stringify(report, null, 2) + "\n",
    );
  expect(samples).toHaveLength(20);
});
