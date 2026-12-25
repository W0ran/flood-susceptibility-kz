import { z } from "zod";
import { cityBounds, cityNames } from "./config";
import { cityIdSchema, type CityId } from "./contracts";

export type Location = {
  lat: number;
  lon: number;
  address?: string;
  id?: string;
};
const text = z.string().min(1).max(200);
const house = z.tuple([
  text,
  z.number(),
  z.number(),
  z.string().regex(/^(?:[nw]\d+|[0-9a-f-]{36})$/),
  z.number().int().min(0).max(1),
]);
const street = z.tuple([text, z.array(text), z.array(house)]);
const notices = z.object({
  osm: z.object({
    attribution: z.literal("© OpenStreetMap contributors"),
    copyright_url: z.literal("https://www.openstreetmap.org/copyright"),
    license: z.literal("ODbL-1.0"),
    license_url: z.literal("https://opendatacommons.org/licenses/odbl/1-0/"),
  }),
  overture: z.object({
    attribution: z.literal("Overture Maps / Meta"),
    license: z.literal("CDLA-Permissive-2.0"),
    license_url: z.literal("https://cdla.dev/permissive-2-0/"),
    license_text: z.string().startsWith("Community Data License Agreement"),
  }),
});
const index = z.tuple([
  cityIdSchema,
  z.array(street),
  z.array(street),
  notices,
]);
type Streets = z.infer<typeof street>[];
const cache = new Map<CityId, Streets>();

export function coordinates(input: string): Location | "invalid" | null {
  const value = input.trim();
  const match =
    /^([+-]?\d{1,3}(?:\.\d+)?)(?:\s*[,;]\s*|\s+)([+-]?\d{1,3}(?:\.\d+)?)$/.exec(
      value,
    );
  if (!match)
    return !value ||
      /^[+\d.,;\s-]+$/.test(value) ||
      /^[+-]?\d+\.\d+\s*[,;]/.test(value)
      ? "invalid"
      : null;
  const lat = Number(match[1]),
    lon = Number(match[2]);
  return Math.abs(lat) <= 90 && Math.abs(lon) <= 180 ? { lat, lon } : "invalid";
}

function fold(raw: string): string {
  return raw
    .toLowerCase()
    .replaceAll("ё", "е")
    .replaceAll("ұ", "у")
    .replaceAll("ү", "у")
    .replaceAll("і", "и")
    .replaceAll("қ", "к")
    .replaceAll("ө", "о")
    .replaceAll("ә", "а")
    .replaceAll("ң", "н")
    .replaceAll("ғ", "г");
}

const types = new Set([
  "ул",
  "улица",
  "к",
  "кошеси",
  "коше",
  "пр",
  "просп",
  "проспект",
  "дангылы",
  "данг",
  "street",
  "avenue",
  "г",
  "кала",
  "каласы",
  "д",
  "дом",
  "уй",
  "си",
  "т",
]);
function words(raw: string): string[] {
  return fold(raw)
    .replace(/конституциясы|конституции/g, "конституция")
    .split(/[^\p{L}\d]+/u)
    .filter((word) => word && !types.has(word));
}
function houseKey(raw: string): string {
  return raw
    .toLowerCase()
    .replace(/\s/g, "")
    .replaceAll("a", "а")
    .replaceAll("b", "в");
}
function matchStreet(query: string[], name: string): number {
  const tokens = words(name);
  if (!tokens.length) return 0;
  if (query.join(" ") === tokens.join(" ")) return 100;
  const shortName = query.filter(
    (word) =>
      !["казакстан", "казакстана", "казахстан", "казахстана"].includes(word),
  );
  if (
    shortName.length &&
    shortName.length < query.length &&
    shortName.join(" ") === tokens.join(" ")
  )
    return 50;
  if (
    !query.every((q) =>
      tokens.some((word) =>
        q.length === 1
          ? word.startsWith(q)
          : word === q ||
            (q.length >= 4 && (word === q + "а" || q === word + "а")),
      ),
    )
  )
    return 0;
  return 80 - Math.abs(tokens.length - query.length);
}

export function lookup(
  streets: Streets,
  city: CityId,
  input: string,
): Location[] {
  const cities = Object.values(cityNames[city]).map(fold);
  const value = input
    .trim()
    .replace(
      /(?:,\s*|\s+)(?:г\.\s*)?([\p{L}]+)$/u,
      (suffix: string, word: string) =>
        cities.includes(fold(word)) ? "" : suffix,
    );
  const parts =
    /^(.*?)[,\s]+(?:(?:д(?:ом)?\.?|үй)\s*)?(\d+(?:[/-]\d+)?\s*[\p{L}]?)$/iu.exec(
      value,
    );
  const number = parts ? houseKey(parts[2]!) : "";
  const query = words(parts?.[1] ?? value).filter(
    (word) => !cities.includes(word),
  );
  if (!query.some((w) => w.length > 1)) return [];
  const results: Array<
    Location & { rank: number; id: string; number: string }
  > = [];
  for (const [name, aliases, rows] of streets) {
    const rank = Math.max(
      ...[name, ...aliases].map((label) => matchStreet(query, label)),
    );
    if (rank <= 0) continue;
    for (const [house, lat, lon, id, publicPlace] of rows) {
      if (number && number !== houseKey(house)) continue;
      results.push({
        lat,
        lon,
        address: name + ", " + house,
        id,
        rank: rank + publicPlace + (id.includes("-") ? 0 : 4),
        number: house,
      });
    }
  }
  const order = new Intl.Collator("ru", { numeric: true });
  results.sort(
    (a, b) =>
      b.rank - a.rank ||
      order.compare(a.number, b.number) ||
      Number(b.id.startsWith("w")) - Number(a.id.startsWith("w")) ||
      order.compare(a.id, b.id),
  );
  return results
    .slice(0, 10)
    .map(({ lat, lon, address, id }) => ({ lat, lon, address, id }));
}

export function parseIndex(payload: unknown, city: CityId): Streets {
  const [key, osm, other] = index.parse(payload);
  const streets = [...osm, ...other];
  const [west, south, east, north] = cityBounds[city];
  if (
    key !== city ||
    !streets.length ||
    streets.some(([, , rows]) =>
      rows.some(
        ([, lat, lon]) =>
          lat < south || lat > north || lon < west || lon > east,
      ),
    )
  )
    throw new Error("index");
  return streets;
}

async function readIndex(city: CityId, signal: AbortSignal): Promise<Streets> {
  const cached = cache.get(city);
  if (cached) return cached;
  const response = await fetch(
    "/geocoder/" + cityIdSchema.parse(city) + ".json.gz",
    { signal, credentials: "omit", redirect: "error", mode: "same-origin" },
  );
  if (!response.ok || !response.body) throw new Error("index");
  const decoded =
    response.headers.get("content-type")?.split(";")[0] === "application/json";
  const stream = decoded
    ? response.body
    : response.body.pipeThrough(new DecompressionStream("gzip"));
  const reader = stream.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let bytes = 0,
    raw = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      bytes += value.byteLength;
      if (bytes > 4000000) throw new Error("index");
      raw += decoder.decode(value, { stream: true });
    }
  } finally {
    await reader.cancel();
  }
  const streets = parseIndex(JSON.parse(raw + decoder.decode()), city);
  cache.set(city, streets);
  return streets;
}

export async function geocode(
  city: CityId,
  input: string,
  signal: AbortSignal,
): Promise<Location[]> {
  const streets = await readIndex(city, signal);
  return lookup(streets, city, input);
}
