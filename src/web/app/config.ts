import {
  cityIdSchema,
  kindSchema,
  type CityId,
  type DataKind,
} from "./contracts";

export type Runtime = {
  apiBase: string;
  syntheticEnabled: boolean;
  basemapEnabled: boolean;
  invalidConfiguration?: boolean;
};
export type Selection = {
  city: CityId;
  run: string;
  kind: DataKind;
  boundaryVersion: string;
  boundaryId: number | null;
};

export function validateBase(base: string): string {
  if (!base) return "";
  const parsed = new URL(base, window.location.origin);
  if (
    !["http:", "https:"].includes(parsed.protocol) ||
    parsed.username ||
    parsed.password ||
    parsed.search ||
    parsed.hash ||
    base.startsWith("//")
  ) {
    throw new Error("Invalid API configuration");
  }
  if (window.location.protocol === "https:" && parsed.protocol !== "https:")
    throw new Error("Invalid API configuration");
  return parsed.href.replace(/\/$/, "");
}

export function createRuntime(
  base: string,
  syntheticEnabled: boolean,
  basemapEnabled: boolean,
): Runtime {
  try {
    return { apiBase: validateBase(base), syntheticEnabled, basemapEnabled };
  } catch {
    return {
      apiBase: "",
      syntheticEnabled,
      basemapEnabled,
      invalidConfiguration: true,
    };
  }
}

export const runtime = createRuntime(
  import.meta.env.VITE_API_BASE_URL || "",
  import.meta.env.VITE_ENABLE_SYNTHETIC_TESTS === "true",
  import.meta.env.VITE_BASEMAP_ENABLED !== "false",
);

export function readSelection(
  search: string,
  configuration: Runtime,
): Selection {
  if (configuration.invalidConfiguration)
    throw new Error("Invalid API configuration");
  const query = new URLSearchParams(search);
  for (const name of [
    "city",
    "run_id",
    "data_kind",
    "boundary_version",
    "boundary_id",
  ]) {
    if (query.getAll(name).length > 1) throw new Error("Invalid selection");
  }
  const city = cityIdSchema.parse(query.get("city") || "petropavl");
  const kind = kindSchema.parse(query.get("data_kind") || "real");
  if (kind === "synthetic_test" && !configuration.syntheticEnabled)
    throw new Error("Synthetic mode is disabled");
  const run = query.get("run_id") || "";
  const boundaryVersion = query.get("boundary_version") || "";
  if (
    [run, boundaryVersion].some(
      (value) => value && !/^[A-Za-z0-9_.:-]{1,128}$/.test(value),
    )
  )
    throw new Error("Invalid selection");
  const rawId = query.get("boundary_id");
  const boundaryId = rawId === null ? null : Number(rawId);
  if (
    boundaryId !== null &&
    (!/^\d+$/.test(rawId || "") ||
      !Number.isSafeInteger(boundaryId) ||
      boundaryId <= 0)
  )
    throw new Error("Invalid district");
  return { city, run, kind, boundaryVersion, boundaryId };
}

export const cityBounds: Record<CityId, [number, number, number, number]> = {
  petropavl: [69.01, 54.75, 69.34, 54.99],
  oral: [51.21, 51.13, 51.53, 51.38],
  kulsary: [53.95, 46.92, 54.09, 46.99],
  atyrau: [51.7, 47.01, 52.09, 47.23],
};

export const cityNames: Record<CityId, Record<"en" | "ru" | "kk", string>> = {
  petropavl: { en: "Petropavl", ru: "Петропавловск", kk: "Петропавл" },
  oral: { en: "Oral", ru: "Уральск", kk: "Орал" },
  kulsary: { en: "Kulsary", ru: "Кульсары", kk: "Құлсары" },
  atyrau: { en: "Atyrau", ru: "Атырау", kk: "Атырау" },
};

export function selectionUrl(selection: Selection): string {
  const query = new URLSearchParams({
    city: selection.city,
    data_kind: selection.kind,
  });
  if (selection.run) query.set("run_id", selection.run);
  if (selection.boundaryVersion)
    query.set("boundary_version", selection.boundaryVersion);
  if (selection.boundaryId !== null)
    query.set("boundary_id", String(selection.boundaryId));
  return `${window.location.pathname}?${query}`;
}
