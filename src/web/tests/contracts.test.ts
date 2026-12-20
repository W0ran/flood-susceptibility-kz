import { describe, expect, it, vi } from "vitest";
import { ApiClient } from "../app/api";
import { createRuntime, readSelection, validateBase } from "../app/config";
import { citiesSchema } from "../app/contracts";
import {
  districtVersions,
  loadSnapshot,
  mapLimited,
  rankDistricts,
  validateLegend,
  validateSummary,
} from "../app/model";
import { messages, percent } from "../app/i18n";
import {
  boundary,
  cities,
  legend,
  response,
  serveFixture,
  summary,
  tilejson,
  version,
} from "./fixtures";

const configuration = {
  apiBase: "",
  syntheticEnabled: false,
  basemapEnabled: false,
};

describe("selection and transport security", () => {
  it("turns invalid runtime configuration into a safe UI state without retaining credentials", () => {
    const value = createRuntime(
      "https://name:private@example.org",
      false,
      false,
    );
    expect(value.apiBase).toBe("");
    expect(value.invalidConfiguration).toBe(true);
    expect(() => readSelection("", value)).toThrow("Invalid API configuration");
  });
  it.each([
    "?data_kind=synthetic_test",
    "?city=astana",
    "?city=oral&city=petropavl",
    "?run_id=../../secret",
    "?boundary_id=NaN",
    "?boundary_id=9007199254740992",
    "?boundary_id=0",
  ])("rejects %s", (query) => {
    expect(() => readSelection(query, configuration)).toThrow();
  });
  it("requires explicit synthetic query and build opt-in", () => {
    expect(
      readSelection("", { ...configuration, syntheticEnabled: true }).kind,
    ).toBe("real");
    expect(
      readSelection("?data_kind=synthetic_test", {
        ...configuration,
        syntheticEnabled: true,
      }).kind,
    ).toBe("synthetic_test");
  });
  it.each([
    "javascript:alert(1)",
    "https://name:password@example.org",
    "https://example.org/?token=abc",
    "//example.org",
  ])("rejects API base %s", (base) => {
    expect(() => validateBase(base)).toThrow();
  });
  it.each([
    "https://evil.example/tiles/petropavl/{z}/{x}/{y}.png",
    "file:///private.tif",
    "//evil.example/map.png",
    "/tiles/oral/{z}/{x}/{y}.png?run_id=synthetic-test-v1",
    tilejson.tiles[0] + "&url=https://evil.example",
    tilejson.tiles[0]?.replace("synthetic_test", "real"),
  ])("rejects unsafe tile template %s", (template) => {
    expect(() =>
      new ApiClient("", "synthetic_test").tileUrl(template || "", version),
    ).toThrow();
  });
  it("accepts only the pinned same-origin tile contract", () => {
    expect(
      new ApiClient("", "synthetic_test").tileUrl(tilejson.tiles[0]!, version),
    ).toContain("/tiles/petropavl/{z}/{x}/{y}.png");
  });
  it("rejects duplicates or mixed-kind catalogue versions", async () => {
    expect(
      citiesSchema.safeParse([cities[0], cities[0], cities[2], cities[3]])
        .success,
    ).toBe(false);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response(cities)));
    await expect(
      new ApiClient("", "real").cities(new AbortController().signal),
    ).rejects.toMatchObject({ code: "version_mismatch" });
  });
  it("withholds credential-bearing error bodies", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response("password=private C:/secret", { status: 503 }),
        ),
    );
    await expect(
      new ApiClient("", "real").cities(new AbortController().signal),
    ).rejects.toMatchObject({ message: "http_error", status: 503 });
  });
  it("never includes browser credentials or follows API redirects", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockImplementation((input) => serveFixture(input));
    vi.stubGlobal("fetch", fetcher);
    await new ApiClient("", "synthetic_test").cities(
      new AbortController().signal,
    );
    expect(fetcher.mock.calls[0]?.[0]).toContain("data_kind=synthetic_test");
    expect(fetcher.mock.calls[0]?.[1]).toMatchObject({
      credentials: "omit",
      redirect: "error",
      cache: "no-store",
    });
  });
});

