import { useEffect, useRef, useState } from "react";
import { cityNames, type Selection } from "./config";
import type { City, PointResult, Summary } from "./contracts";
import { featureLabel, labels, type PointState } from "./explanation";
import { messages, className, type Language } from "./i18n";
import "./explanation.css";

type Props = {
  point: PointState;
  language: Language;
  selection: Selection;
  summary?: Summary;
  apiBase: string;
  cities: City[];
  close: () => void;
  retry: () => void;
};

function Breakdown({
  value,
  language,
  classes,
}: {
  value: PointResult;
  language: Language;
  classes: Summary["classes"];
}) {
  const t = messages[language],
    l = labels[language];
  const [expanded, setExpanded] = useState<string | null>(null);
  const order = [...value.factors].sort((a, b) => b.importance - a.importance);
  const first = order[0]!;
  const number = (x: number, digits = 4) =>
    new Intl.NumberFormat(
      language,
      Math.abs(x) > 0 && Math.abs(x) < 10 ** -digits
        ? { notation: "scientific", maximumSignificantDigits: 3 }
        : { maximumFractionDigits: digits },
    ).format(x);
  const signed = (x: number) =>
    (x > 0 ? "+" : x < 0 ? "−" : "") + number(Math.abs(x), 6);
  const direction = (x: number) => (x > 0 ? l.up : x < 0 ? l.down : l.flat);
  const selected = classes[value.class_id - 1]!;
  const sum = value.factors.reduce((n, f) => n + f.shap, 0);
  const precise = (n: number) =>
    new Intl.NumberFormat(language, {
      maximumSignificantDigits: 17,
      useGrouping: false,
    }).format(n);
  return (
    <>
      <div className="shap-badges">
        <strong
          style={{
            background: selected.colour,
            color: contrast(selected.colour),
          }}
        >
          {className(value.class_id, language)}
        </strong>
        {value.version.data_kind === "synthetic_test" && <span>{l.test}</span>}
      </div>
      <div className="shap-score">
        <b>{number(value.score)}</b>
        <span>/ 1 · {t.pointScore}</span>
      </div>
      <div className="shap-scale" aria-hidden="true">
        {classes.map((c) => (
          <span
            key={c.class_id}
            style={{
              background: c.colour,
              flex: c.upper_bound - c.lower_bound,
            }}
          />
        ))}
        <i style={{ left: value.score * 100 + "%" }} />
      </div>
      <div className="shap-range">
        <span>0</span>
        <span>1</span>
      </div>
      <p>{t.scoreNote}</p>
      <div className="shap-baseline">
        {l.base}
        <b>{number(value.base_value, 6)}</b>
      </div>
      <h3>{l.factors} · SHAP</h3>
      <div className="shap-key">
        <span>+ {l.up}</span>
        <span>− {l.down}</span>
      </div>
      <div className="shap-columns">
        <span>{l.change}</span>
        <span>{l.share}</span>
      </div>
      <ol className="shap-list">
        {order.map((f) => (
          <li
            key={f.name}
            data-feature={f.name}
            data-direction={Math.sign(f.shap)}
          >
            <button
              type="button"
              className="shap-name"
              aria-expanded={expanded === f.name}
              onClick={() => setExpanded(expanded === f.name ? null : f.name)}
            >
              <b title={f.name}>{featureLabel(f.name, language)}</b>
              <span className="shap-delta">{signed(f.shap)}</span>
              <span className="shap-share">
                {first.importance ? number(f.share_percent, 1) + "%" : "—"}
              </span>
            </button>
            <div className="shap-track" aria-hidden="true">
              <div style={{ width: f.share_percent + "%" }} />
            </div>
            {f.value != null && (
              <small>
                {l.source} · {number(f.value, 6)}{" "}
                {f.value_unit === "test_unit" ? l.test_unit : f.value_unit}
              </small>
            )}
            {expanded === f.name && (
              <div className="shap-factor-info">
                <code>{f.name}</code>
                <div>
                  {direction(f.shap)} · {t.pointScore} {signed(f.shap)}
                </div>
                {first.importance > 0 && (
                  <div>
                    {l.share} · {number(f.share_percent, 3)}%
                  </div>
                )}
                {f.value == null && (
                  <div>
                    {l.source} · {t.unavailableValue}
                  </div>
                )}
              </div>
            )}
          </li>
        ))}
      </ol>
      <div className="shap-note">
        {first.importance ? (
          <>
            <b>
              {l.biggest} · {featureLabel(first.name, language)}
            </b>{" "}
            · {direction(first.shap)} ({signed(first.shap)}). {l.rule}{" "}
          </>
        ) : (
          l.zero + " "
        )}
        {l.explain}
      </div>
      <div className="shap-total">
        {l.sum}
        <b>{signed(sum)}</b>
      </div>
      <details>
        <summary>{l.details}</summary>
        <div className="shap-equation">
          {precise(value.base_value)} + ({precise(sum)}) ≈{" "}
          {precise(value.score)}
        </div>
        <label className="shap-palette">
          <input type="checkbox" />
          {l.palette}
        </label>
        <div>
          {l.cell} · {value.row}, {value.column}
        </div>
        <div>
          {l.error} · {number(value.additivity_error, 8)}
        </div>
        <div>
          {l.limit} · {number(value.additivity_tolerance, 8)}
        </div>
        <code>
          {value.version.run_id} · {value.version.output_space}
        </code>
        {value.factors.map((f) => (
          <div key={f.name}>
            <code>{f.name}</code> {precise(f.shap)}
          </div>
        ))}
      </details>
    </>
  );
}

