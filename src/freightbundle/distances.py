"""Road distances and drive times.

Two providers share one interface:

* ``HaversineDistances``: great-circle distance times a road factor, constant
  speed. No network, instant; good for tests and quick experiments.
* ``OSRMDistances``: real road distances and drive times from an OSRM server
  (https://project-osrm.org). Points are snapped to H3 cells so nearby
  addresses share one cache entry, results are cached in SQLite, and lookups
  are batched through OSRM's ``table`` service.

Use the public demo server only for small experiments: it is rate-limited and
caps each table request at 100 coordinates. For real volumes, run your own
server, e.g. with Docker and a Geofabrik extract:

    docker run -t -v $PWD:/data osrm/osrm-backend osrm-extract -p /opt/car.lua /data/europe-latest.osm.pbf
    docker run -t -v $PWD:/data osrm/osrm-backend osrm-partition /data/europe-latest.osrm
    docker run -t -v $PWD:/data osrm/osrm-backend osrm-customize /data/europe-latest.osrm
    docker run -t -p 5000:5000 -v $PWD:/data osrm/osrm-backend osrm-routed --algorithm mld /data/europe-latest.osrm

and pass ``OSRMDistances(base_url="http://localhost:5000")``.
"""

from __future__ import annotations

import json
import sqlite3
import time
import urllib.request
from collections.abc import Callable, Iterable
from itertools import permutations
from typing import Protocol

import h3

from .geo import haversine_km

Point = tuple[float, float]  # (lat, lng)


class Distances(Protocol):
    def km(self, a: Point, b: Point) -> float: ...

    def hours(self, a: Point, b: Point) -> float: ...

    def prefetch(self, groups: Iterable[Iterable[Point]]) -> None:
        """Hint: every ordered pair within each group will be needed."""


class HaversineDistances:
    """Great-circle km x road factor; drive time at a constant average speed."""

    def __init__(self, road_factor: float = 1.25, speed_kmh: float = 65.0):
        self.road_factor = road_factor
        self.speed_kmh = speed_kmh

    def km(self, a: Point, b: Point) -> float:
        return self.road_factor * haversine_km(a[0], a[1], b[0], b[1])

    def hours(self, a: Point, b: Point) -> float:
        return self.km(a, b) / self.speed_kmh

    def prefetch(self, groups: Iterable[Iterable[Point]]) -> None:
        return None


Fetcher = Callable[[str], dict]


