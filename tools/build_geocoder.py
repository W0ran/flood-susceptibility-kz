import argparse
import gzip
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

PUBLIC = Path(__file__).resolve().parents[1] / "src/web/public"
BOUNDS = {
    "petropavl": (69.01, 54.75, 69.34, 54.99),
    "oral": (51.21, 51.13, 51.53, 51.38),
    "kulsary": (53.95, 46.92, 54.09, 46.99),
    "atyrau": (51.7, 47.01, 52.09, 47.23),
}


def city_for(x, y):
    for city, (west, south, east, north) in BOUNDS.items():
        if west <= x <= east and south <= y <= north:
            return city
    return None


def collect(source):
    import osmium
    from shapely.geometry import Polygon

    houses = {city: defaultdict(list) for city in BOUNDS}
    aliases = {city: defaultdict(set) for city in BOUNDS}
    stream = osmium.FileProcessor(source, osmium.osm.NODE | osmium.osm.WAY)
    stream = stream.with_locations().with_filter(
        osmium.filter.KeyFilter("addr:housenumber", "highway")
    )
    for obj in stream:
        tags = obj.tags
        street = tags.get("addr:street") or tags.get("addr:place")
        number = tags.get("addr:housenumber")
        road = tags.get("highway") and tags.get("name")
        if not (street and number or road):
            continue
        if obj.is_node():
            x, y = obj.location.lon, obj.location.lat
        else:
            if not obj.nodes or not obj.nodes[0].location.valid():
                continue
            x, y = obj.nodes[0].lon, obj.nodes[0].lat
        city = city_for(x, y)
        if not city:
            continue
        if road:
            names = {
                tags[key] for key in ("name", "name:ru", "name:kk", "name:en") if tags.get(key)
            }
            for name in names:
                aliases[city][name].update(names - {name})
        if not street or not number:
            continue
        if obj.is_way():
            if (
                not obj.is_closed()
                or len(obj.nodes) < 4
                or any(not n.location.valid() for n in obj.nodes)
            ):
                continue
            point = Polygon([(n.lon, n.lat) for n in obj.nodes]).representative_point()
            x, y = point.x, point.y
            if city_for(x, y) != city:
                continue
        houses[city][street].append(
            [
                number,
                round(y, 7),
                round(x, 7),
                f"{obj.type_str()}{obj.id}",
                int(bool(tags.get("office") or tags.get("amenity"))),
            ]
        )
    return houses, aliases


def places(path, city):
    entries = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    counts = Counter(tuple(feature["geometry"]["coordinates"]) for feature in entries)
    streets = defaultdict(list)
    for feature in entries:
        x, y = feature["geometry"]["coordinates"]
        p = feature["properties"]
        if city_for(x, y) != city or counts[x, y] > 3 or (p["confidence"] or 0) < 0.5:
            continue
        if not p["sources"] or any(
            s["license"] != "CDLA-Permissive-2.0" or s["dataset"] not in ("meta", "Overture")
            for s in p["sources"]
        ):
            continue
        for address in p.get("addresses") or []:
            if address["country"] != "KZ":
                continue
            match = re.fullmatch(
                r"([^\d,]{3,90}?)[ ,]+(?:д\.\s*)?(\d+(?:[-/]\d+)?[а-яА-Яa-zA-Z]?)",
                (address.get("freeform") or "").strip(),
            )
            if match:
                name, number = match.groups()
                streets[name].append([number, round(y, 7), round(x, 7), feature["id"], 0])
    return [[name, [], sorted(rows)] for name, rows in sorted(streets.items())]


def write_index(path, city, records, additional):
    cdla = PUBLIC / "licenses/CDLA-Permissive-2.0.txt"
    notices = {
        "osm": {
            "attribution": "© OpenStreetMap contributors",
            "copyright_url": "https://www.openstreetmap.org/copyright",
            "license": "ODbL-1.0",
            "license_url": "https://opendatacommons.org/licenses/odbl/1-0/",
        },
        "overture": {
            "attribution": "Overture Maps / Meta",
            "license": "CDLA-Permissive-2.0",
            "license_url": "https://cdla.dev/permissive-2-0/",
            "license_text": cdla.read_text(encoding="utf8"),
        },
    }
    payload = json.dumps(
        [city, records, additional, notices], ensure_ascii=False, separators=(",", ":")
    ).encode()
    if len(payload) > 4_000_000:
        raise ValueError(f"Address index exceeds browser limit for {city}")
    with (
        path.open("wb") as output,
        gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0) as archive,
    ):
        archive.write(payload)
    return len(payload)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("places_dir", type=Path)
    args = parser.parse_args()
    houses, aliases = collect(args.source)
    folder = PUBLIC / "geocoder"
    folder.mkdir(exist_ok=True)
    for city, streets in houses.items():
        if not streets:
            raise ValueError(f"No addresses for {city}")
        records = [
            [name, sorted(aliases[city][name]), sorted(rows)]
            for name, rows in sorted(streets.items())
        ]
        additional = places(args.places_dir / f"{city}.geojsonseq", city)
        print("Overture", city, sum(len(r[2]) for r in additional))
        size = write_index(folder / f"{city}.json.gz", city, records, additional)
        print(city, len(records), sum(len(r[2]) for r in records), size)


if __name__ == "__main__":
    main()
