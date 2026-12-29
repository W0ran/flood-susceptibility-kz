import { z } from "zod";

const finite = z.number().finite();
const share = finite.min(0).max(1);
const identifier = z.string().regex(/^[A-Za-z0-9_.:-]{1,128}$/);
export const cityIdSchema = z.enum(["petropavl", "oral", "kulsary", "atyrau"]);
export const kindSchema = z.enum(["real", "synthetic_test"]);
export const boundarySchema = z.object({
  boundary_id: z.number().int().positive().safe(),
  boundary_kind: z.string().max(64),
  admin_code: z.string().max(256),
  name: z.string().max(512),
  version: identifier,
});
export const versionSchema = z.object({
  city: cityIdSchema,
  run_id: identifier,
  data_kind: kindSchema,
  model_id: identifier,
  split_id: identifier,
  grid_id: identifier,
  grid_sha256: z.string().regex(/^[a-f0-9]{64}$/),
  classification_id: identifier,
  output_space: z.literal("class_1_rf_score"),
  bbox: z
    .tuple([
      finite.min(-180).max(180),
      finite.min(-90).max(90),
      finite.min(-180).max(180),
      finite.min(-90).max(90),
    ])
    .refine(([w, s, e, n]) => w < e && s < n),
  boundaries: z.array(boundarySchema).max(200),
  boundaries_truncated: z.boolean(),
  score_semantics: z.string().max(512),
});
export const citiesSchema = z
  .array(
    z.object({
      id: cityIdSchema,
      name: z.object({
        en: z.string().max(128),
        ru: z.string().max(128),
        kk: z.string().max(128),
      }),
      region: z.string().max(256),
      status: z.enum(["available", "no_results"]),
      results: z.array(versionSchema).max(20),
      results_truncated: z.boolean(),
      shap_run_ids: z.array(identifier).max(20).optional(),
    }),
  )
  .length(4)
  .superRefine((cities, context) => {
    if (
      new Set(cities.map((city) => city.id)).size !== 4 ||
      cities.some(
        (city) =>
          (city.status === "available") !== city.results.length > 0 ||
          city.results.some((version) => version.city !== city.id),
      )
    ) {
      context.addIssue({ code: "custom", message: "Invalid city catalogue" });
    }
  });
