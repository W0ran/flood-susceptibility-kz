import { z } from "zod";
import {
  citiesSchema,
  boundaryMapSchema,
  layersSchema,
  legendSchema,
  pointSchema,
  summarySchema,
  tileJsonSchema,
  type DataKind,
  type CityId,
  type Version,
} from "./contracts";

export class ApiFailure extends Error {
  constructor(
    public readonly code: string,
    public readonly status = 0,
    public readonly requestId = "",
  ) {
    super(code);
  }
}

export function sameVersion(a: Version, b: Version): boolean {
  return (
    (
      [
        "city",
        "run_id",
        "data_kind",
        "model_id",
        "split_id",
        "grid_id",
        "grid_sha256",
        "classification_id",
        "output_space",
      ] as const
    ).every((key) => a[key] === b[key]) &&
    a.bbox.every((value, index) => value === b.bbox[index])
  );
}

export function assertVersion(expected: Version, actual: Version): void {
  if (!sameVersion(expected, actual)) throw new ApiFailure("version_mismatch");
}

export class ApiClient {
  constructor(
    readonly base: string,
    readonly kind: DataKind,
  ) {}

  async get<T>(
    path: string,
    schema: z.ZodType<T>,
    query: Record<string, string>,
    signal: AbortSignal,
  ): Promise<T> {
    const controller = new AbortController();
    const abort = () => controller.abort();
    signal.addEventListener("abort", abort, { once: true });
    if (signal.aborted) controller.abort();
    const timer = setTimeout(abort, 10000);
    try {
      const params = new URLSearchParams({ ...query, data_kind: this.kind });
      const response = await fetch(`${this.base}${path}?${params}`, {
        signal: controller.signal,
        credentials: "omit",
        redirect: "error",
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
      if (!response.ok) {
        const requestId = response.headers.get("X-Request-ID") || "";
        let code = "http_error";
        if (
          path === "/api/v1/explain" &&
          [404, 409].includes(response.status) &&
          response.body
        ) {
          const reader = response.body.getReader();
          try {
            const decoder = new TextDecoder();
            let text = "";
            while (text.length < 4096) {
              const { done, value } = await reader.read();
              if (done) {
                const parsed = z
                  .object({
                    error: z.object({
                      code: z.enum([
                        "nodata",
                        "outside_coverage",
                        "no_results",
                        "explanation_unavailable",
                      ]),
                    }),
                  })
                  .safeParse(JSON.parse(text + decoder.decode()));
                if (parsed.success) code = parsed.data.error.code;
                break;
              }
              if (value.byteLength > 4096) break;
              text += decoder.decode(value, { stream: true });
            }
          } catch {
            if (controller.signal.aborted) throw new ApiFailure("timeout");
          } finally {
            await reader.cancel();
          }
        }
        throw new ApiFailure(
          code,
          response.status,
          /^[a-f0-9]{32}$/.test(requestId) ? requestId : "",
        );
      }
      if (!response.headers.get("content-type")?.includes("application/json"))
        throw new ApiFailure("invalid_response");
      const reader = response.body?.getReader();
      if (!reader) throw new ApiFailure("invalid_response");
      const chunks: Uint8Array[] = [];
      let total = 0;
      try {
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          total += value.byteLength;
          if (total > 2_000_000) throw new ApiFailure("invalid_response");
          chunks.push(value);
        }
      } finally {
        await reader.cancel();
      }
      const body = new Uint8Array(total);
      let offset = 0;
      for (const chunk of chunks) {
        body.set(chunk, offset);
        offset += chunk.byteLength;
      }
      const result = schema.safeParse(
        JSON.parse(new TextDecoder().decode(body)),
      );
      if (!result.success) throw new ApiFailure("invalid_response");
      return result.data;
    } catch (error) {
      if (signal.aborted) throw new DOMException("Aborted", "AbortError");
      if (error instanceof ApiFailure) throw error;
      if (error instanceof SyntaxError)
        throw new ApiFailure("invalid_response");
      throw new ApiFailure(
        controller.signal.aborted ? "timeout" : "network_error",
      );
    } finally {
      clearTimeout(timer);
      signal.removeEventListener("abort", abort);
    }
  }

  async cities(signal: AbortSignal) {
    const cities = await this.get("/api/v1/cities", citiesSchema, {}, signal);
    if (
      cities.some((city) =>
        city.results.some((version) => version.data_kind !== this.kind),
      )
    )
      throw new ApiFailure("version_mismatch");
    return cities;
  }

  async resolveVersion(
    city: CityId,
    run: string,
    signal: AbortSignal,
  ): Promise<Version> {
    const value = await this.get(
      "/api/v1/summary",
      summarySchema,
      { city, run_id: run },
      signal,
    );
    if (
      value.version.city !== city ||
      value.version.run_id !== run ||
      value.version.data_kind !== this.kind
    )
      throw new ApiFailure("version_mismatch");
    return value.version;
  }

  async summary(version: Version, signal: AbortSignal, boundaryId?: number) {
    const summary = await this.get(
      "/api/v1/summary",
      summarySchema,
      {
        city: version.city,
        run_id: version.run_id,
        ...(boundaryId ? { boundary_id: String(boundaryId) } : {}),
      },
      signal,
    );
    assertVersion(version, summary.version);
    if (
      (summary.boundary?.boundary_id || undefined) !== boundaryId ||
      summary.scope !== (boundaryId ? "administrative" : "analysis_domain")
    )
      throw new ApiFailure("invalid_response");
    return summary;
  }

  async layers(version: Version, signal: AbortSignal) {
    const value = await this.get(
      `/api/v1/tiles/${version.city}/layers`,
      layersSchema,
      { run_id: version.run_id },
      signal,
    );
    assertVersion(version, value.version);
    return value;
  }

  async legend(version: Version, signal: AbortSignal) {
    const value = await this.get(
      `/api/v1/tiles/${version.city}/legend`,
      legendSchema,
      { run_id: version.run_id },
      signal,
    );
    assertVersion(version, value.version);
    return value;
  }

  async tileJson(version: Version, signal: AbortSignal) {
    const value = await this.get(
      `/api/v1/tiles/${version.city}/tilejson.json`,
      tileJsonSchema,
      {
        run_id: version.run_id,
        layer: "classes",
        tile_size: "256",
      },
      signal,
    );
    assertVersion(version, value.result_version);
    return value;
  }

  async boundaries(
    version: Version,
    boundaryVersion: string,
    signal: AbortSignal,
  ) {
    const value = await this.get(
      "/api/v1/boundaries",
      boundaryMapSchema,
      {
        city: version.city,
        run_id: version.run_id,
        boundary_version: boundaryVersion,
      },
      signal,
    );
    assertVersion(version, value.version);
    if (
      value.boundary_version !== boundaryVersion ||
      new Set(value.features.map((feature) => feature.id)).size !==
        value.features.length ||
      value.features.some((feature) => {
        const expected = version.boundaries.find(
          (item) => item.boundary_id === feature.id,
        );
        return (
          !expected ||
          feature.id !== feature.properties.boundary_id ||
          expected.version !== boundaryVersion ||
          expected.boundary_kind !== "district" ||
          expected.name !== feature.properties.name ||
          expected.admin_code !== feature.properties.admin_code ||
          feature.properties.version !== expected.version
        );
      })
    )
      throw new ApiFailure("version_mismatch");
    return value;
  }

  async point(
    version: Version,
    lat: number,
    lon: number,
    boundaryVersion: string,
    signal: AbortSignal,
  ) {
    const value = await this.get(
      "/api/v1/explain",
      pointSchema,
      {
        city: version.city,
        run_id: version.run_id,
        lat: String(lat),
        lon: String(lon),
        ...(boundaryVersion ? { boundary_version: boundaryVersion } : {}),
      },
      signal,
    );
    assertVersion(version, value.version);
    if (
      value.lat !== lat ||
      value.lon !== lon ||
      value.boundaries.some((b) => b.version !== boundaryVersion)
    )
      throw new ApiFailure("invalid_response");
    return value;
  }

  tileUrl(template: string, version: Version): string {
    const origin = new URL(
      this.base || window.location.origin,
      window.location.origin,
    );
    const url = new URL(
      template,
      this.base ? this.base + "/" : window.location.origin,
    );
    const prefix = this.base ? origin.pathname.replace(/\/$/, "") : "";
    const expected = `${prefix}/tiles/${version.city}/{z}/{x}/{y}.png`;
    const params = url.searchParams;
    if (
      url.origin !== origin.origin ||
      url.username ||
      url.password ||
      url.hash ||
      decodeURI(url.pathname) !== expected ||
      params.get("run_id") !== version.run_id ||
      params.get("data_kind") !== this.kind ||
      params.get("layer") !== "classes" ||
      params.get("tile_size") !== "256" ||
      [...params.keys()].length !== 4 ||
      new Set(params.keys()).size !== 4
    )
      throw new ApiFailure("unsafe_tile_url");
    return url.href.replace(/%7B([zxy])%7D/gi, "{$1}");
  }
}
