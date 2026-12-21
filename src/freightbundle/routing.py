"""Find the cheapest feasible route that serves a small set of orders.

Bundles are small (a truck rarely makes more than three pickups and three
drops), so we enumerate every stop sequence that respects pickup-before-drop
precedence and keep the shortest one that satisfies capacity, time-window and
detour constraints. Three orders give 6!/2^3 = 90 sequences, which is cheap.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations

from .geo import road_km
from .model import Bundle, Order, Truck


@dataclass(frozen=True)
class RouteRules:
    avg_speed_kmh: float = 65.0
    service_hours: float = 0.75  # loading or unloading at each stop
    max_detour: float = 1.35  # an order may travel at most 35% more than direct
    max_wait_hours: float = 6.0  # a loaded truck cannot idle for days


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


def _evaluate(
    orders: list[Order],
    seq: tuple[tuple[str, int], ...],
    truck: Truck,
    rules: RouteRules,
    best_so_far: float,
) -> float | None:
    """Return route length in km, or None if infeasible or not better."""
    points = [orders[i].origin if k == "P" else orders[i].destination for k, i in seq]

    # Pass 1: distance, capacity and detour. These do not depend on time.
    dist = 0.0
    weight = 0.0
    ldm = 0.0
    pos_km: dict[int, float] = {}
    cum: list[float] = []  # cumulative km at each stop
    for step, (kind, i) in enumerate(seq):
        if step:
            dist += road_km(points[step - 1], points[step])
            if dist >= best_so_far:
                return None
        cum.append(dist)
        o = orders[i]
        if kind == "P":
            weight += o.weight_kg
            ldm += o.ldm
            if weight > truck.max_weight_kg or ldm > truck.max_ldm:
                return None
            pos_km[i] = dist
        else:
            if dist - pos_km[i] > rules.max_detour * road_km(o.origin, o.destination) + 1e-9:
                return None
            weight -= o.weight_kg
            ldm -= o.ldm

    # Pass 2: time windows. The truck may start any time in the first order's
    # window; try the start times that make it arrive exactly when some later
    # pickup opens, plus the earliest start.
    offsets = [cum[s] / rules.avg_speed_kmh + s * rules.service_hours for s in range(len(seq))]
    first = orders[seq[0][1]]
    starts = {first.pickup_start}
    for step, (kind, i) in enumerate(seq):
        if kind == "P" and step:
            t0 = orders[i].pickup_start - offsets[step]
            if first.pickup_start <= t0 <= first.pickup_end:
                starts.add(t0)
    for t_start in sorted(starts):
        if _time_feasible(orders, seq, cum, t_start, rules):
            return dist
    return None


def _time_feasible(orders, seq, cum, t, rules: RouteRules) -> bool:
    for step, (kind, i) in enumerate(seq):
        if step:
            t += (cum[step] - cum[step - 1]) / rules.avg_speed_kmh + rules.service_hours
        if kind == "P":
            o = orders[i]
            if t > o.pickup_end:
                return False
            if o.pickup_start - t > rules.max_wait_hours:
                return False
            t = max(t, o.pickup_start)
    return True


def best_route(
    orders: list[Order], truck: Truck | None = None, rules: RouteRules | None = None
) -> Bundle | None:
    """Cheapest feasible bundle for these orders, or None if none exists."""
    truck = truck or Truck()
    rules = rules or RouteRules()
    if 2 * len(orders) > truck.max_stops:
        return None

    best_d = float("inf")
    best_seq = None
    for seq in sequences(len(orders)):
        d = _evaluate(orders, seq, truck, rules, best_d)
        if d is not None and d < best_d:
            best_d, best_seq = d, seq
    if best_seq is None:
        return None
    route = [(k, orders[i]) for k, i in best_seq]
    return Bundle(orders=list(orders), route=route, distance_km=best_d)


def bundle_cost(b: Bundle, truck: Truck) -> float:
    return truck.fixed_cost + truck.cost_per_km * b.distance_km


def standalone_cost(o: Order, truck: Truck) -> float:
    return truck.fixed_cost + truck.cost_per_km * road_km(o.origin, o.destination)
