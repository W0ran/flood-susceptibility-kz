import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import App from "../app/App";
import { ApiClient, ApiFailure } from "../app/api";
import { pointSchema } from "../app/contracts";
import { failureReason } from "../app/explanation";
import { response, serveFixture, version } from "./fixtures";

vi.mock("../app/MapView", () => ({ default: () => null }));

function cell(lat = 54.8, values = [-0.125, 0.25, 0]) {
  const sum = values.reduce((n, x) => n + Math.abs(x), 0);
  const order = ["slope", "hand", "elevation"];
  return {
    version,
    lat,
    lon: 69.1,
    row: 0,
    column: 0,
    score: 0.5,
    class_id: 3,
    class_name: "SYNTHETIC CLASS",
    base_value: 0.5 - values.reduce((n, x) => n + x, 0),
    feature_order: order,
    factors: values.map((shap, i) => ({
      name: order[i]!,
      shap,
      importance: Math.abs(shap),
      share_percent: sum ? (100 * Math.abs(shap)) / sum : 0,
      unit: "class_1_rf_score",
      value: i === 1 ? 0 : null,
      value_unit: "m",
    })),
    additivity_error: 0,
    additivity_tolerance: 1e-6,
    boundary_status: "outside",
    boundaries: [],
  };
}
const client = new ApiClient("", "synthetic_test");
const load = () =>
  client.point(
    version,
    54.8,
    69.1,
    "synthetic-v1",
    new AbortController().signal,
  );
describe("explanation contract", () => {
  it("checks signed additivity against the reported residual and tolerance", () => {
    expect(pointSchema.parse(cell()).factors.map((f) => f.shap)).toEqual([
      -0.125, 0.25, 0,
    ]);
    expect(
      pointSchema.safeParse({
        ...cell(),
        base_value: 0.3750005,
        additivity_error: 5e-7,
      }).success,
    ).toBe(true);
    for (const override of [
      { base_value: 0.376, additivity_error: 0.001 },
      { additivity_error: 1e-7 },
      { score: 0.125 },
      { column: -1 },
      { base_value: null },
      { factors: [] },
      { feature_order: ["hand", "slope", "elevation"] },
      { feature_order: ["slope", "slope", "elevation"] },
      { additivity_tolerance: -1 },
    ]) {
      expect(pointSchema.safeParse({ ...cell(), ...override }).success).toBe(
        false,
      );
    }
  });
  it.each([
    { importance: -0.125 },
    { share_percent: 0 },
    { share_percent: -1 },
    { value: Infinity },
    { shap: NaN },
    { shap: 0.125 },
    { unit: "percent" },
  ])("rejects malformed contribution %o", (patch) => {
    const data = cell();
    Object.assign(data.factors[0]!, patch);
    expect(pointSchema.safeParse(data).success).toBe(false);
  });
  it.each([
    "city",
    "run_id",
    "data_kind",
    "model_id",
    "split_id",
    "grid_id",
    "grid_sha256",
    "classification_id",
    "output_space",
  ])("rejects mismatched %s", async (key) => {
    const wrong = {
      ...version,
      [key]:
        key === "city"
          ? "oral"
          : key === "data_kind"
            ? "real"
            : key === "grid_sha256"
              ? "b".repeat(64)
              : "wrong",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => response({ ...cell(), version: wrong })),
    );
    await expect(load()).rejects.toBeInstanceOf(ApiFailure);
  });
  it.each([
    [404, "nodata", "missing"],
    [404, "outside_coverage", "outside"],
    [409, "explanation_unavailable", "unavailable"],
    [409, "ambiguous_result", "mismatch"],
    [422, "invalid_request", "rejected"],
    [503, "asset_unavailable", "offline"],
  ] as const)("handles %i %s", async (status, code, reason) => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        response({ error: { code, message: "internal" } }, status),
      ),
    );
    expect(await load().catch(failureReason)).toBe(reason);
  });
  it("expires unfinished requests", async () => {
    vi.useFakeTimers();
    try {
      vi.stubGlobal(
        "fetch",
        vi.fn(
          (_url: string, { signal }: RequestInit) =>
            new Promise((_resolve, reject) =>
              signal?.addEventListener("abort", () => reject(new Error())),
            ),
        ),
      );
      const pending = load().catch(failureReason);
      await vi.advanceTimersByTimeAsync(10001);
      expect(await pending).toBe("timeout");
    } finally {
      vi.useRealTimers();
    }
  });
});
async function open(
  explain: (url: string, signal: AbortSignal) => Promise<Response>,
) {
  history.replaceState(null, "", "/?data_kind=synthetic_test");
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, options: RequestInit) =>
      url.includes("/explain?")
        ? explain(url, options.signal!)
        : serveFixture(url),
    ),
  );
  render(
    <App
      configuration={{
        apiBase: "",
        syntheticEnabled: true,
        basemapEnabled: false,
      }}
    />,
  );
  await screen.findByText("1 · Very low");
  const input = screen.getByRole("textbox");
  return (lat: number) => {
    fireEvent.change(input, { target: { value: lat + ", 69.1" } });
    fireEvent.submit(input.closest("form")!);
  };
}
describe("explanation panel", () => {
  it("orders by magnitude, preserves zero and omits absent measurements", async () => {
    const submit = await open(async () => response(cell()));
    submit(54.8);
    await screen.findByText("Factor contributions · SHAP");
    const items = document.querySelectorAll(".shap-list li");
    expect([...items].map((el) => el.getAttribute("data-feature"))).toEqual([
      "hand",
      "slope",
      "elevation",
    ]);
    expect(items[0]).toHaveTextContent("+0.25");
    expect(items[1]).toHaveTextContent("−0.125");
    expect(items[0]).toHaveTextContent("0 m");
    expect(items[1]!.querySelector("small")).toBeNull();
  });
  it("explains a flat score without dividing by zero", async () => {
    const submit = await open(async () => response(cell(54.8, [0, 0, 0])));
    submit(54.8);
    await screen.findByText(/All contributions are zero/);
    expect(document.querySelector(".point-card")).not.toHaveTextContent(
      /NaN|Infinity|%/,
    );
  });
  it("discards late responses across clicks, close and city changes", async () => {
    const pending: { signal: AbortSignal; done: (value: Response) => void }[] =
      [];
    const submit = await open(
      (_url, signal) =>
        new Promise<Response>((done) => pending.push({ signal, done })),
    );
    submit(54.8);
    expect(await screen.findByText(/Reading the source cell/)).toBeVisible();
    submit(54.9);
    expect(pending[0]!.signal.aborted).toBe(true);
    await act(async () => pending[1]!.done(response(cell(54.9))));
    await act(async () => pending[0]!.done(response(cell())));
    await waitFor(() =>
      expect(document.querySelector(".point-card")).toHaveAttribute(
        "data-status",
        "ready",
      ),
    );
    expect(document.querySelector(".point-card")).toHaveTextContent(
      "54.900000",
    );
    submit(54.7);
    expect(document.querySelector(".shap-score")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(pending[2]!.signal.aborted).toBe(true);
    submit(54.6);
    fireEvent.click(screen.getByRole("button", { name: /^oral$/ }));
    expect(pending[3]!.signal.aborted).toBe(true);
    await act(async () => pending[3]!.done(response(cell(54.6))));
    expect(document.querySelector(".point-card")).toBeNull();
  });
});