def _http_json(url: str, timeout: float = 30.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "freightbundle/0.2"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


class OSRMDistances:
    """Road distances from an OSRM server, snapped to H3 cells and cached.

    Parameters
    ----------
    base_url: OSRM server, e.g. ``http://localhost:5000``.
    snap_res: H3 resolution for snapping (7 = ~1.4 km edge). Two points in
        the same cell share a distance; the error this adds is about one
        cell edge per leg.
    cache_path: SQLite file that keeps answers between runs (``None`` = memory).
    max_coords: coordinates per table request (100 on the public server).
    min_interval_s: pause between requests, to be polite to shared servers.
    truck_speed_factor: OSRM's car profile is faster than a truck; durations
        are divided by this (trucks cap at 80-90 km/h on EU motorways).
    """

    def __init__(
        self,
        base_url: str = "https://router.project-osrm.org",
        snap_res: int = 7,
        cache_path: str | None = "osrm_cache.sqlite",
        max_coords: int = 100,
        min_interval_s: float = 1.0,
        truck_speed_factor: float = 0.8,
        fetch: Fetcher = _http_json,
    ):
        self.base_url = base_url.rstrip("/")
        self.snap_res = snap_res
        self.max_coords = max_coords
        self.min_interval_s = min_interval_s
        self.truck_speed_factor = truck_speed_factor
        self._fetch = fetch
        self._last_call = 0.0
        self._mem: dict[tuple[str, str], tuple[float, float]] = {}
        self.requests = 0
        self.fallbacks = 0
        self._db = sqlite3.connect(cache_path or ":memory:")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS leg (a TEXT, b TEXT, km REAL, h REAL, PRIMARY KEY (a, b))"
        )

    # -- public interface -------------------------------------------------
    def km(self, a: Point, b: Point) -> float:
        return self._leg(a, b)[0]

    def hours(self, a: Point, b: Point) -> float:
        return self._leg(a, b)[1]

    def prefetch(self, groups: Iterable[Iterable[Point]]) -> None:
        """Fetch, in as few requests as possible, every ordered pair of points
        within each group that is not cached yet.

        A group is typically the four stops of a candidate pair of orders.
        Missing legs are grouped by source cell, and sources are packed into
        one table request while sources + their destinations fit in
        ``max_coords``.
        """
        need: dict[str, set[str]] = {}
        for g in groups:
            cells = {self._cell(p) for p in g}
            for a, b in permutations(cells, 2):
                if self._get(a, b) is None:
                    need.setdefault(a, set()).add(b)
        batch_src: list[str] = []
        batch_dst: set[str] = set()
        for src in sorted(need, key=lambda c: -len(need[c])):
            dst = need[src]
            if len(dst) + 1 > self.max_coords:  # one source with a huge row
                self._flush(batch_src, batch_dst)
                batch_src, batch_dst = [], set()
                dl = sorted(dst)
                step = self.max_coords - 1
                for i in range(0, len(dl), step):
                    self._table([src], dl[i:i + step])
                continue
            if len(set(batch_src) | batch_dst | {src} | dst) > self.max_coords:
                self._flush(batch_src, batch_dst)
                batch_src, batch_dst = [], set()
            batch_src.append(src)
            batch_dst |= dst
        self._flush(batch_src, batch_dst)

    # -- internals --------------------------------------------------------
    def _cell(self, p: Point) -> str:
        return h3.latlng_to_cell(p[0], p[1], self.snap_res)

    def _flush(self, src: list[str], dst: set[str]) -> None:
        if src:
            self._table(src, sorted(dst))

    def _get(self, a: str, b: str) -> tuple[float, float] | None:
        if a == b:
            return (0.0, 0.0)
        hit = self._mem.get((a, b))
        if hit is not None:
            return hit
        row = self._db.execute("SELECT km, h FROM leg WHERE a=? AND b=?", (a, b)).fetchone()
        if row is not None:
            self._mem[(a, b)] = (row[0], row[1])
            return self._mem[(a, b)]
        return None

    def _leg(self, a: Point, b: Point) -> tuple[float, float]:
        ca, cb = self._cell(a), self._cell(b)
        hit = self._get(ca, cb)
        if hit is None:
            self._table([ca], [cb])
            hit = self._get(ca, cb)
        if hit is None:  # no road (island, ferry-only): fall back, but count it
            self.fallbacks += 1
            hv = HaversineDistances()
            hit = (hv.km(a, b), hv.hours(a, b))
            self._mem[(ca, cb)] = hit
        return hit

    def _table(self, sources: list[str], dests: list[str]) -> None:
        coords = list(dict.fromkeys(sources + dests))
        idx = {c: i for i, c in enumerate(coords)}
        lnglat = ";".join(f"{lng:.5f},{lat:.5f}" for lat, lng in (h3.cell_to_latlng(c) for c in coords))
        url = (f"{self.base_url}/table/v1/driving/{lnglat}"
               f"?sources={';'.join(str(idx[s]) for s in sources)}"
               f"&destinations={';'.join(str(idx[d]) for d in dests)}"
               f"&annotations=distance,duration")
        wait = self.min_interval_s - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        data = self._fetch(url)
        self._last_call = time.monotonic()
        self.requests += 1
        if data.get("code") != "Ok":
            raise RuntimeError(f"OSRM error: {data.get('code')}: {data.get('message')}")
        rows = []
        for s, drow, trow in zip(sources, data["distances"], data["durations"]):
            for d, m, sec in zip(dests, drow, trow):
                if m is None or sec is None:
                    continue
                val = (m / 1000.0, sec / 3600.0 / self.truck_speed_factor)
                self._mem[(s, d)] = val
                rows.append((s, d, *val))
        self._db.executemany("INSERT OR REPLACE INTO leg VALUES (?, ?, ?, ?)", rows)
        self._db.commit()


def points_of(orders) -> list[Point]:
    out: list[Point] = []
    for o in orders:
        out.extend((o.origin, o.destination))
    return out


__all__ = ["Distances", "HaversineDistances", "OSRMDistances", "points_of"]
