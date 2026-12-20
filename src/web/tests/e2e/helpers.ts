import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, type Page } from "@playwright/test";

export type Scene = {
  city: string;
  run_id: string;
  shape: [number, number];
  crs: string;
  point: [number, number];
};
export const fixture = JSON.parse(
  readFileSync(process.env.TG28_BROWSER_FIXTURE_JSON || "", "utf8"),
) as { scenes: Scene[]; point: [number, number] };

export function sceneUrl(city = "petropavl"): string {
  return `/?city=${city}&run_id=synthetic-web-${city}&data_kind=synthetic_test`;
}

export async function ready(page: Page): Promise<void> {
  await expect(page.locator(".application")).toHaveAttribute(
    "data-map-state",
    "ready",
  );
  await expect(page.locator(".leaflet-tile-loaded").first()).toBeVisible();
}

export async function screenshot(page: Page, name: string): Promise<void> {
  const directory = process.env.TG28_SCREENSHOT_DIR;
  if (!directory) return;
  mkdirSync(directory, { recursive: true });
  await page.screenshot({
    path: join(directory, name + ".png"),
    fullPage: true,
    animations: "disabled",
  });
}

export async function language(
  page: Page,
  value: "ru" | "en" | "kk",
): Promise<void> {
  await page
    .getByRole("button", {
      name: { ru: "РУС", en: "ENG", kk: "ҚАЗ" }[value],
      exact: true,
    })
    .click();
  await expect(page.locator("html")).toHaveAttribute("lang", value);
}
