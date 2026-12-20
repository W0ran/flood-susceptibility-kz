import { useEffect, useState } from "react";
import { ApiClient, ApiFailure } from "./api";
import type { City } from "./contracts";
import type { Selection } from "./config";
import { loadSnapshot, type Snapshot } from "./model";

export type Remote<T> = {
  status: "loading" | "empty" | "ready" | "error";
  value: T | null;
  error: ApiFailure | null;
};

export function useCities(api: ApiClient, retry: number): Remote<City[]> {
  const [state, setState] = useState<Remote<City[]>>({
    status: "loading",
    value: null,
    error: null,
  });
  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading", value: null, error: null });
    api
      .cities(controller.signal)
      .then((value) => {
        if (!controller.signal.aborted)
          setState({ status: "ready", value, error: null });
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted)
          setState({
            status: "error",
            value: null,
            error:
              error instanceof ApiFailure
                ? error
                : new ApiFailure("network_error"),
          });
      });
    return () => controller.abort();
  }, [api, retry]);
  return state;
}

export function useSnapshot(
  api: ApiClient,
  city: City | undefined,
  selection: Selection,
  retry: number,
): Remote<Snapshot> {
  const selected =
    city?.results.find((value) => value.run_id === selection.run) ||
    (!selection.run ? city?.results[0] : undefined);
  const run = selection.run;
  const boundaryVersion = selection.boundaryVersion;
  const expectedKey = JSON.stringify([
    api.kind,
    city?.id,
    run,
    boundaryVersion,
    retry,
  ]);
  const [state, setState] = useState<Remote<Snapshot> & { key: string }>({
    key: expectedKey,
    status: "loading",
    value: null,
    error: null,
  });
  useEffect(() => {
    const controller = new AbortController();
    const publish = (value: Remote<Snapshot>) =>
      setState({ ...value, key: expectedKey });
    publish({ status: "loading", value: null, error: null });
    if (!city) return () => controller.abort();
    if (city.status === "no_results" && !run) {
      publish({ status: "empty", value: null, error: null });
      return () => controller.abort();
    }
    const resolve = selected
      ? Promise.resolve(selected)
      : api.resolveVersion(city.id, run, controller.signal);
    resolve
      .then((version) =>
        loadSnapshot(api, version, boundaryVersion, controller.signal),
      )
      .then((value) => {
        if (!controller.signal.aborted)
          publish({ status: "ready", value, error: null });
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted)
          publish({
            status: "error",
            value: null,
            error:
              error instanceof ApiFailure
                ? error
                : new ApiFailure("network_error"),
          });
      });
    return () => controller.abort();
  }, [api, city, selected, run, boundaryVersion, retry, expectedKey]);
  return state.key === expectedKey
    ? state
    : { status: "loading", value: null, error: null };
}
