import { expect, test } from "@playwright/test";
import { fixture, ready } from "./helpers";

test("a map click reads the source cell score and class from the same pinned run", async ({
  page,
}) => {
  await page.goto(
    "/?city=petropavl&run_id=synthetic-maps-v1&data_kind=synthetic_test",
  );
  await ready(page);
  const [lon, lat] = fixture.point;
  const tile = await page
    .locator(".leaflet-tile-loaded")
    .first()
    .evaluate((image) => {
      const element = image as HTMLImageElement;
      const path = new URL(element.src).pathname;
      const values = path.match(/\/(\d+)\/(\d+)\/(\d+)\.png$/);
      if (!values) throw new Error("Invalid test tile path");
      const box = element.getBoundingClientRect();
      return {
        z: Number(values[1]),
        x: Number(values[2]),
        y: Number(values[3]),
        left: box.left,
        top: box.top,
      };
    });
  const scale = 256 * 2 ** tile.z;
  const px = ((lon + 180) / 360) * scale;
  const py =
    ((1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2) * scale;
  const responsePromise = page.waitForResponse(
    (response) => new URL(response.url()).pathname === "/api/v1/explain",
  );
  await page.mouse.click(
    tile.left + px - tile.x * 256,
    tile.top + py - tile.y * 256,
  );
  const response = await responsePromise;
  expect(response.ok()).toBe(true);
  const value = await response.json();
  expect(value.version.run_id).toBe("synthetic-maps-v1");
  expect(value.version.data_kind).toBe("synthetic_test");
  await expect(page.locator(".point-card strong")).toHaveText(
    ["Very low", "Low", "Moderate", "High", "Very high"][value.class_id - 1]!,
  );
  await expect(page.locator(".point-card")).toContainText(
    new Intl.NumberFormat("en", { maximumFractionDigits: 4 }).format(
      value.score,
    ),
  );
  await expect(page.locator(".application")).toHaveAttribute(
    "data-grid",
    value.version.grid_sha256,
  );
  await expect(page.locator(".point-card")).toContainText(
    "not a probability of a future flood",
  );
});
