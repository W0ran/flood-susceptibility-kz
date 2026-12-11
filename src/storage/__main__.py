"""python -m src.storage: migrate, ingest, boundaries, locate, results, shap, benchmark."""

import argparse
import json
import sys

import psycopg
from src.storage.database import connect, migrate


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate")
    load = commands.add_parser("ingest")
    load.add_argument("maps")
    load.add_argument("--expected-grid", required=True)
    load.add_argument(
        "--training", required=True, help="Completed RF bundle; hashed, never unpickled"
    )
    load.add_argument("--shap")
    load.add_argument("--boundary-version")
    load.add_argument("--maps-base-uri")
    load.add_argument("--shap-base-uri")
    load.add_argument("--training-base-uri")
    boundaries = commands.add_parser("boundaries")
    boundaries.add_argument("geojson")
    locate = commands.add_parser("locate")
    locate.add_argument("longitude", type=float)
    locate.add_argument("latitude", type=float)
    locate.add_argument("--boundary-version", required=True)
    result = commands.add_parser("results")
    result.add_argument("city_id")
    result.add_argument("--run-id")
    shap = commands.add_parser("shap")
    shap.add_argument("run_pk", type=int)
    shap.add_argument("--boundary-id", type=int)
    boundary_result = commands.add_parser("boundary-results")
    boundary_result.add_argument("run_pk", type=int)
    boundary_result.add_argument("boundary_id", type=int)
    for cmd in (locate, result, shap, boundary_result):
        cmd.add_argument("--data-kind", choices=["real", "synthetic_test"], default="real")
    bench = commands.add_parser("benchmark")
    bench.add_argument("--districts", type=int, default=10000)
    bench.add_argument("--queries", type=int, default=1000)
    args = parser.parse_args(argv)
    try:
        with connect() as connection:
            if args.command == "migrate":
                output = {"applied": migrate(connection)}
            elif args.command == "ingest":
                from src.storage.artifacts import read_json
                from src.storage.ingest import ingest

                output = ingest(
                    connection,
                    args.maps,
                    read_json(args.expected_grid),
                    training_directory=args.training,
                    shap_directory=args.shap,
                    boundary_version=args.boundary_version,
                    maps_base_uri=args.maps_base_uri,
                    shap_base_uri=args.shap_base_uri,
                    training_base_uri=args.training_base_uri,
                )
            elif args.command == "boundaries":
                from src.storage.artifacts import read_json
                from src.storage.boundaries import ingest_boundaries

                output = {"boundary_ids": ingest_boundaries(connection, read_json(args.geojson))}
            elif args.command == "locate":
                from src.storage.queries import locate

                output = locate(
                    connection,
                    args.longitude,
                    args.latitude,
                    boundary_version=args.boundary_version,
                    data_kind=args.data_kind,
                )
            elif args.command == "results":
                from src.storage.queries import results

                output = results(
                    connection, args.city_id, data_kind=args.data_kind, run_id=args.run_id
                )
            elif args.command == "shap":
                from src.storage.queries import shap_statistics

                output = shap_statistics(
                    connection, args.run_pk, data_kind=args.data_kind, boundary_id=args.boundary_id
                )
            elif args.command == "boundary-results":
                from src.storage.queries import boundary_results

                output = boundary_results(
                    connection, args.run_pk, args.boundary_id, data_kind=args.data_kind
                )
            else:
                from src.storage.benchmark import benchmark

                output = benchmark(connection, districts=args.districts, queries=args.queries)
        print(json.dumps(output, ensure_ascii=False, default=str, allow_nan=False, indent=2))
    except (ValueError, KeyError, TypeError, OSError, psycopg.Error) as error:
        # Connection errors can contain credentials; never print the DSN or driver message.
        print(
            f"TG-24 {args.command} failed ({type(error).__name__}); "
            "check input contract and database configuration",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
