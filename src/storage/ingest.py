"""Atomic, append-only registration of completed TG-22 maps and optional SHAP."""

from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

import rasterio
from psycopg import sql
from psycopg.types.json import Jsonb
from src.model.shap_explainability import aggregate_zones, sha256
from src.storage.artifacts import (
    bundle_identity,
    read_json,
    snapshot,
    validate_maps,
    validate_shap,
    validate_training,
)
from src.storage.boundaries import boundary_zones
from src.storage.zonal import store_classes


def immutable(connection, table, identity, values):
    predicate = sql.SQL(" AND ").join(
        sql.SQL("{}=%s").format(sql.Identifier(key)) for key in identity
    )
    saved = connection.execute(
        sql.SQL("SELECT * FROM flood.{} WHERE {}").format(sql.Identifier(table), predicate),
        tuple(identity.values()),
    ).fetchone()
    if saved:
        if any(saved[key] != value for key, value in values.items()):
            raise ValueError(f"Immutable {table} identity conflict")
        return
    fields = {**identity, **values}
    connection.execute(
        sql.SQL("INSERT INTO flood.{} ({}) VALUES ({})").format(
            sql.Identifier(table),
            sql.SQL(",").join(map(sql.Identifier, fields)),
            sql.SQL(",").join(sql.Placeholder() for _ in fields),
        ),
        tuple(Jsonb(v) if isinstance(v, (dict, list)) else v for v in fields.values()),
    )


def asset_uri(original, name, base_uri):
    if base_uri is None:
        return (Path(original).resolve() / name).as_uri()
    parsed = urlsplit(base_uri)
    if (
        parsed.scheme not in {"https", "s3", "file"}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or (parsed.scheme != "file" and not parsed.netloc)
    ):
        raise ValueError("Asset base URI must be a credential-free https/s3/file URI")
    return base_uri.rstrip("/") + "/" + name


