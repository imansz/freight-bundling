"""Greedy savings-based bundling (a Clarke-Wright style heuristic).

1. Every order starts on its own truck.
2. For each candidate pair, compute the saving of serving both with one truck
   instead of two.
3. Walk pairs from the largest saving down. If the two orders sit in different
   bundles, try to merge those bundles; keep the merge if a feasible route
   exists and it lowers total cost.

This is the same shape of algorithm that is used in practice for vehicle
routing at scale: fast, explainable to operations teams, and easy to extend
with business rules.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Iterable

from .candidates import H3Config, all_pairs, h3_pairs
from .model import Bundle, Order, Truck
from .routing import RouteRules, best_route, bundle_cost, standalone_cost
from .geo import road_km


@dataclass
class Result:
    bundles: list[Bundle]
    pairs_considered: int
    seconds: float
    baseline_cost: float
    cost: float
    baseline_km: float
    km: float
    stats: dict = field(default_factory=dict)

    @property
    def trucks(self) -> int:
        return len(self.bundles)

    @property
    def saving_pct(self) -> float:
        return 100.0 * (1 - self.cost / self.baseline_cost) if self.baseline_cost else 0.0

    def summary(self, co2_kg_per_km: float = 0.85) -> dict:
        return {
            "orders": sum(len(b.orders) for b in self.bundles),
            "trucks": self.trucks,
            "pairs_routed": self.pairs_considered,
            "runtime_s": round(self.seconds, 2),
            "cost_eur": round(self.cost),
            "baseline_cost_eur": round(self.baseline_cost),
            "saving_pct": round(self.saving_pct, 1),
            "km": round(self.km),
            "baseline_km": round(self.baseline_km),
            "co2_saved_t": round((self.baseline_km - self.km) * co2_kg_per_km / 1000, 1),
        }


def bundle_orders(
    orders: list[Order],
    candidate_fn: Callable[[list[Order]], Iterable[tuple[Order, Order]]] | None = None,
    truck: Truck | None = None,
    rules: RouteRules | None = None,
) -> Result:
    truck = truck or Truck()
    rules = rules or RouteRules()
    candidate_fn = candidate_fn or (lambda os: h3_pairs(os, H3Config()))
    t0 = time.perf_counter()

    alone = {o.id: standalone_cost(o, truck) for o in orders}

    # Step 2: score candidate pairs.
    scored: list[tuple[float, Order, Order]] = []
    n_pairs = 0
    for a, b in candidate_fn(orders):
        n_pairs += 1
        pb = best_route([a, b], truck, rules)
        if pb is None:
            continue
        saving = alone[a.id] + alone[b.id] - bundle_cost(pb, truck)
        if saving > 0:
            scored.append((saving, a, b))
    scored.sort(key=lambda x: -x[0])

    # Step 3: greedy merge.
    bundles: dict[int, Bundle] = {}
    owner: dict[int, int] = {}
    for o in orders:
        bundles[o.id] = Bundle(orders=[o], route=[("P", o), ("D", o)],
                               distance_km=road_km(o.origin, o.destination))
        owner[o.id] = o.id

    for _, a, b in scored:
        ka, kb = owner[a.id], owner[b.id]
        if ka == kb:
            continue
        A, B = bundles[ka], bundles[kb]
        merged = best_route(A.orders + B.orders, truck, rules)
        if merged is None:
            continue
        if bundle_cost(merged, truck) < bundle_cost(A, truck) + bundle_cost(B, truck):
            bundles[ka] = merged
            del bundles[kb]
            for o in B.orders:
                owner[o.id] = ka

    final = list(bundles.values())
    elapsed = time.perf_counter() - t0
    return Result(
        bundles=final,
        pairs_considered=n_pairs,
        seconds=elapsed,
        baseline_cost=sum(alone.values()),
        cost=sum(bundle_cost(b, truck) for b in final),
        baseline_km=sum(road_km(o.origin, o.destination) for o in orders),
        km=sum(b.distance_km for b in final),
    )


def bundle_exhaustive(orders: list[Order], **kw) -> Result:
    """Same heuristic, but routing every time-compatible pair (the baseline)."""
    return bundle_orders(orders, candidate_fn=all_pairs, **kw)
