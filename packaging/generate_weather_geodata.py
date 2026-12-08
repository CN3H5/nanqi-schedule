"""Build the weather coordinate index from the administrative maps in assets/weather/SOURCE.md."""

from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from struct import Struct
import zlib

from shapely import from_wkb, make_valid
from shapely.geometry import shape


SCALE = 1_000_000
GPKG_ENVELOPE_SIZE = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}
CHINESE_UNITS = {"HKG": "香港特别行政区", "MAC": "澳门特别行政区"}
TILE_SIZE = SCALE // 2
AREA_HEADER = Struct("<4iI")
SCHEMA = """
PRAGMA user_version = 3;
CREATE TABLE regions (id INTEGER PRIMARY KEY, priority INTEGER NOT NULL,
                      label TEXT NOT NULL, rings BLOB NOT NULL);
CREATE VIRTUAL TABLE bounds USING rtree_i32(id, west, east, south, north);
"""


def label(*names):
    return " · ".join(dict.fromkeys(name.strip() for name in names if name and name.strip()))


def polygon_parts(geometry):
    if geometry.geom_type == "Polygon":
        yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from polygon_parts(part)


def encode_ring(ring):
    coordinates = []
    for lon, lat in list(ring.coords)[:-1]:
        point = round(lon * SCALE), round(lat * SCALE)
        if not coordinates or coordinates[-1] != point:
            coordinates.append(point)
    if len(coordinates) > 1 and coordinates[-1] == coordinates[0]:
        coordinates.pop()
    if len(set(coordinates)) < 3:
        return []
    encoded = []
    previous_x = previous_y = 0
    for x, y in coordinates:
        encoded.extend((x - previous_x, y - previous_y))
        previous_x, previous_y = x, y
    return encoded


def write_integer(output, number):
    value = 2 * number if number >= 0 else -2 * number - 1
    while value >= 128:
        output.append((value & 127) | 128)
        value >>= 7
    output.append(value)


def pack_areas(areas):
    output = bytearray()
    for west, east, south, north, rings in areas:
        data = bytearray()
        for ring in rings:
            write_integer(data, len(ring))
            for delta in ring:
                write_integer(data, delta)
        output.extend(AREA_HEADER.pack(west, east, south, north, len(data)))
        output.extend(data)
    return zlib.compress(output, 9)


def store_polygons(db, priority, name, geometry):
    if not name:
        raise ValueError("A map boundary needs an administrative label")
    if not geometry.is_valid:
        geometry = make_valid(geometry)
    groups = defaultdict(list)
    for part in polygon_parts(geometry):
        if part.is_empty:
            continue
        exterior = encode_ring(part.exterior)
        if not exterior:
            continue
        rings = [exterior]
        rings.extend(points for ring in part.interiors if (points := encode_ring(ring)))
        west, south, east, north = (round(value * SCALE) for value in part.bounds)
        if east - west <= TILE_SIZE and north - south <= TILE_SIZE:
            key = (west // TILE_SIZE, south // TILE_SIZE)
        else:
            key = len(groups)
        groups[key].append((west, east, south, north, rings))
    for areas in groups.values():
        data = pack_areas(areas)
        row = db.execute("INSERT INTO regions(priority, label, rings) VALUES (?, ?, ?)", (priority, name, data))
        bounds = min(area[0] for area in areas), max(area[1] for area in areas), (
            min(area[2] for area in areas)
        ), max(area[3] for area in areas)
        db.execute("INSERT INTO bounds VALUES (?, ?, ?, ?, ?)", (row.lastrowid, *bounds))
    return sum(len(areas) for areas in groups.values())


def gpkg_geometry(blob):
    if blob[:2] != b"GP":
        raise ValueError("Invalid GeoPackage geometry header")
    envelope = GPKG_ENVELOPE_SIZE[(blob[3] >> 1) & 7]
    return from_wkb(blob[8 + envelope:])


def base_label(unit, unit_name, parent, local, english):
    if unit == "CHN":
        return local or english or unit_name
    if unit in CHINESE_UNITS:
        local_name = local.split(" ", 1)[0] if local else english
        return label(CHINESE_UNITS[unit], local_name)
    if unit == "TWN":
        return label(parent, local or english or unit_name)
    return label(parent or unit_name, english or local or unit_name)


def build_base(db, source, *, australia_only=False):
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as map_db:
        rows = map_db.execute("SELECT unit_key,unit_name,adm1_name,name,name_en,geom FROM adm2 ORDER BY fid")
        count = 0
        for unit, unit_name, parent, local, english, geometry in rows:
            if (unit == "AUS") != australia_only:
                continue
            # Taiwan's county map stops at municipalities. The subdivision map
            # supplies their internal district boundaries.
            priority = 1 if unit == "TWN" else 4
            count += store_polygons(db, priority, base_label(unit, unit_name, parent, local, english), gpkg_geometry(geometry))
        print(f"{'Australia' if australia_only else 'World'} boundaries: {count:,} polygon parts", flush=True)


def geojson_features(source):
    with source.open(encoding="utf-8-sig") as file:
        return json.load(file)["features"]


def build_china(db, sources):
    layers = {level: geojson_features(sources / f"china_{level}.geojson") for level in ("county", "city", "province")}
    names = {
        feature["properties"]["adcode"]: feature["properties"]["name"]
        for level in ("province", "city")
        for feature in layers[level]
    }
    for level, priority in (("county", 0), ("city", 2), ("province", 3)):
        count = 0
        for feature in layers[level]:
            properties = feature["properties"]
            name = properties["name"]
            code = properties["adcode"]
            if level == "county":
                province = names.get(code[:2] + "0000")
                city = names.get(code[:4] + "00", province)
                if city in {"市辖区", "县", "省直辖县级行政区划", "自治区直辖县级行政区划"}:
                    city = province
                name = label(city, name)
            # Preserve finer local Taiwan district boundaries from the world map.
            rank = 2 if level == "county" and code.startswith("71") else priority
            count += store_polygons(db, rank, name, shape(feature["geometry"]))
        print(f"China {level}: {len(layers[level]):,} divisions, {count:,} polygon parts", flush=True)


def build_london(db, source):
    for feature in geojson_features(source):
        names = {key.upper(): value for key, value in feature["properties"].items()}
        borough = names.get("NAME") or names.get("BOROUGH")
        store_polygons(db, 0, label("London", borough), shape(feature["geometry"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path, help="directory containing the maps in assets/weather/SOURCE.md")
    parser.add_argument("output", type=Path, help="new SQLite database")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output already exists")
    with closing(sqlite3.connect(args.output)) as db:
        db.execute("PRAGMA page_size = 8192")
        db.executescript(SCHEMA)
        build_base(db, args.sources / "terrae-adm2.gpkg")
        build_base(db, args.sources / "terrae-australia-high.gpkg", australia_only=True)
        build_china(db, args.sources)
        build_london(db, args.sources / "london-boroughs.geojson")
        db.commit()
        db.execute("VACUUM")
        if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise ValueError("SQLite verification failed")


if __name__ == "__main__":
    main()
