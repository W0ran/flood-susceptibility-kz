import { ApiClient, ApiFailure } from "./api";
import {
  legendEntrySchema,
  type Boundary,
  type LegendEntry,
  type Summary,
  type Version,
} from "./contracts";

export type DistrictResult = { boundary: Boundary; summary: Summary | null };
export type Snapshot = Awaited<ReturnType<typeof loadSnapshot>>;

export function validateLegend(entries: LegendEntry[]): void {
  if (
    entries.length !== 5 ||
    entries.some(
      (entry, index) =>
        entry.class_id !== index + 1 ||
        entry.lower_bound > entry.upper_bound ||
        entry.lower_inclusive !== (index === 0) ||
        !entry.upper_inclusive ||
        (index > 0 && entry.lower_bound !== entries[index - 1]?.upper_bound),
    ) ||
    entries[0]?.lower_bound !== 0 ||
    entries[4]?.upper_bound !== 1
  )
    throw new ApiFailure("invalid_response");
}

export function validateSummary(summary: Summary): void {
  validateLegend(summary.classes);
  const valid = summary.valid_cells;
  const classes = summary.classes;
  const area = classes.reduce((sum, item) => sum + item.area_m2, 0);
  const high = classes
    .slice(3)
    .reduce((sum, item) => sum + (item.share_valid_area ?? 0), 0);
  if (
    valid > summary.domain_cells ||
    classes.reduce((sum, item) => sum + item.pixel_count, 0) !== valid ||
    Math.abs(area - summary.valid_area_m2) > Math.max(1e-5, area * 1e-9) ||
    classes.some((item) =>
      valid
        ? item.share_valid_area === null ||
          Math.abs(item.share_valid_area - item.pixel_count / valid) > 1e-8
        : item.share_valid_area !== null || item.area_m2 !== 0,
    ) ||
    (valid
      ? summary.high_very_high_share === null ||
        Math.abs(summary.high_very_high_share - high) > 1e-8
      : summary.high_very_high_share !== null)
  )
    throw new ApiFailure("invalid_response");
}

export function rankDistricts(results: DistrictResult[]): DistrictResult[] {
  return [...results].sort((a, b) => {
    const left = a.summary?.high_very_high_share;
    const right = b.summary?.high_very_high_share;
    if (left === null || left === undefined)
      return right === null || right === undefined
        ? a.boundary.boundary_id - b.boundary.boundary_id
        : 1;
    if (right === null || right === undefined) return -1;
    return (
      right - left ||
      a.boundary.admin_code.localeCompare(b.boundary.admin_code, "en") ||
      a.boundary.boundary_id - b.boundary.boundary_id
    );
  });
}

export async function mapLimited<T, R>(
  items: T[],
  limit: number,
  signal: AbortSignal,
  transform: (item: T) => Promise<R>,
): Promise<R[]> {
  const results: R[] = new Array(items.length);
  let index = 0;
  await Promise.all(
    Array.from({ length: Math.min(limit, items.length) }, async () => {
      for (;;) {
        signal.throwIfAborted();
        const current = index++;
        if (current >= items.length) break;
        const item = items[current];
        if (item !== undefined) results[current] = await transform(item);
      }
    }),
  );
  return results;
}

export function districtVersions(version: Version): string[] {
  return [
    ...new Set(
      version.boundaries
        .filter((item) => item.boundary_kind === "district")
        .map((item) => item.version),
    ),
  ].sort();
}

export async function loadSnapshot(
  api: ApiClient,
  version: Version,
  requestedBoundaryVersion: string,
  signal: AbortSignal,
) {
  const availableVersions = districtVersions(version);
  const boundaryVersion =
    requestedBoundaryVersion || availableVersions[0] || "";
  if (
    requestedBoundaryVersion &&
    !availableVersions.includes(requestedBoundaryVersion)
  )
    throw new ApiFailure("boundary_unavailable");
  const [summary, layers, legend] = await Promise.all([
    api.summary(version, signal),
    api.layers(version, signal),
    api.legend(version, signal),
  ]);
  validateSummary(summary);
  validateLegend(legend.classes);
  if (
    JSON.stringify(
      summary.classes.map((entry) => legendEntrySchema.parse(entry)),
    ) !== JSON.stringify(legend.classes)
  )
    throw new ApiFailure("version_mismatch");
  const layer = layers.layers.find((item) => item.id === "classes");
  if (
    layer &&
    (layer.unit !== "susceptibility_class" || layer.resampling !== "nearest")
  )
    throw new ApiFailure("invalid_response");
  const [tilejson, districts, boundaries] = await Promise.all([
    layer ? api.tileJson(version, signal) : Promise.resolve(null),
    mapLimited(
      version.boundaries.filter(
        (item) =>
          item.boundary_kind === "district" && item.version === boundaryVersion,
      ),
      4,
      signal,
      async (boundary): Promise<DistrictResult> => {
        try {
          const statistics = await api.summary(
            version,
            signal,
            boundary.boundary_id,
          );
          validateSummary(statistics);
          if (JSON.stringify(statistics.boundary) !== JSON.stringify(boundary))
            throw new ApiFailure("version_mismatch");
          return { boundary, summary: statistics };
        } catch (error) {
          if (
            signal.aborted ||
            (error instanceof ApiFailure &&
              ["version_mismatch", "invalid_response"].includes(error.code))
          )
            throw error;
          return { boundary, summary: null };
        }
      },
    ),
    boundaryVersion
      ? api
          .boundaries(version, boundaryVersion, signal)
          .catch((error: unknown) => {
            if (
              signal.aborted ||
              (error instanceof ApiFailure &&
                ["version_mismatch", "invalid_response"].includes(error.code))
            )
              throw error;
            return null;
          })
      : Promise.resolve(null),
  ]);
  if (
    tilejson &&
    (tilejson.minzoom > tilejson.maxzoom ||
      tilejson.minzoom !== layers.minzoom ||
      tilejson.maxzoom !== layers.maxzoom ||
      !layers.tile_sizes.includes(256) ||
      tilejson.bounds.some((value, index) => value !== version.bbox[index]))
  )
    throw new ApiFailure("invalid_response");
  const tileUrl = tilejson
    ? api.tileUrl(tilejson.tiles[0] || "", version)
    : null;
  return {
    summary,
    layers,
    legend,
    tilejson,
    tileUrl,
    boundaryVersion,
    boundaries,
    geometryUnavailable: Boolean(boundaryVersion && !boundaries),
    districts: rankDistricts(districts),
    incomplete:
      version.boundaries_truncated ||
      Boolean(boundaries?.truncated) ||
      districts.some((item) => item.summary === null),
  };
}