function contrast(hex: string) {
  const [r, g, b] = [1, 3, 5]
    .map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b! > 0.179 ? "#000" : "#fff";
}

function Actions({
  value,
  language,
  apiBase,
  cities,
}: Pick<Props, "language" | "apiBase" | "cities"> & { value: PointResult }) {
  const { version: v } = value;
  const [open, setOpen] = useState(false);
  const l = labels[language];
  const choices = cities
    .filter((c) => c.id !== v.city)
    .flatMap((c) => c.results.filter((r) => c.shap_run_ids?.includes(r.run_id)))
    .filter(
      (r) =>
        r.data_kind === v.data_kind &&
        r.model_id === v.model_id &&
        r.split_id === v.split_id &&
        r.classification_id === v.classification_id &&
        r.output_space === v.output_space,
    );
  const query = new URLSearchParams({
    data_kind: v.data_kind,
    run_id: v.run_id,
    format: "geotiff",
    layer: "classes",
  });
  return (
    <div className="shap-actions">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        {messages[language].compare}
      </button>
      {open && (
        <div role="status">
          {choices.length ? (
            <>
              {l.check}
              {choices.map((other) => (
                <a
                  key={other.city + ":" + other.run_id}
                  href={
                    apiBase +
                    "/api/v1/compare?" +
                    new URLSearchParams({
                      data_kind: v.data_kind,
                      cities: v.city + "," + other.city,
                      runs: v.run_id + "," + other.run_id,
                    })
                  }
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {cityNames[other.city][language]} · {other.run_id}
                </a>
              ))}
            </>
          ) : (
            l.noMatch
          )}
        </div>
      )}
      <a
        title={l.scope}
        href={apiBase + "/api/v1/export/" + v.city + "?" + query}
        download
      >
        {l.exportMap}
      </a>
    </div>
  );
}

export function ExplanationPanel({
  point,
  language,
  selection,
  summary,
  apiBase,
  cities,
  close,
  retry,
}: Props) {
  const { target, status, value, reason } = point;
  const t = messages[language],
    l = labels[language];
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    if (panel.current) panel.current.scrollTop = 0;
  }, [target]);
  useEffect(() => {
    function escape(event: KeyboardEvent) {
      if (
        event.key === "Escape" &&
        !event.defaultPrevented &&
        !document.querySelector("dialog[open]")
      )
        close();
    }
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [close]);
  const district =
    value?.boundary_status === "inside"
      ? value.boundaries.find((b) => b.boundary_kind === "district")
      : null;
  return (
    <aside
      ref={panel}
      className="point-card"
      aria-label={t.point}
      data-status={status}
      tabIndex={0}
    >
      <div className="shap-title">
        <h2>{l.why}</h2>
        <button
          className="close-point"
          type="button"
          aria-label={t.close}
          onClick={close}
        >
          ×
        </button>
      </div>
      <div className="location-detail">
        <div>
          {target.address || t.point} · {cityNames[selection.city][language]}
          {district ? " · " + district.name : ""}
        </div>
        <span>
          {target.lat.toFixed(6)}, {target.lon.toFixed(6)}
        </span>
      </div>
      {Math.abs(target.lat) > 85.05112878 && <p>{t.polar}</p>}
      <div aria-live="polite" aria-atomic="true" className="shap-message">
        {status === "loading" ? (
          <p role="status">
            <span className="spinner" />
            {t.pointLoading}
          </p>
        ) : value ? (
          <span className="shap-sr">
            {t.pointClass} {className(value.class_id, language)} ·{" "}
            {t.pointScore} {value.score}
          </span>
        ) : (
          <p role="status">
            {status === "empty"
              ? selection.kind === "real"
                ? t.noResults
                : t.noTestResults
              : status === "missing"
                ? t.pointUnavailable
                : t.explainFailed}{" "}
            {reason && l[reason]}
          </p>
        )}
      </div>
      {status === "error" && (
        <button type="button" className="shap-retry" onClick={retry}>
          {t.retry}
        </button>
      )}
      {value && summary && (
        <Breakdown
          key={value.version.run_id + "-" + value.row + "-" + value.column}
          value={value}
          language={language}
          classes={summary.classes}
        />
      )}
      {value && (
        <Actions
          key={value.version.run_id}
          value={value}
          language={language}
          apiBase={apiBase}
          cities={cities}
        />
      )}
    </aside>
  );
}
