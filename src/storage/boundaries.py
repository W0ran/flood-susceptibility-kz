"""Explicit, versioned administrative boundary ingestion (never inferred from a bbox)."""

import json

from shapely import normalize, to_wkb
from shapely.geometry import mapping, shape
from src.storage.artifacts import CITIES, digest
from src.storage.queries import require_kind


def validate_boundary(feature):
    properties = feature["properties"]
    require_kind(properties["data_kind"])
    if properties["city_id"] not in CITIES:
        raise ValueError("Unknown city")
    if properties["boundary_role"] != "administrative" or properties["boundary_kind"] not in {
        "city",
        "district",
    }:
        raise ValueError("Only declared administrative boundaries can be registered")
    for key in ("admin_code", "name", "version", "source_uri", "license"):
        if not isinstance(properties[key], str) or not properties[key].strip():
            raise ValueError(f"Administrative provenance required: {key}")
    digest(properties["source_sha256"])
    geometry = shape(feature["geometry"])
    if (
        geometry.geom_type not in {"Polygon", "MultiPolygon"}
        or geometry.is_empty
        or not geometry.is_valid
    ):
        raise ValueError("Valid non-empty administrative polygon required")
    west, south, east, north = geometry.bounds
    if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
        raise ValueError("Boundary coordinates must be EPSG:4326")
    import hashlib

    checksum = hashlib.sha256(to_wkb(normalize(geometry), byte_order=1)).hexdigest()
    return properties, mapping(geometry), checksum


def ingest_boundaries(connection, collection):
    if collection.get("type") != "FeatureCollection" or collection.get("crs") != "EPSG:4326":
        raise ValueError("FeatureCollection must explicitly declare crs: EPSG:4326")
    checked = [validate_boundary(f) for f in collection["features"]]
    keys = [
        tuple(p[k] for k in ("city_id", "data_kind", "boundary_kind", "admin_code", "version"))
        for p, _, _ in checked
    ]
    if len(set(keys)) != len(keys) or not checked:
        raise ValueError("Supply unique nonempty administrative records")
    ids = []
    with connection.transaction():
        connection.execute("SELECT pg_advisory_xact_lock(240025)")
        for properties, geometry, checksum in checked:
            fields = ["city_id", "data_kind", "boundary_kind", "admin_code", "version"]
            identity = tuple(properties[k] for k in fields)
            existing = connection.execute(
                """SELECT * FROM flood.boundaries WHERE city_id=%s AND data_kind=%s
                AND boundary_kind=%s AND admin_code=%s AND version=%s""",
                identity,
            ).fetchone()
            if existing:
                if checksum != existing["geometry_sha256"] or any(
                    properties[k] != existing[k]
                    for k in ("name", "source_uri", "source_sha256", "license")
                ):
                    raise ValueError("Boundary version conflict; supply a new version")
                ids.append(existing["boundary_id"])
                continue
            row = connection.execute(
                """INSERT INTO flood.boundaries
                (city_id,data_kind,boundary_kind,admin_code,version,name,source_uri,
                 source_sha256,license,geometry_sha256,geom)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                        ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s),4326))) RETURNING boundary_id""",
                (
                    *identity,
                    properties["name"],
                    properties["source_uri"],
                    properties["source_sha256"],
                    properties["license"],
                    checksum,
                    json.dumps(geometry),
                ),
            ).fetchone()
            ids.append(row["boundary_id"])
    return ids


def boundary_zones(connection, city_id, data_kind, version, crs):
    if version is None:
        return [], []
    rows = connection.execute(
        """SELECT boundary_id,geometry_sha256,version,admin_code,boundary_kind,
        ST_AsGeoJSON(geom) AS geometry FROM flood.boundaries
        WHERE city_id=%s AND data_kind=%s AND version=%s ORDER BY boundary_id""",
        (city_id, data_kind, version),
    ).fetchall()
    if not rows:
        raise ValueError("Requested administrative boundary version is missing")
    from pyproj import Transformer
    from shapely.ops import transform

    transformer = Transformer.from_crs(4326, crs, always_xy=True)
    zones, identities = [], []
    for row in rows:
        zones.append(
            {
                "zone_id": str(row["boundary_id"]),
                "city_id": city_id,
                "kind": row["boundary_kind"],
                "geometry": mapping(
                    transform(transformer.transform, shape(json.loads(row["geometry"])))
                ),
            }
        )
        identities.append({k: row[k] for k in ("boundary_id", "geometry_sha256", "version")})
    return zones, identities
