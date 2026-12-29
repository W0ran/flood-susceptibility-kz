import { useEffect, useRef, useState } from "react";
import type { Location } from "./geocoder";
import L from "leaflet";
import { cityBounds } from "./config";
import type { CityId } from "./contracts";
import { messages, type Language } from "./i18n";
import type { Snapshot } from "./model";

export type TileState = "loading" | "ready" | "error";
type Props = {
  city: CityId;
  snapshot: Snapshot | null;
  language: Language;
  basemap: boolean;
  target?: Location;
  focus: boolean;
  onPoint: (lat: number, lon: number) => void;
  onTiles: (state: TileState) => void;
  selectedDistrict: number | null;
  onDistrict: (boundaryId: number) => void;
};

export default function MapView({
  city,
  snapshot,
  language,
  basemap,
  target,
  focus,
  onPoint,
  onTiles,
  selectedDistrict,
  onDistrict,
}: Props) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);

  const pointHandler = useRef(onPoint);
  const tileHandler = useRef(onTiles);
  const [basemapError, setBasemapError] = useState(false);
  const t = messages[language];
  useEffect(() => {
    pointHandler.current = onPoint;
  }, [onPoint]);
  useEffect(() => {
    tileHandler.current = onTiles;
  }, [onTiles]);

  useEffect(() => {
    if (!container.current) return;
    const instance = L.map(container.current, {
      zoomControl: false,
      zoomAnimation: false,
      fadeAnimation: false,
      minZoom: 0,
      maxZoom: 18,
      worldCopyJump: false,
    });
    map.current = instance;
    instance.attributionControl.setPrefix(false);
    const scale = L.control
      .scale({ position: "bottomleft", imperial: false })
      .addTo(instance);
    scale.getContainer()?.setAttribute("aria-hidden", "true");
    if (basemap) {
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        updateWhenIdle: true,
        keepBuffer: 1,
        attribution:
          '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors',
      })
        .on("tileerror", () => setBasemapError(true))
        .addTo(instance);
    }
    instance.on("click", (event: L.LeafletMouseEvent) => {
      pointHandler.current(event.latlng.lat, event.latlng.lng);
    });
    const observer = new ResizeObserver(() =>
      instance.invalidateSize({ animate: false }),
    );
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      instance.remove();
      map.current = null;
    };
  }, [basemap]);

  const metadata = snapshot?.tilejson || null;
  const template = snapshot?.tileUrl || null;
  const bbox = snapshot?.summary.version.bbox || cityBounds[city];
  const west = bbox[0],
    south = bbox[1],
    east = bbox[2],
    north = bbox[3];
  useEffect(() => {
    const instance = map.current;
    if (!instance) return;

    instance.setMinZoom(metadata?.minzoom ?? 0);
    instance.setMaxZoom(metadata?.maxzoom ?? 18);
    const bounds = L.latLngBounds([south, west], [north, east]);
    instance.fitBounds(bounds, { padding: [24, 24], animate: false });
    if (!metadata || !template) return;
    let failed = false;
    tileHandler.current("loading");
    const layer = L.tileLayer(template, {
      tileSize: 256,
      bounds,
      minZoom: metadata.minzoom,
      maxZoom: metadata.maxzoom,
      noWrap: true,
      opacity: 0.82,
      updateWhenIdle: true,
      keepBuffer: 1,
    });
    layer.on("loading", () => {
      failed = false;
      tileHandler.current("loading");
    });
    layer.on("tileerror", () => {
      failed = true;
      tileHandler.current("error");
    });
    layer.on("load", () => tileHandler.current(failed ? "error" : "ready"));
    layer.addTo(instance);
    return () => {
      layer.remove();
      layer.off();
    };
  }, [city, metadata, template, west, south, east, north]);

  useEffect(() => {
    const instance = map.current;
    if (!instance || !target || Math.abs(target.lat) > 85.05112878) return;
    const at = L.latLng(target.lat, target.lon);
    instance.invalidateSize({ animate: false });
    if (!focus && !instance.getBounds().contains(at))
      instance.panTo(at, { animate: false });
    if (focus)
      instance.setView(
        at,
        Math.min(instance.getMaxZoom(), Math.max(16, instance.getZoom())),
        { animate: false },
      );
    const dot = L.circleMarker(at, {
      className: "location-marker",
      radius: 8,
      color: "#fff",
      weight: 3,
      fillColor: "#172743",
      fillOpacity: 1,
      interactive: false,
      pane: "markerPane",
    }).addTo(instance);
    return () => {
      dot.remove();
    };
  }, [target, focus, metadata, basemap]);
  const boundaries = snapshot?.boundaries || null;
  useEffect(() => {
    const instance = map.current;
    if (!instance || !boundaries) return;
    const polygons = L.geoJSON(boundaries, {
      style: (feature) => ({
        color: feature?.id === selectedDistrict ? "#2563eb" : "#ffffff",
        weight: feature?.id === selectedDistrict ? 3 : 1.5,
        fillOpacity: 0,
        opacity: 0.95,
      }),
      onEachFeature: (feature, layer) => {
        const name = document.createElement("span");
        name.textContent = feature.properties.name;
        layer.bindTooltip(name, {
          permanent: true,
          direction: "center",
          className: "district-label",
          interactive: false,
        });
        const choose = () => onDistrict(Number(feature.id));
        layer.on("click", (event: L.LeafletMouseEvent) => {
          L.DomEvent.stopPropagation(event.originalEvent);
          choose();
          pointHandler.current(event.latlng.lat, event.latlng.lng);
        });
        layer.on("add", () => {
          if (!(layer instanceof L.Path)) return;
          const element = layer.getElement();
          if (!element) return;
          element.setAttribute("role", "button");
          element.setAttribute("tabindex", "0");
          element.setAttribute("aria-label", feature.properties.name);
          element.setAttribute(
            "aria-pressed",
            String(feature.id === selectedDistrict),
          );
          element.addEventListener("keydown", (event: Event) => {
            if (
              event instanceof KeyboardEvent &&
              ["Enter", " "].includes(event.key)
            ) {
              event.preventDefault();
              event.stopPropagation();
              choose();
            }
          });
        });
      },
    }).addTo(instance);
    return () => {
      polygons.remove();
    };
  }, [boundaries, selectedDistrict, onDistrict]);

  function fit(): void {
    map.current?.fitBounds(
      [
        [south, west],
        [north, east],
      ],
      { padding: [24, 24], animate: false },
    );
  }

  return (
    <>
      <div
        ref={container}
        className="leaflet-surface"
        role="region"
        aria-label={t.mapLabel}
        tabIndex={0}
      />
      <div className="map-layers" aria-label={t.layers}>
        <h2>{t.layers}</h2>
        <div className={template ? "layer-choice active" : "layer-choice"}>
          <span className="layer-radio" aria-hidden="true" />
          {t.layer}
        </div>
      </div>
      <div className="map-tools">
        <button
          type="button"
          onClick={() => map.current?.zoomIn()}
          aria-label={t.zoomIn}
        >
          +
        </button>
        <button
          type="button"
          onClick={() => map.current?.zoomOut()}
          aria-label={t.zoomOut}
        >
          −
        </button>
      </div>
      <button
        type="button"
        className="fit-map"
        aria-label={t.fit}
        onClick={fit}
      >
        ⌖
      </button>
      {basemapError && (
        <div className="map-notice basemap-notice" role="status">
          {t.basemapError}
        </div>
      )}
    </>
  );
}
