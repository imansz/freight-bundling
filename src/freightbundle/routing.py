"""Find the cheapest feasible route that serves a small set of orders.

Bundles are small (a truck rarely makes more than three pickups and three
drops), so we enumerate every stop sequence that respects pickup-before-drop
precedence and keep the shortest one that satisfies capacity, time-window,
waiting, detour and driver-hours constraints. Three orders give
6!/2^3 = 90 sequences, which is cheap.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import permutations

from .distances import Distances, HaversineDistances
from .drivers import DriverClock, DriverRules
from .model import Bundle, Order, Truck


@dataclass(frozen=True)
class RouteRules:
    service_hours: float = 0.75  # loading or unloading at each stop
    max_detour: float = 1.35  # an order may travel at most 35% more than direct
    max_wait_hours: float = 6.0  # a loaded truck cannot idle for days
    drivers: DriverRules = field(default_factory=DriverRules)
    distances: Distances = field(default_factory=HaversineDistances, compare=False)

    def km(self, a, b) -> float:
        return self.distances.km(a, b)

    def hours(self, a, b) -> float:
        return self.distances.hours(a, b)


def _precedence_ok(seq: tuple[tuple[str, int], ...]) -> bool:
    picked: set[int] = set()
    for kind, idx in seq:
        if kind == "P":
            picked.add(idx)
        elif idx not in picked:
            return False
    return True


def _sequences(n: int):
    stops = [("P", i) for i in range(n)] + [("D", i) for i in range(n)]
    for seq in permutations(stops):
        if _precedence_ok(seq):
            yield seq


_SEQ_CACHE: dict[int, list[tuple[tuple[str, int], ...]]] = {}


def sequences(n: int) -> list[tuple[tuple[str, int], ...]]:
    if n not in _SEQ_CACHE:
        _SEQ_CACHE[n] = list(_sequences(n))
    return _SEQ_CACHE[n]


def _stop(kind: str, i: int) -> int:
    """Index of a stop in the per-bundle matrices: pickups even, drops odd."""
    return 2 * i + (kind == "D")


def _evaluate(
    orders: list[Order],
    seq: tuple[tuple[str, int], ...],
    truck: Truck,
    rules: RouteRules,
    best_so_far: float,
    km: list[list[float]],
    hrs: list[list[float]],
) -> float | None:
    """Return route length in km, or None if infeasible or not better.

    ``km`` and ``hrs`` are the bundle's stop-to-stop matrices, computed once
    per bundle instead of once per candidate sequence.
    """
    stops = [_stop(k, i) for k, i in seq]

    # Pass 1: distance, capacity and detour. These do not depend on time.
    dist = 0.0
    weight = 0.0
    ldm = 0.0
    pos_km: dict[int, float] = {}
    for step, (kind, i) in enumerate(seq):
        if step:
            dist += km[stops[step - 1]][stops[step]]
            if dist >= best_so_far:
                return None
        o = orders[i]
        if kind == "P":
            weight += o.weight_kg
            ldm += o.ldm
            if weight > truck.max_weight_kg or ldm > truck.max_ldm:
                return None
            pos_km[i] = dist
        else:
            if dist - pos_km[i] > rules.max_detour * km[2 * i][2 * i + 1] + 1e-9:
                return None
            weight -= o.weight_kg
            ldm -= o.ldm

    # Pass 2: time windows with driver breaks and rests. The truck may start
    # any time in the first order's window; try the earliest start plus each
    # start that would make it arrive exactly when a later pickup opens.
    legs = [hrs[stops[s - 1]][stops[s]] for s in range(1, len(seq))]
    first = orders[seq[0][1]]
    starts = {first.pickup_start}
    offsets = _arrival_offsets(legs, rules)
    for step, (kind, i) in enumerate(seq):
        if kind == "P" and step:
            t0 = orders[i].pickup_start - offsets[step]
            if first.pickup_start <= t0 <= first.pickup_end:
                starts.add(t0)
    for t_start in sorted(starts):
        if simulate(orders, seq, legs, t_start, rules) is not None:
            return dist
    return None


def _matrices(orders: list[Order], rules: RouteRules):
    pts = [p for o in orders for p in (o.origin, o.destination)]
    n = len(pts)
    km = [[0.0] * n for _ in range(n)]
    hrs = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i != j:
                km[i][j] = rules.km(pts[i], pts[j])
                hrs[i][j] = rules.hours(pts[i], pts[j])
    return km, hrs


def _arrival_offsets(legs: list[float], rules: RouteRules) -> list[float]:
    clock = DriverClock(0.0, rules.drivers)
    out = [0.0]
    for h in legs:
        clock.work(rules.service_hours)
        clock.drive(h)
        out.append(clock.t)
    return out


def simulate(orders, seq, legs, t_start: float, rules: RouteRules, log: list | None = None
             ) -> DriverClock | None:
    """Drive the route from t_start; return the final clock, or None if a
    time window or the waiting limit is broken."""
    clock = DriverClock(t_start, rules.drivers, log=log)
    for step, (kind, i) in enumerate(seq):
        if step:
            clock.work(rules.service_hours)  # at the previous stop
            clock.drive(legs[step - 1])
        if kind == "P":
            o = orders[i]
            if clock.t > o.pickup_end + 1e-9:
                return None
            if o.pickup_start - clock.t > rules.max_wait_hours:
                return None
            clock.wait_until(o.pickup_start)
    clock.work(rules.service_hours)  # unload at the last stop
    return clock


def best_route(
    orders: list[Order], truck: Truck | None = None, rules: RouteRules | None = None,
    max_km: float = float("inf"),
) -> Bundle | None:
    """Cheapest feasible bundle for these orders, or None if none exists.

    ``max_km`` prunes the search: sequences are abandoned as soon as they pass
    it. Pass the break-even distance when only money-saving bundles matter.
    """
    truck = truck or Truck()
    rules = rules or RouteRules()
    if 2 * len(orders) > truck.max_stops:
        return None

    km, hrs = _matrices(orders, rules)
    best_d = max_km
    best_seq = None
    for seq in sequences(len(orders)):
        d = _evaluate(orders, seq, truck, rules, best_d, km, hrs)
        if d is not None and d < best_d:
            best_d, best_seq = d, seq
    if best_seq is None:
        return None
    route = [(k, orders[i]) for k, i in best_seq]
    return Bundle(orders=list(orders), route=route, distance_km=best_d)


def timeline(b: Bundle, rules: RouteRules | None = None) -> list[tuple[str, float, float]]:
    """Driver schedule for a routed bundle: (activity, start h, end h) rows,
    activity in drive / break / rest / load / wait. Uses the earliest
    feasible start."""
    rules = rules or RouteRules()
    orders = b.orders
    pos = {o.id: k for k, o in enumerate(orders)}
    seq = tuple((k, pos[o.id]) for k, o in b.route)
    points = [o.origin if k == "P" else o.destination for k, o in b.route]
    legs = [rules.hours(points[s - 1], points[s]) for s in range(1, len(seq))]
    first = orders[seq[0][1]]
    offsets = _arrival_offsets(legs, rules)
    starts = {first.pickup_start}
    for step, (kind, i) in enumerate(seq):
        if kind == "P" and step:
            t0 = orders[i].pickup_start - offsets[step]
            if first.pickup_start <= t0 <= first.pickup_end:
                starts.add(t0)
    for t0 in sorted(starts):
        log: list = []
        if simulate(orders, seq, legs, t0, rules, log) is not None:
            return log
    raise ValueError("bundle has no feasible schedule")


def break_even_km(orders: list[Order], truck: Truck, rules: RouteRules) -> float:
    """Longest route for which one truck is still cheaper than each order alone."""
    alone = sum(standalone_cost(o, truck, rules) for o in orders)
    return (alone - truck.fixed_cost) / truck.cost_per_km


def bundle_cost(b: Bundle, truck: Truck) -> float:
    return truck.fixed_cost + truck.cost_per_km * b.distance_km


def direct_km(o: Order, rules: RouteRules) -> float:
    return rules.km(o.origin, o.destination)


def standalone_cost(o: Order, truck: Truck, rules: RouteRules | None = None) -> float:
    rules = rules or RouteRules()
    return truck.fixed_cost + truck.cost_per_km * direct_km(o, rules)


def route_metrics(b: Bundle, rules: RouteRules | None = None) -> dict:
    """Operational KPIs of one truck's route.

    tkm: tonne-km carried; lm_km: loading-metre-km used; empty_km: km driven
    with nothing on board; excess_km: extra km the orders ride compared with
    going direct; direct_km: the orders' own direct km.
    """
    rules = rules or RouteRules()
    pts = [o.origin if k == "P" else o.destination for k, o in b.route]
    kg = ldm = tkm = lmkm = empty = 0.0
    picked_at: dict[int, float] = {}
    dist = excess = direct = 0.0
    for step, (k, o) in enumerate(b.route):
        if step:
            leg = rules.km(pts[step - 1], pts[step])
            tkm += kg / 1000 * leg
            lmkm += ldm * leg
            if kg <= 0:
                empty += leg
            dist += leg
        if k == "P":
            kg += o.weight_kg
            ldm += o.ldm
            picked_at[o.id] = dist
        else:
            kg -= o.weight_kg
            ldm -= o.ldm
            d = rules.km(o.origin, o.destination)
            direct += d
            excess += (dist - picked_at[o.id]) - d
    return {"km": dist, "tkm": tkm, "lm_km": lmkm, "empty_km": empty,
            "excess_km": max(0.0, excess), "direct_km": direct}


# -- parallel routing ------------------------------------------------------
_CTX: tuple | None = None


def _route_chunk(chunk):
    truck, rules = _CTX
    return [best_route(g, truck, rules, max_km=break_even_km(g, truck, rules)) for g in chunk]


def route_many(groups: list[list[Order]], truck: Truck, rules: RouteRules,
               workers: int | None = None, min_parallel: int = 3000) -> list[Bundle | None]:
    """``best_route`` for many groups, each pruned at its break-even distance.

    Large batches are split over CPU cores (Linux/macOS fork). Only used with
    in-memory distances: an OSRM cache holds a database connection, which
    must not be shared across processes.
    """
    import multiprocessing as mp
    import os

    global _CTX
    workers = workers or os.cpu_count() or 1
    parallel = (workers > 1 and len(groups) >= min_parallel
                and isinstance(rules.distances, HaversineDistances)
                and "fork" in mp.get_all_start_methods())
    _CTX = (truck, rules)
    if not parallel:
        return _route_chunk(groups)
    size = -(-len(groups) // (workers * 4))
    chunks = [groups[i:i + size] for i in range(0, len(groups), size)]
    import warnings

    with warnings.catch_warnings():
        # Python warns that fork() after threads have started can deadlock.
        # The workers only run pure-Python routing and never touch locks held
        # by those threads (numpy/HiGHS pools); pass workers=1 to avoid fork.
        warnings.simplefilter("ignore", DeprecationWarning)
        with mp.get_context("fork").Pool(workers) as pool:
            parts = pool.map(_route_chunk, chunks)
    return [b for part in parts for b in part]