export const legendEntrySchema = z.object({
  class_id: z.number().int().min(1).max(5),
  name: z.string().max(128),
  lower_bound: share,
  upper_bound: share,
  lower_inclusive: z.boolean(),
  upper_inclusive: z.boolean(),
  colour: z.string().regex(/^#[a-fA-F0-9]{6}$/),
});
const entries = z.array(legendEntrySchema).length(5);
export const legendSchema = z.object({
  contract_version: z.literal("tg26-v1"),
  version: versionSchema,
  classes: entries,
  score_semantics: z.string(),
});
export const classStatisticsSchema = legendEntrySchema.extend({
  pixel_count: z.number().int().nonnegative().safe(),
  area_m2: finite.nonnegative(),
  share_valid_area: share.nullable(),
});
export const summarySchema = z.object({
  version: versionSchema,
  scope: z.enum(["analysis_domain", "administrative"]),
  boundary: boundarySchema.nullable(),
  domain_cells: z.number().int().nonnegative().safe(),
  valid_cells: z.number().int().nonnegative().safe(),
  valid_area_m2: finite.nonnegative(),
  classes: z.array(classStatisticsSchema).length(5),
  high_very_high_share: share.nullable(),
});
export const layersSchema = z.object({
  contract_version: z.literal("tg26-v1"),
  version: versionSchema,
  minzoom: z.number().int().min(0).max(24),
  maxzoom: z.number().int().min(0).max(24),
  tile_sizes: z.array(z.number().int()).max(3),
  layers: z
    .array(
      z.object({
        id: z.enum(["classes", "rf_score"]),
        unit: z.enum(["susceptibility_class", "class_1_rf_score"]),
        resampling: z.enum(["nearest", "bilinear"]),
        overview_policy: z.string(),
        tilejson: z.string().max(2048),
        legend: z.string().max(2048),
      }),
    )
    .max(2),
});
export const tileJsonSchema = z.object({
  tilejson: z.literal("3.0.0"),
  scheme: z.literal("xyz"),
  contract_version: z.literal("tg26-v1"),
  result_version: versionSchema,
  layer: z.literal("classes"),
  unit: z.literal("susceptibility_class"),
  crs: z.literal("EPSG:3857"),
  tile_size: z.literal(256),
  minzoom: z.number().int().min(0).max(24),
  maxzoom: z.number().int().min(0).max(24),
  bounds: z.tuple([finite, finite, finite, finite]),
  tiles: z.array(z.string().max(2048)).length(1),
  resampling: z.literal("nearest"),
  overview_policy: z.string(),
});
const factorName = z
  .string()
  .min(1)
  .max(256)
  .refine((name) => name.trim().length > 0);
const factorSchema = z.object({
  name: factorName,
  shap: finite,
  importance: finite.nonnegative(),
  share_percent: finite.min(0).max(100),
  unit: z.literal("class_1_rf_score"),
  value: finite.nullable().optional(),
  value_unit: z.string().max(128).nullable().optional(),
});

export const pointSchema = z
  .object({
    feature_order: z.array(factorName).min(1).max(2048),
    factors: z.array(factorSchema).min(1).max(2048),
    base_value: share,
    additivity_error: finite.nonnegative(),
    additivity_tolerance: finite.nonnegative(),
    version: versionSchema,
    lat: finite.min(-90).max(90),
    lon: finite.min(-180).max(180),
    row: z.number().int().nonnegative(),
    column: z.number().int().nonnegative(),
    score: share,
    class_id: z.number().int().min(1).max(5),
    class_name: z.string().max(128),
    boundary_status: z.enum([
      "not_requested",
      "missing_boundaries",
      "ambiguous",
      "boundary",
      "inside",
      "outside",
    ]),
    boundaries: z.array(boundarySchema).max(200),
  })
  .refine((point) => {
    const { factors, feature_order: order } = point;
    if (order.length !== factors.length || new Set(order).size !== order.length)
      return false;
    const total = factors.reduce((sum, f) => sum + Math.abs(f.shap), 0);
    if (
      !Number.isFinite(total) ||
      factors.some(
        (f, i) =>
          f.name !== order[i] ||
          f.importance !== Math.abs(f.shap) ||
          Math.abs(
            f.share_percent - (total ? (100 * f.importance) / total : 0),
          ) > 1e-9,
      )
    )
      return false;
    const residual = Math.abs(
      point.base_value +
        factors.reduce((sum, f) => sum + f.shap, 0) -
        point.score,
    );
    const rounding = Number.EPSILON * (factors.length + 3) * (1 + total);
    return (
      point.additivity_error <= point.additivity_tolerance &&
      Math.abs(residual - point.additivity_error) <= rounding &&
      residual <= point.additivity_tolerance + rounding
    );
  });
export type CityId = z.infer<typeof cityIdSchema>;
export type DataKind = z.infer<typeof kindSchema>;
export type Boundary = z.infer<typeof boundarySchema>;
export type Version = z.infer<typeof versionSchema>;
export type City = z.infer<typeof citiesSchema>[number];
export type Legend = z.infer<typeof legendSchema>;
export type LegendEntry = z.infer<typeof legendEntrySchema>;
export type Summary = z.infer<typeof summarySchema>;
export type Layers = z.infer<typeof layersSchema>;
export type TileJSON = z.infer<typeof tileJsonSchema>;
export type PointResult = z.infer<typeof pointSchema>;

const position = z.tuple([finite.min(-180).max(180), finite.min(-90).max(90)]);
const ring = z
  .array(position)
  .min(4)
  .max(30000)
  .refine((values) =>
    values[0]?.every((value, index) => value === values.at(-1)?.[index]),
  );
export const boundaryMapSchema = z.object({
  type: z.literal("FeatureCollection"),
  contract_version: z.literal("tg28-v1"),
  version: versionSchema,
  boundary_version: identifier,
  truncated: z.boolean(),
  features: z
    .array(
      z.object({
        type: z.literal("Feature"),
        id: z.number().int().positive().safe(),
        geometry: z.object({
          type: z.literal("MultiPolygon"),
          coordinates: z.array(z.array(ring).min(1)).min(1),
        }),
        properties: boundarySchema.extend({
          geometry_sha256: z.string().regex(/^[a-f0-9]{64}$/),
        }),
      }),
    )
    .max(200),
});
export type BoundaryMap = z.infer<typeof boundaryMapSchema>;
