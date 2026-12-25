import { readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { describe, expect, it } from "vitest";
import { coordinates, lookup, parseIndex } from "../app/geocoder";
import { cityIdSchema } from "../app/contracts";

describe("WGS84", () => {
  it.each([
    "91, 23",
    "0, -181",
    "55, 65, 23",
    "54.2,",
    "5.6, garbage",
    "22",
    "-",
    "",
  ])("rejects %s", (value) => expect(coordinates(value)).toBe("invalid"));
  it.each(["54.875, 69.13", "54.875; 69.13", "54.875 69.13"])(
    "parses %s in latitude-first order",
    (value) => expect(coordinates(value)).toEqual({ lat: 54.875, lon: 69.13 }),
  );
  it("preserves signed limits and precision", () => {
    expect(coordinates("-90, +180")).toEqual({ lat: -90, lon: 180 });
    expect(coordinates("47.123456789, 51.9")).toEqual({
      lat: 47.123456789,
      lon: 51.9,
    });
    expect(coordinates("Абай 5")).toBeNull();
  });
});

describe("offline city index", () => {
  const notices = {
    osm: {
      attribution: "© OpenStreetMap contributors",
      copyright_url: "https://www.openstreetmap.org/copyright",
      license: "ODbL-1.0",
      license_url: "https://opendatacommons.org/licenses/odbl/1-0/",
    },
    overture: {
      attribution: "Overture Maps / Meta",
      license: "CDLA-Permissive-2.0",
      license_url: "https://cdla.dev/permissive-2-0/",
      license_text: readFileSync(
        "public/licenses/CDLA-Permissive-2.0.txt",
        "utf8",
      ).replaceAll("\r\n", "\n"),
    },
  };
  const rows = [["Абай", [], [["1", 47.09, 51.9, "w222", 0]]]];
  function readIndex(city: string): unknown[] {
    const raw = gunzipSync(
      readFileSync("public/geocoder/" + city + ".json.gz"),
    );
    expect(raw.byteLength).toBeLessThanOrEqual(4_000_000);
    return JSON.parse(raw.toString()) as unknown[];
  }
  it.each(cityIdSchema.options)(
    "ships standalone licence notices for %s",
    (city) => {
      const payload = readIndex(city);
      expect(payload).toHaveLength(4);
      expect(payload[3]).toEqual(notices);
    },
  );
  it("rejects missing or incorrect notices on otherwise valid addresses", () => {
    const valid = ["atyrau", rows, []];
    expect(parseIndex([...valid, notices], "atyrau")).toEqual(rows);
    expect(() => parseIndex(valid, "atyrau")).toThrow();
    for (const invalid of [
      { overture: notices.overture },
      { osm: notices.osm },
      { ...notices, osm: { ...notices.osm, attribution: "" } },
      {
        ...notices,
        osm: { ...notices.osm, license_url: notices.overture.license_url },
      },
      { ...notices, overture: { ...notices.overture, license_text: "" } },
    ]) {
      expect(() => parseIndex([...valid, invalid], "atyrau")).toThrow();
    }
  });
  it("rejects mixed cities and out-of-bounds or malformed points", () => {
    expect(() => parseIndex(["atyrau", rows, [], notices], "oral")).toThrow();
    expect(() => parseIndex(["oral", rows, [], notices], "oral")).toThrow();
    expect(() => parseIndex(["oral", [], [], notices], "oral")).toThrow();
    expect(() => parseIndex(null, "oral")).toThrow();
  });
  it("searches the fixed public sample against shipped data", () => {
    const sample = JSON.parse(
      readFileSync("../../docs/tg29-sample.json", "utf8"),
    ) as { cases: { city: string; query: string }[] };
    const indexes = new Map(
      cityIdSchema.options.map((city) => [
        city,
        parseIndex(readIndex(city), city),
      ]),
    );
    const top = sample.cases.map(
      ({ city, query }) =>
        lookup(
          indexes.get(cityIdSchema.parse(city))!,
          cityIdSchema.parse(city),
          query,
        )[0] ?? null,
    );
    expect(top).toEqual(
      JSON.parse(readFileSync("../../docs/tg29-top1.json", "utf8")),
    );
    expect(top).toHaveLength(10);
    expect(top.filter(Boolean).length).toBeGreaterThanOrEqual(9);
  });
});
