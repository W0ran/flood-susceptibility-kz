import { useEffect, useRef, useState } from "react";
import type { CityId } from "./contracts";
import { cityNames } from "./config";
import { coordinates, geocode, type Location } from "./geocoder";
import { messages, percent, type Language } from "./i18n";
import type { DistrictResult } from "./model";

type Props = {
  city: CityId;
  language: Language;
  districts: DistrictResult[];
  onDistrict: (id: number) => void;
  locate: (location: Location) => void;
  clear: () => void;
  disabled: boolean;
};

type State =
  | "idle"
  | "searching"
  | "notFound"
  | "invalidPoint"
  | "searchFailed"
  | "choices";

export function Search({
  city,
  language,
  districts,
  onDistrict,
  locate,
  clear,
  disabled,
}: Props) {
  const t = messages[language];
  const [input, setInput] = useState("");
  const [open, setOpen] = useState(false);
  const [state, setState] = useState<State>("idle");
  const [choices, setChoices] = useState<Location[]>([]);
  const request = useRef<AbortController | null>(null);
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => () => request.current?.abort(), []);
  function reset() {
    request.current?.abort();
    setState("idle");
    setChoices([]);
  }
  function select(item: Location) {
    reset();
    setOpen(false);
    if (item.address) setInput(item.address);
    field.current?.blur();
    locate(item);
  }
  async function submit() {
    reset();
    clear();
    setOpen(true);
    const parsed = coordinates(input);
    if (parsed === "invalid") {
      setState("invalidPoint");
      return;
    }
    if (parsed) {
      select(parsed);
      return;
    }
    const controller = new AbortController();
    request.current = controller;
    setState("searching");
    const timer = setTimeout(() => {
      controller.abort();
      setState("searchFailed");
    }, 8000);
    controller.signal.addEventListener("abort", () => clearTimeout(timer), {
      once: true,
    });
    try {
      const found = await geocode(city, input, controller.signal);
      if (controller.signal.aborted) return;
      if (found.length === 1) {
        select(found[0]!);
        return;
      }
      setChoices(found);
      setState(found.length ? "choices" : "notFound");
    } catch {
      if (!controller.signal.aborted) setState("searchFailed");
    } finally {
      clearTimeout(timer);
    }
  }
  const failed =
    state === "invalidPoint" ||
    state === "notFound" ||
    state === "searchFailed";
  return (
    <div
      className="address-search"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) {
          setOpen(false);
          if (state === "searching") reset();
        }
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          reset();
          field.current?.focus();
          setOpen(false);
        }
      }}
    >
      <form
        role="search"
        className={failed ? "search-box failed" : "search-box"}
        onSubmit={(event) => {
          event.preventDefault();
          if (!disabled) void submit();
        }}
      >
        <button
          type="submit"
          aria-label={t.search}
          title={t.search}
          disabled={disabled}
        >
          <svg
            width="19"
            height="19"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            aria-hidden="true"
          >
            <circle cx="10" cy="10" r="6.5" />
            <path d="M15 15l6 6" />
          </svg>
        </button>
        <input
          ref={field}
          type="text"
          maxLength={140}
          autoComplete="off"
          spellCheck={false}
          aria-label={t.placeholder}
          placeholder={t.placeholder}
          title={input || t.hint}
          aria-invalid={failed}
          disabled={disabled}
          value={input}
          onFocus={() => setOpen(true)}
          onClick={() => setOpen(true)}
          onChange={(event) => {
            reset();
            setInput(event.target.value);
            setOpen(true);
          }}
        />
        {input && (
          <button
            type="button"
            aria-label={t.clear}
            onClick={() => {
              reset();
              clear();
              setInput("");
              field.current?.focus();
            }}
          >
            ×
          </button>
        )}
      </form>
      <div className="search-credit">
        <a
          href="https://www.openstreetmap.org/copyright"
          target="_blank"
          rel="noreferrer"
        >
          © OpenStreetMap
        </a>{" "}
        ·{" "}
        <a
          href="/licenses/CDLA-Permissive-2.0.txt"
          target="_blank"
          rel="noreferrer"
        >
          Overture Maps / Meta
        </a>
      </div>
      {open && (
        <div
          className="search-popup"
          aria-live="polite"
          onMouseDown={(event) => event.preventDefault()}
        >
          {state === "idle" && (
            <>
              <p>{t.hint}</p>
              {districts.length > 0 && (
                <>
                  <h2>
                    {t.areas} · {cityNames[city][language]}
                  </h2>
                  {districts.map(({ boundary, summary }) => (
                    <button
                      key={boundary.boundary_id}
                      type="button"
                      onClick={() => {
                        setOpen(false);
                        setInput("");
                        onDistrict(boundary.boundary_id);
                      }}
                    >
                      <span>{boundary.name}</span>
                      <small>
                        {percent(summary?.high_very_high_share, language)}
                      </small>
                    </button>
                  ))}
                </>
              )}
            </>
          )}
          {state === "searching" && <p role="status">{t.searching}</p>}
          {state === "choices" && (
            <>
              <h2>
                {t.addresses} · {cityNames[city][language]}
              </h2>
              {choices.map((item) => (
                <button
                  type="button"
                  key={item.id}
                  className="address-choice"
                  onClick={() => select(item)}
                >
                  <span>{item.address}</span>
                  <small>
                    {item.lat.toFixed(5)}, {item.lon.toFixed(5)}
                  </small>
                </button>
              ))}
              {choices.length === 10 && <p>{t.refine}</p>}
            </>
          )}
          {failed && (
            <div role="alert">
              <strong>
                <span aria-hidden="true">!</span>
                {t[state]}
              </strong>
              {state === "notFound" && (
                <>
                  <p>{t.checkAddress}</p>
                  {districts.length > 0 && (
                    <button
                      type="button"
                      className="search-action"
                      onClick={() => {
                        reset();
                        setInput("");
                        field.current?.focus();
                      }}
                    >
                      {t.chooseDistrict}
                    </button>
                  )}
                </>
              )}
              {state === "searchFailed" && (
                <button
                  type="button"
                  className="search-action"
                  onClick={() => void submit()}
                >
                  {t.retry}
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
