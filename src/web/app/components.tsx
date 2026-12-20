import { useEffect, useRef } from "react";
import { ApiFailure } from "./api";
import type { LegendEntry, Summary, Version } from "./contracts";
import { area, className, messages, percent, type Language } from "./i18n";

export function Failure({
  error,
  language,
  retry,
}: {
  error: ApiFailure | null;
  language: Language;
  retry: () => void;
}) {
  const t = messages[language];
  const invalid =
    error &&
    ["version_mismatch", "invalid_response", "unsafe_tile_url"].includes(
      error.code,
    );
  return (
    <section className="state-card error-card" role="alert">
      <span className="state-symbol" aria-hidden="true">
        !
      </span>
      <h2>{invalid ? t.versionError : t.unavailable}</h2>
      {error?.requestId && (
        <p>
          {t.requestId}: <code>{error.requestId}</code>
        </p>
      )}
      <button type="button" className="primary-button" onClick={retry}>
        {t.retry}
      </button>
    </section>
  );
}

export function LegendList({
  entries,
  language,
}: {
  entries: LegendEntry[];
  language: Language;
}) {
  return (
    <ul className="legend-list">
      {entries.map((entry) => (
        <li key={entry.class_id}>
          <span
            className="swatch"
            style={{ backgroundColor: entry.colour }}
            aria-hidden="true"
          />
          <span>
            {entry.class_id} · {className(entry.class_id, language)}
          </span>
          <span className="sr-only">
            {" "}
            {entry.lower_inclusive ? "[" : "("}
            {entry.lower_bound}, {entry.upper_bound}]
          </span>
        </li>
      ))}
    </ul>
  );
}

export function Statistics({
  summary,
  language,
}: {
  summary: Summary;
  language: Language;
}) {
  const t = messages[language];
  return (
    <section className="statistics" aria-label={t.statistics}>
      <h2>{summary.boundary?.name || t.domain}</h2>
      <p className="scope-label">
        {summary.scope === "administrative" ? t.administrative : t.domain}
      </p>
      <dl className="summary-values">
        <div>
          <dt>{t.area}</dt>
          <dd>{area(summary.valid_area_m2, language)}</dd>
        </div>
        <div>
          <dt>{t.highShare}</dt>
          <dd>{percent(summary.high_very_high_share, language)}</dd>
        </div>
      </dl>
      {summary.valid_cells === 0 && <p className="muted">{t.noCoverage}</p>}
      <div className="class-share-bar" aria-hidden="true">
        {summary.classes.map((entry) => (
          <span
            key={entry.class_id}
            style={{
              width: `${(entry.share_valid_area || 0) * 100}%`,
              backgroundColor: entry.colour,
            }}
          />
        ))}
      </div>
      <table className="area-table">
        <caption className="sr-only">{t.statistics}</caption>
        <tbody>
          {summary.classes.map((entry) => (
            <tr key={entry.class_id}>
              <th scope="row">
                <span
                  className="swatch"
                  style={{ backgroundColor: entry.colour }}
                  aria-hidden="true"
                />
                {className(entry.class_id, language)}
              </th>
              <td>{percent(entry.share_valid_area, language)}</td>
              <td>{area(entry.area_m2, language)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="scope-note">{t.scopeNote}</p>
    </section>
  );
}

export function Identity({
  version,
  language,
}: {
  version: Version;
  language: Language;
}) {
  const t = messages[language];
  return (
    <details className="identity">
      <summary>{t.versions}</summary>
      <dl>
        {(
          [
            ["run", "run_id"],
            ["model", "model_id"],
            ["split", "split_id"],
            ["grid", "grid_id"],
            ["gridHash", "grid_sha256"],
            ["classification", "classification_id"],
            ["kind", "data_kind"],
          ] as const
        ).map(([label, key]) => (
          <div key={key}>
            <dt>{t[label]}</dt>
            <dd>
              <code>{version[key]}</code>
            </dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

export function About({
  language,
  close,
}: {
  language: Language;
  close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const t = messages[language];
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);
  return (
    <dialog
      ref={dialog}
      className="about-dialog"
      onCancel={close}
      aria-labelledby="about-title"
    >
      <h2 id="about-title">{t.about}</h2>
      <p>{t.aboutText}</p>
      <p>{t.aboutDetail}</p>
      <p>{t.scoreNote}</p>
      <button type="button" className="primary-button" onClick={close}>
        {t.close}
      </button>
    </dialog>
  );
}
