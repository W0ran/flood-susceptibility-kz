"""Command line entry point.

    python -m pipeline info --city petropavl
    python -m pipeline aoi --city all
    python -m pipeline download --city petropavl --source worldcover

Each step lives in its own module and is imported only when it runs, so a step
that is not written yet does not break the others.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

from pipeline.config import ConfigError, Settings, load_settings
from pipeline.grid import grid_for_bbox, utm_epsg

# step name -> (module, function, Taiga task that implements it)
STEPS: dict[str, tuple[str, str, str]] = {
    "aoi": ("pipeline.aoi", "run", "TG-51"),
    "download": ("pipeline.download", "run", "TG-18"),
    "align": ("pipeline.align", "run", "TG-18"),
    "catalog": ("pipeline.catalog", "run", "TG-53"),
    "factors": ("pipeline.factors", "run", "TG-19"),
    "inventory": ("pipeline.inventory", "run", "TG-20"),
    "dataset": ("pipeline.dataset", "run", "TG-54"),
}


def info(settings: Settings, city_id: str, **_) -> None:
    city = settings.city(city_id)
    epsg = utm_epsg(*city.center)
    grid = grid_for_bbox(city.urban_bbox, settings.resolution_m, epsg)
    print(f"{city.id}: {city.name['en']} ({city.region}), rivers: {', '.join(city.rivers)}")
    print(
        f"  UTM: EPSG:{epsg}; urban grid {grid.width} x {grid.height} cells of "
        f"{settings.resolution_m:g} m"
    )
    print(f"  flood window: {city.flood_window[0]} .. {city.flood_window[1]}")


def load_step(name: str):
    module_name, func_name, task = STEPS[name]
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name == module_name:
            raise SystemExit(f"Step '{name}' is not implemented yet ({task}).") from exc
        raise
    return getattr(module, func_name)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pipeline",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("step", choices=["info", *STEPS])
    parser.add_argument("--city", required=True, help="city id or alias, or 'all'")
    parser.add_argument("--source", action="append", help="download only this source (repeatable)")
    parser.add_argument("--force", action="store_true", help="redo work even if outputs exist")
    parser.add_argument("--project", help="Earth Engine Cloud project for inventory")
    parser.add_argument("--run-id", help="new versioned inventory output directory")
    parser.add_argument(
        "--inventory-config",
        type=Path,
        help="inventory parameter YAML (default config/inventory.yaml)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings()
        city_ids = (
            list(settings.cities) if args.city.lower() == "all" else [settings.city(args.city).id]
        )
    except ConfigError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        return 2

    func = info if args.step == "info" else load_step(args.step)
    for city_id in city_ids:
        kwargs = {"sources": args.source, "force": args.force}
        if args.step == "inventory":
            if args.city.lower() == "all":
                raise SystemExit("Inventory requires one explicitly approved city per invocation")
            kwargs.update(
                project=args.project, run_id=args.run_id, options_path=args.inventory_config
            )
        func(settings, city_id, **kwargs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
