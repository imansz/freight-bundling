"""Small geometry helpers."""

from __future__ import annotations

import math

EARTH_RADIUS_KM = 6371.0088

# Great-circle distance underestimates road distance. 1.25 is a common rule of
# thumb for European road networks; swap in a routing engine (OSRM, Valhalla)
# for production numbers.
ROAD_FACTOR = 1.25


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two points, in kilometres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def road_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Approximate road distance between two (lat, lng) points."""
    return ROAD_FACTOR * haversine_km(a[0], a[1], b[0], b[1])
