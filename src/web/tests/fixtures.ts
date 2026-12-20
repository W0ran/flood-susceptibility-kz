import type {
  Boundary,
  City,
  Legend,
  Layers,
  Summary,
  TileJSON,
  Version,
} from "../app/contracts";

export const boundary: Boundary = {
  boundary_id: 1,
  boundary_kind: "district",
  admin_code: "synthetic-north",
  name: "SYNTHETIC NORTH",
  version: "synthetic-v1",
};
export const version: Version = {
  city: "petropavl",
  run_id: "synthetic-test-v1",
  data_kind: "synthetic_test",
  model_id: "synthetic-model",
  split_id: "synthetic-split",
  grid_id: "synthetic-grid",
  grid_sha256: "a".repeat(64),
  classification_id: "synthetic-classification",
  output_space: "class_1_rf_score",
  bbox: [69, 54, 70, 55],
  boundaries: [boundary],
  boundaries_truncated: false,
  score_semantics: "SYNTHETIC SOFTWARE TEST",
};
export const legend: Legend = {
  contract_version: "tg26-v1",
  version,
  score_semantics: "SYNTHETIC SOFTWARE TEST",
  classes: Array.from({ length: 5 }, (_, index) => ({
    class_id: index + 1,
    name: "SYNTHETIC CLASS",
    lower_bound: index / 5,
    upper_bound: (index + 1) / 5,
    lower_inclusive: index === 0,
    upper_inclusive: true,
    colour: ["#169b62", "#92cc58", "#ffe083", "#ff8c55", "#dc2b27"][index]!,
  })),
};
export const summary: Summary = {
  version,
  scope: "analysis_domain",
  boundary: null,
  domain_cells: 16,
  valid_cells: 15,
  valid_area_m2: 13500,
  classes: legend.classes.map((entry, index) => ({
    ...entry,
    pixel_count: index + 1,
    area_m2: (index + 1) * 900,
    share_valid_area: (index + 1) / 15,
  })),
  high_very_high_share: 0.6,
};
export const layers: Layers = {
  contract_version: "tg26-v1",
  version,
  minzoom: 0,
  maxzoom: 18,
  tile_sizes: [256, 512],
  layers: [
    {
      id: "classes",
      unit: "susceptibility_class",
      resampling: "nearest",
      overview_policy: "nearest COG overviews",
      tilejson: "/api/v1/tiles/petropavl/tilejson.json",
      legend: "/api/v1/tiles/petropavl/legend",
    },
  ],
};
export const tilejson: TileJSON = {
  tilejson: "3.0.0",
  scheme: "xyz",
  contract_version: "tg26-v1",
  result_version: version,
  layer: "classes",
  unit: "susceptibility_class",
  crs: "EPSG:3857",
  tile_size: 256,
  minzoom: 0,
  maxzoom: 18,
  bounds: version.bbox,
  resampling: "nearest",
  overview_policy: "nearest COG overviews",
  tiles: [
    "/tiles/petropavl/{z}/{x}/{y}.png?run_id=synthetic-test-v1&data_kind=synthetic_test&layer=classes&tile_size=256",
  ],
};
export const emptyCities: City[] = (
  ["petropavl", "oral", "kulsary", "atyrau"] as const
).map((id) => ({
  id,
  name: { en: id === "petropavl" ? "Petropavl" : id, ru: id, kk: id },
  region: "Synthetic catalogue test",
  status: "no_results",
  results: [],
  results_truncated: false,
}));
export const cities: City[] = emptyCities.map((city) =>
  city.id === "petropavl"
    ? { ...city, status: "available", results: [version] }
    : city,
);

export function response(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json" },
  });
}

export function serveFixture(url: string | URL | Request): Promise<Response> {
  const parsed = new URL(String(url), window.location.origin);
  if (parsed.pathname.endsWith("/cities"))
    return Promise.resolve(response(cities));
  if (parsed.pathname.endsWith("/summary"))
    return Promise.resolve(
      response(
        parsed.searchParams.has("boundary_id")
          ? { ...summary, scope: "administrative", boundary }
          : summary,
      ),
    );
  if (parsed.pathname.endsWith("/layers"))
    return Promise.resolve(response(layers));
  if (parsed.pathname.endsWith("/legend"))
    return Promise.resolve(response(legend));
  if (parsed.pathname.endsWith("/tilejson.json"))
    return Promise.resolve(response(tilejson));
  return Promise.resolve(response({ error: "SYNTHETIC TEST RESPONSE" }, 404));
}
