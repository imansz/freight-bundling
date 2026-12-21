"""Candidate generation: which pairs of orders are worth trying to bundle?

Routing every pair is O(n^2) and most pairs are hopeless (Madrid->Lisbon will
never share a truck with Gdansk->Riga). We index each order's origin and
destination on Uber's H3 hexagonal grid and only route pairs whose origins and
destinations fall in nearby hexagons ("same lane, give or take one ring").

H3 suits this better than a lat/lng square grid: every hexagon has six
equidistant neighbours, so "within k rings" is a near-circular neighbourhood,
and cells have roughly equal area across Europe instead of shrinking towards
the north.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import combinations

import h3

from .model import Order


@dataclass(frozen=True)
class H3Config:
    """How wide a net to cast, in H3 cells.

    Three kinds of pair are worth routing:

    * co-loading: origins close and destinations close (same lane);
    * corridor: B's pickup and drop both lie along A's route, e.g.
      Madrid->Hamburg can take Paris->Hamburg on board on the way;
    * chaining: A's destination is close to B's origin, so the truck drops A
      and picks up B instead of driving home empty.
    """

    origin_res: int = 4  # ~26 km edge
    origin_rings: int = 2  # ~ 100 km neighbourhood
    dest_res: int = 3  # ~69 km edge: destinations may differ more
    dest_rings: int = 1
    chain_res: int = 4
    chain_rings: int = 2
    chaining: bool = True
    corridor_res: int = 3  # ~69 km edge
    corridor_rings: int = 1
    corridors: bool = True
    # Long trips have a bigger detour budget (a 35% detour on 900 km is 300
    # km), so let destination rings and corridor width grow with trip length:
    # extra rings = ceil(widen * straight-line km / res-3 cell spacing).
    widen: float = 0.15


_RES3_SPACING_KM = 120.0  # distance between neighbouring res-3 cell centres


def _extra_rings(o: Order, widen: float) -> int:
    if widen <= 0:
        return 0
    from .geo import haversine_km

    return math.ceil(widen * haversine_km(*o.origin, *o.destination) / _RES3_SPACING_KM)


def windows_overlap(a: Order, b: Order) -> bool:
    return a.pickup_start <= b.pickup_end and b.pickup_start <= a.pickup_end


def cell(point: tuple[float, float], res: int) -> str:
    return h3.latlng_to_cell(point[0], point[1], res)


class _Disks:
    def __init__(self) -> None:
        self._cache: dict[tuple[str, int], list[str]] = {}

    def __call__(self, c: str, k: int) -> list[str]:
        key = (c, k)
        if key not in self._cache:
            self._cache[key] = h3.grid_disk(c, k)
        return self._cache[key]


def corridor(a: tuple[float, float], b: tuple[float, float], res: int, rings: int) -> set[str]:
    """H3 cells along the line from a to b, widened by `rings` rings."""
    ca, cb = cell(a, res), cell(b, res)
    try:
        path = h3.grid_path_cells(ca, cb)
    except h3.H3BaseException:  # rare: path crosses a pentagon
        steps = 32
        path = [cell((a[0] + (b[0] - a[0]) * t / steps, a[1] + (b[1] - a[1]) * t / steps), res)
                for t in range(steps + 1)]
    out: set[str] = set()
    for c in path:
        out.update(h3.grid_disk(c, rings))
    return out


class LaneIndex:
    """Orders bucketed by (origin hexagon, destination hexagon), plus an
    index of origins alone for chaining lookups."""

    def __init__(self, orders: Iterable[Order], config: H3Config | None = None):
        self.config = cfg = config or H3Config()
        self.disk = _Disks()
        self.by_lane: dict[tuple[str, str], list[Order]] = defaultdict(list)
        self.by_origin: dict[str, list[Order]] = defaultdict(list)
        self.lane_of: dict[int, tuple[str, str]] = {}
        self.dest_cell: dict[int, str] = {}
        self.by_origin_coarse: dict[str, list[Order]] = defaultdict(list)
        self.dest_coarse: dict[int, str] = {}
        for o in orders:
            lane = (cell(o.origin, cfg.origin_res), cell(o.destination, cfg.dest_res))
            self.by_lane[lane].append(o)
            self.lane_of[o.id] = lane
            if cfg.chaining:
                self.by_origin[cell(o.origin, cfg.chain_res)].append(o)
                self.dest_cell[o.id] = cell(o.destination, cfg.chain_res)
            if cfg.corridors:
                self.by_origin_coarse[cell(o.origin, cfg.corridor_res)].append(o)
                self.dest_coarse[o.id] = cell(o.destination, cfg.corridor_res)

    def co_load(self, o: Order) -> Iterator[Order]:
        """Orders on this lane or a neighbouring one (o itself included)."""
        oc, dc = self.lane_of[o.id]
        cfg = self.config
        for o2 in self.disk(oc, cfg.origin_rings):
            for d2 in self.disk(dc, cfg.dest_rings + _extra_rings(o, cfg.widen)):
                yield from self.by_lane.get((o2, d2), ())

    def chain(self, o: Order) -> Iterator[Order]:
        """Orders that start near where o ends."""
        if not self.config.chaining:
            return
        for c in self.disk(self.dest_cell[o.id], self.config.chain_rings):
            yield from self.by_origin.get(c, ())


    def along(self, o: Order) -> Iterator[Order]:
        """Orders whose pickup and drop both lie in o's corridor."""
        if not self.config.corridors:
            return
        cfg = self.config
        cells = corridor(o.origin, o.destination, cfg.corridor_res,
                         cfg.corridor_rings + _extra_rings(o, cfg.widen))
        for c in cells:
            for b in self.by_origin_coarse.get(c, ()):
                if self.dest_coarse[b.id] in cells:
                    yield b


def _could_follow(a: Order, b: Order, max_speed_kmh: float = 90.0) -> bool:
    """Can a truck deliver a and still reach b's pickup in time?

    A cheap lower bound: straight-line distance at the truck's top speed, so
    it never rules out a pair that real routing would accept.
    """
    from .geo import haversine_km

    km = haversine_km(*a.origin, *a.destination) + haversine_km(*a.destination, *b.origin)
    return a.pickup_start + km / max_speed_kmh <= b.pickup_end


def h3_pairs(orders: list[Order], config: H3Config | None = None) -> Iterator[tuple[Order, Order]]:
    """Candidate pairs from the H3 index. Each unordered pair is yielded once."""
    index = LaneIndex(orders, config)
    seen: set[tuple[int, int]] = set()
    for a in orders:
        for b in index.co_load(a):
            if b.id == a.id or not windows_overlap(a, b):
                continue
            key = (min(a.id, b.id), max(a.id, b.id))
            if key not in seen:
                seen.add(key)
                yield (a, b) if a.id < b.id else (b, a)
        for b in index.along(a):
            if b.id == a.id or not windows_overlap(a, b):
                continue
            key = (min(a.id, b.id), max(a.id, b.id))
            if key not in seen:
                seen.add(key)
                yield (a, b) if a.id < b.id else (b, a)
        for b in index.chain(a):
            if b.id == a.id or not _could_follow(a, b):
                continue
            key = (min(a.id, b.id), max(a.id, b.id))
            if key not in seen:
                seen.add(key)
                yield (a, b) if a.id < b.id else (b, a)


def all_pairs(orders: list[Order]) -> Iterator[tuple[Order, Order]]:
    """Exhaustive baseline: every pair of orders."""
    yield from combinations(orders, 2)
