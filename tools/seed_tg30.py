import json
import os
import runpy
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Transformer
from src.storage.database import connect
from src.storage.ingest import ingest

ROOT = Path("/artifacts")


class DemoDirectory:
    def mktemp(self, name):
        folder = Path(tempfile.mkdtemp(prefix=name, dir=ROOT))
        os.chown(folder, 10001, -1)
        return folder


def main():
    with connect() as conn:
        if conn.info.dbname != "flood30_demo" or conn.info.host != "db":
            raise RuntimeError("Dedicated TG-30 synthetic database required")
        conn.execute("SELECT pg_advisory_xact_lock(300030)")
        existing = conn.execute("SELECT data_kind, run_id FROM flood.runs").fetchall()
        if existing:
            if existing != [{"data_kind": "synthetic_test", "run_id": "synthetic-maps-v1"}]:
                raise RuntimeError("Unexpected demo catalogue")
            if not (ROOT / "point.json").is_file():
                raise RuntimeError("Demo artifacts are missing")
            return
        fixture = runpy.run_path("tests/storage/conftest.py")["bundles"]
        data = fixture.__wrapped__(DemoDirectory())
        manifest = json.loads((data["shap"] / "metadata.json").read_text())
        if manifest["experiment"]["data_kind"] != "synthetic_test":
            raise RuntimeError("Only synthetic bundles are allowed")
        ingest(
            conn,
            data["maps"],
            data["expected"],
            training_directory=data["training"],
            shap_directory=data["shap"],
        )
        with rasterio.open(data["maps"] / "valid.tif") as source:
            valid = source.read(1) == 1
            projection = Transformer.from_crs(source.crs, 4326, always_xy=True)
            affine = source.transform
        values = []
        for name in manifest["factor_files"]:
            with rasterio.open(data["shap"] / name) as factor:
                values.append(factor.read(1))
        mixed = valid & (np.min(values, axis=0) < 0) & (np.max(values, axis=0) > 0)
        cells = np.argwhere(mixed if mixed.any() else valid)
        row, col = cells[len(cells) // 2]
        lon, lat = projection.transform(*(affine @ (int(col) + 0.5, int(row) + 0.5)))
        (ROOT / "point.json").write_text(json.dumps({"lat": lat, "lon": lon}), encoding="utf8")


if __name__ == "__main__":
    main()