describe("scientific display invariants", () => {
  it("accepts the five stored classes and actual count-derived shares", () => {
    expect(() => validateLegend(legend.classes)).not.toThrow();
    expect(() => validateSummary(summary)).not.toThrow();
  });
  it.each(["colour", "threshold", "count", "share", "highShare"] as const)(
    "rejects a corrupt %s contract",
    (field) => {
      const value = structuredClone(summary);
      if (field === "threshold") value.classes[2]!.lower_bound = 0.01;
      if (field === "count") value.classes[0]!.pixel_count = 100;
      if (field === "share") value.classes[0]!.share_valid_area = 0;
      if (field === "highShare") value.high_very_high_share = 0;
      if (field === "colour") value.classes.reverse();
      expect(() => validateSummary(value)).toThrow();
    },
  );
  it("keeps zero valid coverage null", () => {
    const empty = {
      ...summary,
      valid_cells: 0,
      valid_area_m2: 0,
      high_very_high_share: null,
      classes: summary.classes.map((entry) => ({
        ...entry,
        pixel_count: 0,
        area_m2: 0,
        share_valid_area: null,
      })),
    };
    expect(() => validateSummary(empty)).not.toThrow();
    expect(percent(null, "en")).toBe("—");
  });
  it("ranks shares descending, leaves missing coverage last and resolves ties deterministically", () => {
    const districts = [
      {
        boundary: { ...boundary, boundary_id: 3, admin_code: "c" },
        summary: null,
      },
      { boundary: { ...boundary, boundary_id: 2, admin_code: "b" }, summary },
      { boundary: { ...boundary, admin_code: "a" }, summary },
      {
        boundary: { ...boundary, boundary_id: 4 },
        summary: { ...summary, high_very_high_share: 0.8 },
      },
    ];
    expect(
      rankDistricts(districts).map((row) => row.boundary.boundary_id),
    ).toEqual([4, 1, 2, 3]);
    expect(districts[0]?.boundary.boundary_id).toBe(3);
  });
  it("groups district boundary versions without mixing scopes", () => {
    expect(
      districtVersions({
        ...version,
        boundaries: [
          boundary,
          { ...boundary, boundary_id: 2, version: "synthetic-v2" },
          { ...boundary, boundary_kind: "city", version: "synthetic-v3" },
        ],
      }),
    ).toEqual(["synthetic-v1", "synthetic-v2"]);
  });
  it("bounds concurrent district requests and keeps input order", async () => {
    let active = 0,
      maximum = 0;
    const result = await mapLimited(
      [1, 2, 3, 4, 5, 6, 7, 8],
      3,
      new AbortController().signal,
      async (value) => {
        maximum = Math.max(maximum, ++active);
        await new Promise((resolve) => setTimeout(resolve, 2));
        active--;
        return value * 2;
      },
    );
    expect(maximum).toBe(3);
    expect(result).toEqual([2, 4, 6, 8, 10, 12, 14, 16]);
  });
  it("assembles a pinned snapshot from Cities/Summary/Layers/TileJSON/Legend", async () => {
    vi.stubGlobal("fetch", vi.fn(serveFixture));
    const value = await loadSnapshot(
      new ApiClient("", "synthetic_test"),
      version,
      "",
      new AbortController().signal,
    );
    expect(value.tileUrl).toContain("run_id=synthetic-test-v1");
    expect(value.districts[0]?.summary?.scope).toBe("administrative");
  });
  it("rejects mismatched legend/run identities", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) =>
        url.includes("/legend")
          ? Promise.resolve(
              response({ ...legend, version: { ...version, run_id: "other" } }),
            )
          : serveFixture(url),
      ),
    );
    await expect(
      loadSnapshot(
        new ApiClient("", "synthetic_test"),
        version,
        "",
        new AbortController().signal,
      ),
    ).rejects.toMatchObject({ code: "version_mismatch" });
  });
  it("marks partial district data instead of fabricating a zero", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) =>
        url.includes("boundary_id=")
          ? Promise.resolve(response({}, 503))
          : serveFixture(url),
      ),
    );
    const value = await loadSnapshot(
      new ApiClient("", "synthetic_test"),
      version,
      "",
      new AbortController().signal,
    );
    expect(value.incomplete).toBe(true);
    expect(value.districts[0]?.summary).toBeNull();
  });
  it("has the same complete message keys in all approved languages", () => {
    expect(Object.keys(messages.ru).sort()).toEqual(
      Object.keys(messages.en).sort(),
    );
    expect(Object.keys(messages.kk).sort()).toEqual(
      Object.keys(messages.en).sort(),
    );
  });
});