def _assets(connection, run_pk, bundle, directory, original, base_uri):
    files = read_json(directory / "manifest.json")["files"]
    for name, checksum in files.items():
        path = directory / name
        unit, role, raster = "not_applicable", "provenance", None
        if path.suffix == ".tif":
            role = (
                "shap_contribution"
                if name.startswith("shap_")
                else "shap_base"
                if name == "base.tif"
                else "rf_sampling_score"
                if name == "rf_score.tif"
                else "susceptibility_classes"
                if name == "classes.tif"
                else "validity_mask"
            )
            with rasterio.open(path) as source:
                unit = (
                    "eligibility" if name == "valid.tif" else source.tags().get("units", "unknown")
                )
                raster = {
                    "crs": source.crs.to_string(),
                    "transform": list(source.transform)[:6],
                    "shape": list(source.shape),
                    "dtype": source.dtypes[0],
                    "nodata": source.nodata,
                    "tags": source.tags(),
                    "image_structure": source.tags(ns="IMAGE_STRUCTURE"),
                }
        connection.execute(
            """INSERT INTO flood.assets
            (run_pk,bundle,filename,uri,sha256,size_bytes,role,unit,raster_metadata)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                run_pk,
                bundle,
                name,
                asset_uri(original, name, base_uri),
                checksum,
                path.stat().st_size,
                role,
                unit,
                Jsonb(raster) if raster else None,
            ),
        )
    for name in ("manifest.json", "COMPLETE.json"):
        path = directory / name
        connection.execute(
            """INSERT INTO flood.assets
            (run_pk,bundle,filename,uri,sha256,size_bytes,role,unit)
            VALUES (%s,%s,%s,%s,%s,%s,'completion','not_applicable')""",
            (
                run_pk,
                bundle,
                name,
                asset_uri(original, name, base_uri),
                sha256(path),
                path.stat().st_size,
            ),
        )


def _summary(connection, run_pk, metadata, row, boundary_id):
    summary_id = connection.execute(
        """INSERT INTO flood.shap_summaries
        (run_pk,city_id,data_kind,boundary_id,scope,output_space,domain_cells,valid_cells,
         valid_area_m2,mean_base,mean_score,provenance)
        VALUES (%s,%s,%s,%s,%s,'class_1_rf_score',%s,%s,%s,%s,%s,%s) RETURNING summary_id""",
        (
            run_pk,
            metadata["city_id"],
            metadata["experiment"]["data_kind"],
            boundary_id,
            "analysis_domain" if boundary_id is None else "administrative",
            row["domain_cells"],
            row["valid_cells"],
            row["valid_area_m2"],
            row["mean_base_value"],
            row["mean_rf_score"],
            Jsonb(row["provenance"]),
        ),
    ).fetchone()["summary_id"]
    for feature in row["features"]:
        connection.execute(
            """INSERT INTO flood.shap_contributions
            (summary_id,feature_id,signed_mean,mean_absolute,unit)
            VALUES (%s,%s,%s,%s,'class_1_rf_score')""",
            (
                summary_id,
                feature["feature_id"],
                feature["signed_shap_contribution"],
                feature["importance"],
            ),
        )


def ingest(
    connection,
    maps_directory,
    expected_grid,
    *,
    training_directory,
    shap_directory=None,
    boundary_version=None,
    maps_base_uri=None,
    shap_base_uri=None,
    training_base_uri=None,
):
    """Return a stable run_pk; conflicting reuse of an external run_id is an error.

    References point to caller-managed immutable storage, not temporary snapshots.
    The caller must retain the bundles and enforce their recorded content hashes.
    """
    with ExitStack() as stack:
        maps_path = stack.enter_context(snapshot(maps_directory))
        metadata, classification, legend, geometry = validate_maps(maps_path, expected_grid)
        training_path = stack.enter_context(snapshot(training_directory, opaque_model=True))
        training_metadata = validate_training(training_path, metadata)
        training_hash = sha256(training_path / "manifest.json")
        shap_path, shap_metadata, domain_summary = None, None, None
        if shap_directory is not None:
            shap_path = stack.enter_context(snapshot(shap_directory))
            shap_metadata, domain_summary = validate_shap(
                shap_path, maps_path, metadata, expected_grid
            )
        data_kind = metadata["experiment"]["data_kind"]
        city_id = metadata["city_id"]
        manifest_hash = sha256(maps_path / "manifest.json")
        shap_hash = sha256(shap_path / "manifest.json") if shap_path else None
        with connection.transaction():
            connection.execute("SELECT pg_advisory_xact_lock(240025)")
            zones, boundary_ids = boundary_zones(
                connection, city_id, data_kind, boundary_version, metadata["grid"]["crs"]
            )
            identity = bundle_identity(manifest_hash, shap_hash, training_hash, boundary_ids)
            existing = connection.execute(
                "SELECT run_pk,bundle_sha256 FROM flood.runs "
                "WHERE data_kind=%s AND city_id=%s AND run_id=%s",
                (data_kind, city_id, metadata["run_id"]),
            ).fetchone()
            if existing:
                if existing["bundle_sha256"] != identity:
                    raise ValueError("Run version conflict; preserve history with a new run_id")
                return {"run_pk": existing["run_pk"], "inserted": False}
            immutable(
                connection,
                "models",
                {
                    "data_kind": data_kind,
                    "model_id": metadata["model_id"],
                    "split_id": metadata["split_id"],
                },
                {
                    "method": "random_forest",
                    "output_space": metadata["output_space"],
                    "feature_schema": metadata["feature_schema"],
                },
            )
            immutable(
                connection,
                "classifications",
                {
                    "data_kind": data_kind,
                    "classification_id": metadata["classification_id"],
                },
                {"definition": classification},
            )
            grid_identity = {
                "data_kind": data_kind,
                "city_id": city_id,
                "grid_id": metadata["grid_id"],
            }
            definition = {k: metadata["grid"][k] for k in ("crs", "transform", "shape")}
            stored = connection.execute(
                "SELECT grid_sha256,definition FROM flood.grids "
                "WHERE data_kind=%s AND city_id=%s AND grid_id=%s",
                tuple(grid_identity.values()),
            ).fetchone()
            if stored and (
                stored["grid_sha256"] != metadata["grid_sha256"]
                or stored["definition"] != definition
            ):
                raise ValueError("Grid registry identity conflict; declare a new grid_id")
            if not stored:
                connection.execute(
                    """INSERT INTO flood.grids
                    (data_kind,city_id,grid_id,grid_sha256,definition,footprint)
                    VALUES (%s,%s,%s,%s,%s,ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s),4326)))""",
                    (
                        *grid_identity.values(),
                        metadata["grid_sha256"],
                        Jsonb(definition),
                        Jsonb(geometry),
                    ),
                )
            coverage = metadata["coverage"]
            run_pk = connection.execute(
                """INSERT INTO flood.runs
                (data_kind,city_id,run_id,model_id,split_id,classification_id,grid_id,
                 grid_sha256,output_space,bundle_sha256,manifest_sha256,shap_manifest_sha256,
                 training_manifest_sha256,
                 metadata,input_versions,domain_cells,valid_cells,pixel_area_m2)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING run_pk""",
                (
                    data_kind,
                    city_id,
                    metadata["run_id"],
                    metadata["model_id"],
                    metadata["split_id"],
                    metadata["classification_id"],
                    metadata["grid_id"],
                    metadata["grid_sha256"],
                    metadata["output_space"],
                    identity,
                    manifest_hash,
                    shap_hash,
                    training_hash,
                    Jsonb({"maps": metadata, "shap": shap_metadata, "training": training_metadata}),
                    Jsonb(
                        {
                            "maps": metadata["input_provenance"],
                            "shap_factors": shap_metadata["source_files"] if shap_metadata else [],
                            "shap_mask": shap_metadata["eligible_mask"] if shap_metadata else None,
                            "boundaries": boundary_ids,
                            "training_sources": training_metadata["source_files"],
                            "training_versions": training_metadata["versions"],
                        }
                    ),
                    coverage["domain_cells"],
                    coverage["valid_cells"],
                    metadata["grid"]["pixel_area_m2"],
                ),
            ).fetchone()["run_pk"]
            for row in legend:
                connection.execute(
                    """INSERT INTO flood.class_statistics
                    (run_pk,class_id,name,lower_bound,upper_bound,lower_inclusive,
                     upper_inclusive,colour,pixel_count,area_m2,share_valid_area)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        run_pk,
                        row["class_id"],
                        row["name"],
                        row["lower_bound"],
                        row["upper_bound"],
                        row["lower_inclusive"],
                        row["upper_inclusive"],
                        row["colour"],
                        row["pixel_count"],
                        row["area_m2"],
                        row["valid_fraction"] or 0,
                    ),
                )
            _assets(connection, run_pk, "maps", maps_path, maps_directory, maps_base_uri)
            _assets(
                connection, run_pk, "training", training_path, training_directory, training_base_uri
            )
            if zones:
                store_classes(
                    connection, run_pk, city_id, data_kind, maps_path, zones, boundary_ids
                )
            if shap_path:
                _assets(connection, run_pk, "shap", shap_path, shap_directory, shap_base_uri)
                _summary(connection, run_pk, metadata, domain_summary, None)
                if zones:
                    summaries = aggregate_zones(
                        shap_path, zones, metadata["grid"]["crs"], city_id=city_id
                    )
                    for row, boundary in zip(summaries, boundary_ids, strict=True):
                        _summary(connection, run_pk, metadata, row, boundary["boundary_id"])
        return {"run_pk": run_pk, "inserted": True}
