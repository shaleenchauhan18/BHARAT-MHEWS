"""Build frontend/map-data.json from Natural Earth (public domain)."""

import json
import math
from typing import Any

import httpx

from backend import config

SOURCE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson"
COUNTRIES = f"{SOURCE}/ne_10m_admin_0_countries_ind.geojson"
STATE_LINES = f"{SOURCE}/ne_50m_admin_1_states_provinces_lines.geojson"
OUTPUT = config.FRONTEND / "map-data.json"
WEST, SOUTH, EAST, NORTH = 25.0, -25.0, 140.0, 60.0
INDIA_TOLERANCE = 0.008
OTHER_TOLERANCE = 0.03
SMALLEST_RING_DEGREES = 0.04

Point = list[float]


def clip(ring: list[Point]) -> list[Point]:
    for axis, limit, keep_above in ((0, WEST, True), (0, EAST, False), (1, SOUTH, True), (1, NORTH, False)):
        result: list[Point] = []
        for index, point in enumerate(ring):
            previous = ring[index - 1]
            inside = (point[axis] >= limit) == keep_above
            was_inside = (previous[axis] >= limit) == keep_above
            if inside != was_inside:
                share = (limit - previous[axis]) / (point[axis] - previous[axis])
                crossing = [previous[i] + share * (point[i] - previous[i]) for i in (0, 1)]
                result.append(crossing)
            if inside:
                result.append(point)
        ring = result
        if not ring:
            break
    return ring


def simplify(points: list[Point], tolerance: float) -> list[Point]:
    keep = {0, len(points) - 1}
    pending = [(0, len(points) - 1)]
    while pending:
        start, end = pending.pop()
        (x1, y1), (x2, y2) = points[start][:2], points[end][:2]
        length = math.hypot(x2 - x1, y2 - y1)
        furthest, distance = start, tolerance
        for index in range(start + 1, end):
            x, y = points[index][:2]
            gap = (
                abs((x2 - x1) * (y1 - y) - (x1 - x) * (y2 - y1)) / length
                if length
                else math.hypot(x - x1, y - y1)
            )
            if gap > distance:
                furthest, distance = index, gap
        if furthest != start:
            keep.add(furthest)
            pending += [(start, furthest), (furthest, end)]
    return [[round(value, 3) for value in points[index][:2]] for index in sorted(keep)]


def polygons(geometry: dict[str, Any], tolerance: float) -> list[list[list[Point]]]:
    parts = geometry["coordinates"]
    if geometry["type"] == "Polygon":
        parts = [parts]
    result = []
    for part in parts:
        rings = []
        for ring in part:
            clipped = clip(ring[:-1])
            if len(clipped) < 3:
                continue
            xs, ys = [point[0] for point in clipped], [point[1] for point in clipped]
            if max(max(xs) - min(xs), max(ys) - min(ys)) < SMALLEST_RING_DEGREES:
                continue
            outline = simplify([*clipped, clipped[0]], tolerance)
            if len(outline) >= 4:
                rings.append(outline)
        if rings:
            result.append(rings)
    return result


def main() -> None:
    with httpx.Client(timeout=60) as client:
        countries = client.get(COUNTRIES).raise_for_status().json()["features"]
        lines = client.get(STATE_LINES).raise_for_status().json()["features"]
    india, neighbours = [], []
    for country in countries:
        is_india = country["properties"]["ADM0_A3"] == "IND"
        shapes = polygons(country["geometry"], INDIA_TOLERANCE if is_india else OTHER_TOLERANCE)
        (india if is_india else neighbours).extend(shapes)
    states = []
    for line in lines:
        # ADM0_A3 is not used here: this file swaps the codes for India and Indonesia.
        if line["properties"]["ADM0_NAME"] == "India":
            geometry = line["geometry"]
            parts = geometry["coordinates"]
            for part in [parts] if geometry["type"] == "LineString" else parts:
                states.append(simplify(part, INDIA_TOLERANCE))
    document = {
        "source": "Natural Earth, public domain, India point-of-view boundaries",
        "neighbours": {"type": "MultiPolygon", "coordinates": neighbours},
        "india": {"type": "MultiPolygon", "coordinates": india},
        "states": {"type": "MultiLineString", "coordinates": states},
    }
    OUTPUT.write_text(json.dumps(document, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Saved {OUTPUT}: {OUTPUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
