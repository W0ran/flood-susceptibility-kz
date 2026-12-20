import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { ApiClient, sameVersion } from "./api";
import {
  cityNames,
  readSelection,
  runtime,
  selectionUrl,
  type Runtime,
  type Selection,
} from "./config";
import type { CityId, PointResult } from "./contracts";
import { About, Failure, Identity, LegendList, Statistics } from "./components";
import {
  className,
  messages,
  percent,
  storedLanguage,
  type Language,
} from "./i18n";
import type { TileState } from "./MapView";
import { districtVersions } from "./model";
import { useCities, useSnapshot } from "./use-data";

const cityOrder: CityId[] = ["petropavl", "oral", "kulsary", "atyrau"];
const MapView = lazy(() => import("./MapView"));

function MapApplication({
  configuration,
  initial,
}: {
  configuration: Runtime;
  initial: Selection;
}) {
  const [selection, setSelection] = useState(initial);
  const [language, setLanguage] = useState<Language>(storedLanguage);
  const [retry, setRetry] = useState(0);
  const [about, setAbout] = useState(false);
  const [tiles, setTiles] = useState<{ key: string; status: TileState }>({
    key: "",
    status: "loading",
  });
  const [point, setPoint] = useState<{
    key: string;
    status: "loading" | "ready" | "error";
    value: PointResult | null;
  } | null>(null);
  const pointRequest = useRef<AbortController | null>(null);
  const t = messages[language];
  const api = useMemo(
    () => new ApiClient(configuration.apiBase, selection.kind),
    [configuration.apiBase, selection.kind],
  );
  const catalogue = useCities(api, retry);
  const city = catalogue.value?.find((value) => value.id === selection.city);
  const result = useSnapshot(api, city, selection, retry);
  const snapshot =
    catalogue.status === "ready" && result.status === "ready"
      ? result.value
      : null;
  const version = snapshot?.summary.version;
  const key = version
    ? `${version.city}:${version.data_kind}:${version.run_id}:${version.grid_sha256}:${snapshot.boundaryVersion}`
    : selection.city;
  const tileState = tiles.key === key ? tiles.status : "loading";
  const phase =
    catalogue.status === "error" || result.status === "error"
      ? "error"
      : catalogue.status === "loading"
        ? "loading"
        : result.status;
  const mapState =
    phase !== "ready" ? phase : !snapshot?.tileUrl ? "unavailable" : tileState;
  const selectedDistrict = snapshot?.districts.find(
    (value) => value.boundary.boundary_id === selection.boundaryId,
  );
  const displayedSummary = selectedDistrict
    ? selectedDistrict.summary
    : selection.boundaryId === null
      ? snapshot?.summary
      : null;
  const currentPoint = point?.key === key ? point : null;

  useEffect(() => {
    document.documentElement.lang = language;
    document.title = city
      ? `${city.name[language]} · FloodMap KZ`
      : "FloodMap KZ";
    try {
      localStorage.setItem("floodmap-language", language);
    } catch {
      return;
    }
  }, [language, city]);

  useEffect(() => {
    const pop = () => {
      try {
        setSelection(readSelection(window.location.search, configuration));
      } catch {
        window.location.reload();
      }
    };
    window.addEventListener("popstate", pop);
    return () => window.removeEventListener("popstate", pop);
  }, [configuration]);

  useEffect(() => {
    if (version)
      history.replaceState(
        null,
        "",
        selectionUrl({
          ...selection,
          run: version.run_id,
          boundaryVersion: snapshot?.boundaryVersion || "",
        }),
      );
  }, [version, selection, snapshot?.boundaryVersion]);

  useEffect(() => () => pointRequest.current?.abort(), [key]);

  const update = useCallback((next: Selection): void => {
    pointRequest.current?.abort();
    history.pushState(null, "", selectionUrl(next));
    setSelection(next);
  }, []);

  const onDistrict = useCallback(
    (id: number) => {
      setPoint(null);
      update({ ...selection, boundaryId: id });
    },
    [selection, update],
  );

  const onPoint = useCallback(
    (lat: number, lon: number): void => {
      if (!version || !snapshot?.tileUrl) return;
      pointRequest.current?.abort();
      const controller = new AbortController();
      pointRequest.current = controller;
      setPoint({ key, status: "loading", value: null });
      api
        .point(version, lat, lon, snapshot.boundaryVersion, controller.signal)
        .then((value) => {
          if (controller.signal.aborted || !sameVersion(version, value.version))
            return;
          setPoint({ key, status: "ready", value });
        })
        .catch(() => {
          if (!controller.signal.aborted)
            setPoint({ key, status: "error", value: null });
        });
    },
    [api, version, snapshot, key],
  );

  const onTiles = useCallback(
    (status: TileState) => setTiles({ key, status }),
    [key],
  );
  const reload = (): void => setRetry((value) => value + 1);
  const availableBoundaries = version ? districtVersions(version) : [];
  const rankable =
    snapshot?.districts.filter(
      (item) =>
        item.summary?.high_very_high_share !== null && item.summary !== null,
    ).length || 0;

  return (
    <div
      className="application"
      data-city={selection.city}
      data-kind={selection.kind}
      data-run={version?.run_id || ""}
      data-grid={version?.grid_sha256 || ""}
      data-classification={version?.classification_id || ""}
      data-map-state={mapState}
    >
      <a className="skip-link" href="#city-panel">
        {t.city}
      </a>
      <header className="site-header">
        <a
          className="brand"
          href={selectionUrl({
            city: "petropavl",
            kind: "real",
            run: "",
            boundaryId: null,
            boundaryVersion: "",
          })}
          aria-label="FloodMap KZ"
        >
          <span className="brand-icon" aria-hidden="true">
            F
          </span>
          <span>FloodMap KZ</span>
        </a>
        <nav aria-label={t.map}>
          <span className="nav-active" aria-current="page">
            {t.map}
          </span>
          <button type="button" disabled title={t.comingSoon}>
            {t.compare}
          </button>
          <button type="button" onClick={() => setAbout(true)}>
            {t.about}
          </button>
        </nav>
        <div className="language-switch" role="group" aria-label={t.language}>
          {(["kk", "ru", "en"] as const).map((value) => (
            <button
              type="button"
              key={value}
              lang={value}
              aria-pressed={language === value}
              onClick={() => setLanguage(value)}
            >
              {{ kk: "ҚАЗ", ru: "РУС", en: "ENG" }[value]}
            </button>
          ))}
        </div>
      </header>
      <div
        className={
          selection.kind === "synthetic_test"
            ? "science-banner synthetic-banner"
            : "science-banner"
        }
        role="note"
      >
        <span aria-hidden="true">●</span>
        {selection.kind === "synthetic_test" ? t.synthetic : t.scoreNote}
      </div>
      <main className="map-layout">
        <aside className="city-panel" id="city-panel" aria-label={t.city}>
          <section className="city-selector">
            <h1>{t.city}</h1>
            <div className="city-buttons">
              {cityOrder.map((id) => (
                <button
                  type="button"
                  key={id}
                  aria-pressed={selection.city === id}
                  disabled={!catalogue.value}
                  onClick={() =>
                    update({
                      city: id,
                      kind: selection.kind,
                      run: "",
                      boundaryId: null,
                      boundaryVersion: "",
                    })
                  }
                >
                  {catalogue.value?.find((value) => value.id === id)?.name[
                    language
                  ] || cityNames[id][language]}
                </button>
              ))}
            </div>
          </section>
          {city && city.results.length > 1 && (
            <label className="field-label">
              {t.result}
              <select
                aria-label={t.result}
                value={
                  version?.run_id || selection.run || city.results[0]?.run_id
                }
                onChange={(event) =>
                  update({
                    ...selection,
                    run: event.target.value,
                    boundaryId: null,
                    boundaryVersion: "",
                  })
                }
              >
                {city.results.map((value) => (
                  <option key={value.run_id} value={value.run_id}>
                    {value.run_id}
                  </option>
                ))}
              </select>
            </label>
          )}
          {city?.results_truncated && (
            <p className="muted">{t.truncatedRuns}</p>
          )}
          {phase === "loading" && (
            <div className="sidebar-loading" role="status">
              <div className="skeleton" />
              <div className="skeleton" />
              <p>
                {catalogue.status === "loading"
                  ? t.loadingCatalogue
                  : t.loading}
              </p>
            </div>
          )}
          {snapshot && (
            <>
              <section className="legend-section">
                <h2>{t.susceptibility}</h2>
                <LegendList
                  entries={snapshot.legend.classes}
                  language={language}
                />
              </section>
              <section className="ranking-section">
                <h2>{t.districts}</h2>
                <p className="ranking-note">{t.rankingNote}</p>
                {availableBoundaries.length > 1 && (
                  <label className="field-label">
                    {t.boundaryVersion}
                    <select
                      aria-label={t.boundaryVersion}
                      value={snapshot.boundaryVersion}
                      onChange={(event) =>
                        update({
                          ...selection,
                          boundaryVersion: event.target.value,
                          boundaryId: null,
                        })
                      }
                    >
                      {availableBoundaries.map((value) => (
                        <option key={value}>{value}</option>
                      ))}
                    </select>
                  </label>
                )}
                {snapshot.districts.length === 0 ? (
                  <p className="muted">{t.noDistricts}</p>
                ) : (
                  <>
                    <label className="sr-only" htmlFor="district-select">
                      {t.district}
                    </label>
                    <select
                      id="district-select"
                      value={selection.boundaryId || ""}
                      onChange={(event) =>
                        update({
                          ...selection,
                          boundaryId: event.target.value
                            ? Number(event.target.value)
                            : null,
                        })
                      }
                    >
                      <option value="">{t.allDistricts}</option>
                      {snapshot.districts.map(({ boundary }) => (
                        <option
                          key={boundary.boundary_id}
                          value={boundary.boundary_id}
                        >
                          {boundary.name}
                        </option>
                      ))}
                    </select>
                    <ol className="district-list">
                      {snapshot.districts.map(
                        ({ boundary, summary }, index) => (
                          <li key={boundary.boundary_id}>
                            <button
                              type="button"
                              aria-pressed={
                                boundary.boundary_id === selection.boundaryId
                              }
                              onClick={() =>
                                update({
                                  ...selection,
                                  boundaryId: boundary.boundary_id,
                                })
                              }
                            >
                              <span className="district-name">
                                {index < rankable && (
                                  <span className="sr-only">{index + 1}. </span>
                                )}
                                {boundary.name}
                              </span>
                              <span className="district-bar" aria-hidden="true">
                                {summary?.classes.slice(3).map((entry) => (
                                  <i
                                    key={entry.class_id}
                                    style={{
                                      width: `${(entry.share_valid_area || 0) * 100}%`,
                                      backgroundColor: entry.colour,
                                    }}
                                  />
                                ))}
                              </span>
                              <strong>
                                {percent(
                                  summary?.high_very_high_share,
                                  language,
                                )}
                              </strong>
                              {(!summary ||
                                summary.high_very_high_share === null) && (
                                <span className="district-missing">
                                  {summary ? t.noCoverage : t.missingStatistics}
                                </span>
                              )}
                            </button>
                          </li>
                        ),
                      )}
                    </ol>
                  </>
                )}
                {snapshot.incomplete && (
                  <p className="warning-text">
                    {t.incomplete} {t.partialRanking}
                  </p>
                )}
              </section>
              <p className="point-hint">
                <span aria-hidden="true">i</span>
                {t.pointHint}
              </p>
              {displayedSummary && (
                <Statistics summary={displayedSummary} language={language} />
              )}
              {selection.boundaryId !== null && !displayedSummary && (
                <p className="warning-text">{t.missingStatistics}</p>
              )}
              {version && <Identity version={version} language={language} />}
            </>
          )}
          {phase === "empty" && <p className="muted">{t.noDistricts}</p>}
        </aside>
        <section className="map-stage" aria-label={t.map}>
          <Suspense
            fallback={
              <div className="map-status" role="status">
                {t.loading}
              </div>
            }
          >
            <MapView
              city={selection.city}
              snapshot={snapshot}
              language={language}
              basemap={configuration.basemapEnabled}
              onPoint={onPoint}
              onTiles={onTiles}
              selectedDistrict={selection.boundaryId}
              onDistrict={onDistrict}
            />
          </Suspense>
          {phase === "loading" && (
            <div className="map-status">
              <span className="spinner" aria-hidden="true" />
              <span role="status">{t.loading}</span>
            </div>
          )}
          {phase === "empty" && (
            <section className="state-card empty-card" role="status">
              <span className="state-symbol" aria-hidden="true">
                i
              </span>
              <h2>
                {selection.kind === "real" ? t.noResults : t.noTestResults}
              </h2>
              <p>
                {selection.kind === "real"
                  ? t.noResultsDetail
                  : t.noTestResultsDetail}
              </p>
            </section>
          )}
          {phase === "error" && (
            <Failure
              error={catalogue.error || result.error}
              language={language}
              retry={reload}
            />
          )}
          {snapshot?.geometryUnavailable && (
            <div className="geometry-notice" role="status">
              {t.geometryUnavailable}
            </div>
          )}
          {phase === "ready" && !snapshot?.tileUrl && (
            <div className="map-notice" role="status">
              {t.noLayer}
            </div>
          )}
          {snapshot?.tileUrl && (
            <div
              className={
                tileState === "error" ? "map-notice tile-notice" : "tile-status"
              }
              role="status"
            >
              {tileState === "error"
                ? t.tileError
                : tileState === "ready"
                  ? t.mapReady
                  : t.mapLoading}
              {tileState === "error" && (
                <button type="button" onClick={reload}>
                  {t.retry}
                </button>
              )}
            </div>
          )}
          {currentPoint && (
            <section className="point-card" aria-label={t.point}>
              <button
                className="close-point"
                type="button"
                aria-label={t.close}
                onClick={() => {
                  pointRequest.current?.abort();
                  setPoint(null);
                }}
              >
                ×
              </button>
              <h2>{t.point}</h2>
              {currentPoint.status === "loading" ? (
                <p role="status">{t.pointLoading}</p>
              ) : currentPoint.value ? (
                <>
                  <strong>
                    {className(currentPoint.value.class_id, language)}
                  </strong>
                  <dl>
                    <dt>{t.pointScore}</dt>
                    <dd>
                      {new Intl.NumberFormat(language, {
                        maximumFractionDigits: 4,
                      }).format(currentPoint.value.score)}
                    </dd>
                    <dt>{t.coordinates}</dt>
                    <dd>
                      {currentPoint.value.lat.toFixed(5)},{" "}
                      {currentPoint.value.lon.toFixed(5)}
                    </dd>
                  </dl>
                  <p>{t.scoreNote}</p>
                </>
              ) : (
                <p>{t.pointUnavailable}</p>
              )}
            </section>
          )}
        </section>
      </main>
      {about && <About language={language} close={() => setAbout(false)} />}
    </div>
  );
}

export default function App({
  configuration = runtime,
}: {
  configuration?: Runtime;
}) {
  const initial = useMemo(() => {
    try {
      return readSelection(window.location.search, configuration);
    } catch {
      return null;
    }
  }, [configuration]);
  if (!initial)
    return (
      <main className="invalid-selection">
        <span className="brand-icon" aria-hidden="true">
          F
        </span>
        <h1>FloodMap KZ</h1>
        <p role="alert">{messages[storedLanguage()].selectionError}</p>
        <a href="/">{messages[storedLanguage()].home}</a>
      </main>
    );
  return <MapApplication configuration={configuration} initial={initial} />;
}
