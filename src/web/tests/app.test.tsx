import { useEffect } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import App from "../app/App";
import { emptyCities, response, serveFixture, version } from "./fixtures";

vi.mock("../app/MapView", () => ({
  default: function MockMap({ onTiles }: { onTiles: (state: string) => void }) {
    useEffect(() => {
      onTiles("ready");
    }, [onTiles]);
    return <div aria-label="Map integration stub" />;
  },
}));

const configuration = {
  apiBase: "",
  syntheticEnabled: true,
  basemapEnabled: false,
};

function start(): void {
  history.replaceState(null, "", "/?data_kind=synthetic_test");
  localStorage.setItem("floodmap-language", "en");
}

describe("city map application integration", () => {
  it("shows real absence without requesting synthetic results or painting illustrative classes", async () => {
    const fetcher = vi.fn().mockResolvedValue(response(emptyCities));
    vi.stubGlobal("fetch", fetcher);
    localStorage.setItem("floodmap-language", "en");
    render(
      <App configuration={{ ...configuration, syntheticEnabled: false }} />,
    );
    expect(
      await screen.findByText("Real results are not available yet"),
    ).toBeVisible();
    expect(screen.queryByText("Very high")).not.toBeInTheDocument();
    expect(
      fetcher.mock.calls.every(([url]) =>
        String(url).includes("data_kind=real"),
      ),
    ).toBe(true);
  });
  it("rejects a synthetic deep link in the production configuration before HTTP", () => {
    start();
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    render(
      <App configuration={{ ...configuration, syntheticEnabled: false }} />,
    );
    expect(screen.getByRole("alert")).toBeVisible();
    expect(fetcher).not.toHaveBeenCalled();
  });
  it("renders the actual legend and district summary, pins the URL, and persists language", async () => {
    start();
    vi.stubGlobal("fetch", vi.fn(serveFixture));
    const { container } = render(<App configuration={configuration} />);
    expect(await screen.findByText("1 · Very low")).toBeVisible();
    expect(container.querySelector(".legend-list")?.children).toHaveLength(5);
    expect(screen.getByText(/SYNTHETIC SOFTWARE TEST/)).toBeVisible();
    await userEvent.selectOptions(
      screen.getByLabelText("District", { exact: true }),
      "1",
    );
    expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(
      5,
    );
    await waitFor(() =>
      expect(window.location.search).toContain("run_id=synthetic-test-v1"),
    );
    expect(window.location.search).toContain("boundary_id=1");
    await userEvent.click(screen.getByRole("button", { name: "РУС" }));
    expect(await screen.findByText("1 · Очень низкая")).toBeVisible();
    expect(document.documentElement.lang).toBe("ru");
    expect(localStorage.getItem("floodmap-language")).toBe("ru");
  });
  it("clears old result identities when a different city has no published result", async () => {
    start();
    vi.stubGlobal("fetch", vi.fn(serveFixture));
    const { container } = render(<App configuration={configuration} />);
    await screen.findByText("1 · Very low");
    await userEvent.click(screen.getByRole("button", { name: /^oral$/ }));
    expect(
      await screen.findByText("Test results are not available for this city"),
    ).toBeVisible();
    expect(container.querySelector("[data-run]")).toHaveAttribute(
      "data-run",
      "",
    );
    expect(screen.queryByText("1 · Very low")).not.toBeInTheDocument();
  });
  it("shows a safe recoverable API error", async () => {
    start();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(response({ message: "secret" }, 503)),
    );
    render(<App configuration={configuration} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "City data could not be loaded",
    );
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
    expect(screen.queryByText("secret")).not.toBeInTheDocument();
  });
});

describe("point search integration", () => {
  it.each(["network", "version", "position", "kind"])(
    "never shows a score after a %s error",
    async (reason) => {
      start();
      vi.stubGlobal(
        "fetch",
        vi.fn(async (url: string) => {
          if (!url.includes("/explain?")) return serveFixture(url);
          if (reason === "network") throw new Error("private network message");
          return response({
            version: {
              ...version,
              run_id: reason === "version" ? "wrong" : version.run_id,
              data_kind: reason === "kind" ? "real" : version.data_kind,
            },
            lat: reason === "position" ? 54.5 : 54.8,
            lon: 69.1,
            row: 1,
            column: 1,
            score: 0.2,
            class_id: 1,
            class_name: "synthetic",
            boundary_status: "outside",
            boundaries: [],
          });
        }),
      );
      const { container } = render(<App configuration={configuration} />);
      await screen.findByText("1 · Very low");
      const field = screen.getByRole("textbox");
      await userEvent.type(field, "54.8, 69.1{Enter}");
      expect(
        await screen.findByText(/Could not retrieve the source cell/),
      ).toBeVisible();
      expect(container.querySelector(".point-card strong")).toBeNull();
      expect(document.body).not.toHaveTextContent("private network message");
    },
  );
  it("aborts a pending address on city change and keeps address text local", async () => {
    start();
    let pending: AbortSignal | undefined;
    const calls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string, options: RequestInit) => {
        calls.push(url);
        if (!url.includes("/geocoder/")) return serveFixture(url);
        pending = options.signal!;
        return new Promise<Response>((_, reject) =>
          pending!.addEventListener("abort", () =>
            reject(new Error("aborted")),
          ),
        );
      }),
    );
    render(<App configuration={configuration} />);
    await screen.findByText("1 · Very low");
    await userEvent.type(
      screen.getByRole("textbox"),
      "Private Street 21{Enter}",
    );
    expect(await screen.findByText("Searching…")).toBeVisible();
    expect(pending?.aborted).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "oral" }));
    expect(pending?.aborted).toBe(true);
    expect(calls.join(" ")).not.toContain("Private");
    expect(location.href).not.toContain("Private");
    expect(screen.getByRole("textbox")).toHaveValue("");
  });
});
