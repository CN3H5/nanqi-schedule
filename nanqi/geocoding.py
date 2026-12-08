"""Resolve WGS84 coordinates against the bundled administrative polygons."""

from __future__ import annotations

from contextlib import closing
import sqlite3
from struct import Struct, error as StructError
import zlib

from .paths import assets_dir


COORDINATE_DECIMALS = 6
SCALE = 10 ** COORDINATE_DECIMALS
_AREA_HEADER = Struct("<4iI")


def _ring_position(points: list[int], x: int, y: int) -> int:
    """Return 0 outside, 1 inside, or 2 on the boundary of a delta-encoded ring."""
    deltas = iter(points)
    first_x, first_y = next(deltas), next(deltas)
    start_x, start_y = first_x, first_y
    inside = False
    for offset in range(2, len(points) + 1, 2):
        if offset == len(points):
            end_x, end_y = first_x, first_y
        else:
            end_x, end_y = start_x + next(deltas), start_y + next(deltas)
        if min(start_y, end_y) <= y <= max(start_y, end_y):
            cross = (x - start_x) * (end_y - start_y) - (y - start_y) * (end_x - start_x)
            if cross == 0 and min(start_x, end_x) <= x <= max(start_x, end_x):
                return 2
            if (start_y > y) != (end_y > y) and (cross < 0) == (end_y > start_y):
                inside = not inside
        start_x, start_y = end_x, end_y
    return int(inside)


def _covers(rings: list[list[int]], x: int, y: int) -> bool:
    return bool(_ring_position(rings[0], x, y)) and not any(
        _ring_position(ring, x, y) == 1 for ring in rings[1:]
    )


def _integers(data, start: int, end: int):
    value = 0
    shift = 0
    for index in range(start, end):
        byte = data[index]
        value |= (byte & 127) << shift
        if byte < 128:
            yield (value >> 1) ^ -(value & 1)
            value = shift = 0
        else:
            shift += 7


def _area_covers(packed: bytes, x: int, y: int) -> bool:
    data = zlib.decompress(packed)
    offset = 0
    while offset < len(data):
        west, east, south, north, size = _AREA_HEADER.unpack_from(data, offset)
        start = offset + _AREA_HEADER.size
        offset = start + size
        if west <= x <= east and south <= y <= north:
            values = _integers(data, start, offset)
            rings = [[next(values) for _ in range(length)] for length in values]
            if _covers(rings, x, y):
                return True
    return False


def _region(db: sqlite3.Connection, x: int, y: int) -> str:
    rows = db.execute(
        """
        SELECT priority, label, rings
        FROM bounds JOIN regions USING (id)
        WHERE west <= :x AND east >= :x AND south <= :y AND north >= :y
        ORDER BY priority, (east-west)*(north-south), id
        """,
        {"x": x, "y": y},
    )
    matched = {}
    matched_priority = None
    for priority, label, packed in rows:
        if matched_priority is not None and priority != matched_priority:
            break
        if _area_covers(packed, x, y):
            matched[label] = None
            matched_priority = priority
    return " / ".join(matched)


def reverse_geocode(latitude: float, longitude: float) -> str:
    """Return the most detailed administrative label covering the point."""
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return ""
    x, y = round(longitude * SCALE), round(latitude * SCALE)
    path = assets_dir() / "weather" / "geodata.sqlite3"
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            # Canonicalize the two spellings of the antimeridian.
            if abs(x) == 180 * SCALE:
                return _region(db, -abs(x), y) or _region(db, abs(x), y)
            return _region(db, x, y)
    except (OSError, sqlite3.Error, ValueError, IndexError, StopIteration, StructError, zlib.error):
        return ""
