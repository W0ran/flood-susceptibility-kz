import { writeFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { fixture, ready, sceneUrl } from "./helpers";

const samples: {
  city: string;
  scenario: string;
  elapsed_ms: number;
  observed_ms: number;
  tile_responses: number;
  errors: number;
}[] = [];

for (const scene of fixture.scenes) {
  test(`${scene.city} reaches statistics, fonts and all visible tiles within three seconds`, async ({
    browser,
  }) => {
    for (let round = 0; round < 5; round++) {
      const context = await browser.newContext({
        viewport: { width: 1440, height: 900 },
        deviceScaleFactor: 1,
      });
      const page = await context.newPage();
      await page.addInitScript(() => {
        const observer = new MutationObserver(check);
        function check(): void {
          const tiles = Array.from(document.querySelectorAll(".leaflet-tile"));
          if (
            document
              .querySelector(".application")
              ?.getAttribute("data-map-state") === "ready" &&
            document.fonts.status === "loaded" &&
            tiles.length > 0 &&
            tiles.every(
              (tile) =>
                tile instanceof HTMLImageElement &&
                tile.complete &&
                tile.naturalWidth > 0,
            )
          ) {
            performance.mark("tg28-city-ready");
            observer.disconnect();
            document.removeEventListener("load", check, true);
            document.fonts.removeEventListener("loadingdone", check);
          }
        }
        observer.observe(document, {
          subtree: true,
          childList: true,
          attributes: true,
          attributeFilter: ["class", "data-map-state"],
        });
        document.addEventListener("load", check, true);
        document.fonts.addEventListener("loadingdone", check);
      });
      let errors = 0,
        tileResponses = 0;
      page.on("response", (response) => {
        const path = new URL(response.url()).pathname;
        if (path.startsWith("/api/") || path.startsWith("/tiles/")) {
          if (response.status() >= 400) errors++;
          if (path.startsWith("/tiles/") && response.ok()) tileResponses++;
        }
      });
      await page.goto("http://127.0.0.1:5179" + sceneUrl(scene.city));
      await ready(page);
      const timing = await page.evaluate(() => ({
        elapsed: performance.getEntriesByName("tg28-city-ready")[0]?.startTime,
        observed: performance.now(),
      }));
      expect(typeof timing.elapsed).toBe("number");
      samples.push({
        city: scene.city,
        scenario:
          round === 0
            ? "first-measured-browser-context"
            : "warm-server-fresh-browser-context",
        elapsed_ms: Number(timing.elapsed!.toFixed(2)),
        observed_ms: Number(timing.observed.toFixed(2)),
        tile_responses: tileResponses,
        errors,
      });
      await context.close();
    }
    expect(
      samples
        .filter((sample) => sample.city === scene.city)
        .every(
          (sample) =>
            sample.elapsed_ms <= 3000 &&
            sample.observed_ms <= 3000 &&
            sample.errors === 0 &&
            sample.tile_responses > 0,
        ),
    ).toBe(true);
  });
}

test.afterAll(({ browser }) => {
  const results = fixture.scenes.map((scene) => {
    const selected = samples.filter((sample) => sample.city === scene.city);
    const times = selected
      .map((sample) => sample.elapsed_ms)
      .sort((a, b) => a - b);
    return {
      city: scene.city,
      loads: times.length,
      median_ms: times[Math.floor(times.length / 2)],
      p95_ms: times[Math.ceil(times.length * 0.95) - 1],
      maximum_ms: times.at(-1),
      over_3s: times.filter((time) => time > 3000).length,
      errors: selected.reduce((sum, sample) => sum + sample.errors, 0),
    };
  });
  const report = {
    notice:
      "SYNTHETIC SOFTWARE BENCHMARK; not production performance or real city predictions",
    measured_at_utc: new Date().toISOString(),
    browser: browser.version(),
    viewport: [1440, 900],
    device_scale_factor: 1,
    concurrency: 1,
    rounds: 5,
    warmup: 0,
    basemap: "disabled; external OSM network excluded",
    timing:
      "navigation start to in-page MutationObserver mark after catalogue, pinned metadata, district summaries, loaded fonts and all initial Leaflet PNG images complete; observed_ms separately includes Playwright polling overhead",
    server_cache:
      "already exercised by preceding browser tests; OS filesystem cache retained; no cold-storage claim",
    acceptance:
      "each in-page readiness and external observed maximum <=3000ms and HTTP errors=0; all 20 loads required",
    percentile: "nearest rank",
    scenes: fixture.scenes,
    results,
    samples,
    passes_3s_maximum:
      samples.length === 20 &&
      samples.every(
        (sample) =>
          sample.elapsed_ms <= 3000 &&
          sample.observed_ms <= 3000 &&
          sample.errors === 0 &&
          sample.tile_responses > 0,
      ),
  };
  if (process.env.TG28_BROWSER_REPORT)
    writeFileSync(
      process.env.TG28_BROWSER_REPORT,
      JSON.stringify(report, null, 2),
    );
  expect(report.passes_3s_maximum, JSON.stringify(results)).toBe(true);
});
