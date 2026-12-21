"""Greedy savings-based bundling (a Clarke-Wright style heuristic).

1. Every order starts on its own truck.
2. For each candidate pair, compute the saving of serving both with one truck
   instead of two.
3. Walk pairs from the largest saving down. If the two orders sit in different
   bundles, try to merge those bundles; keep the merge if a feasible route
   exists and it lowers total cost.

This is the same shape of algorithm that is used in practice for vehicle
routing at scale: fast, explainable to operations teams, and easy to extend
with business rules. ``optimize.py`` measures how far from optimal it is.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from .candidates import H3Config, all_pairs, h3_pairs
from .model import Bundle, Order, Truck
from .routing import (
    RouteRules,
    best_route,
    bundle_cost,
    direct_km,
    route_many,
    standalone_cost,
)

CandidateFn = Callable[[list[Order]], Iterable[tuple[Order, Order]]]


@dataclass
class Result:
    bundles: list[Bundle]
    pairs_considered: int
    seconds: float
    baseline_cost: float
    cost: float
    baseline_km: float
    km: float
    method: str = "greedy"
    stats: dict = field(default_factory=dict)

    @property
    def trucks(self) -> int:
        """Number of load offers (one truck each)."""
        return len(self.bundles)

    load_offers = trucks

    @property
    def saving_pct(self) -> float:
        return 100.0 * (1 - self.cost / self.baseline_cost) if self.baseline_cost else 0.0

    def kpis(self, truck: Truck | None = None, rules: RouteRules | None = None,
             co2_kg_per_km: float = 0.85) -> dict:
        """Marketplace KPIs of the plan: how many load offers the shippers'
        orders become, what carriers would charge for them, and how full and
        efficient those trips are. CO2 uses an assumed 0.85 kg per truck-km
        for a 40 t articulated lorry (a typical diesel figure)."""
        from .routing import route_metrics

        truck = truck or Truck()
        m = [route_metrics(b, rules) for b in self.bundles]
        km = sum(x["km"] for x in m) or 1.0
        orders = sum(len(b.orders) for b in self.bundles)
        return {
            "load_offers": self.trucks,
            "orders_per_offer": round(orders / max(1, self.trucks), 2),
            "carrier_price_eur": round(self.cost),
            "price_saving_pct": round(self.saving_pct, 1),
            "truck_km": round(km),
            "km_saved": round(self.baseline_km - km),
            "co2_saved_t": round((self.baseline_km - km) * co2_kg_per_km / 1000, 1),
            "weight_fill_pct": round(100 * sum(x["tkm"] for x in m) / (truck.max_weight_kg / 1000 * km), 1),
            "floor_fill_pct": round(100 * sum(x["lm_km"] for x in m) / (truck.max_ldm * km), 1),
            "empty_km_pct": round(100 * sum(x["empty_km"] for x in m) / km, 1),
            "avg_detour_pct": round(100 * sum(x["excess_km"] for x in m)
                                    / max(1.0, sum(x["direct_km"] for x in m)), 1),
            "price_per_order_eur": round(self.cost / max(1, orders)),
        }

    def summary(self, co2_kg_per_km: float = 0.85) -> dict:
        out = {
            "method": self.method,
            "orders": sum(len(b.orders) for b in self.bundles),
            "load_offers": self.trucks,
            "pairs_routed": self.pairs_considered,
            "runtime_s": round(self.seconds, 2),
            "carrier_price_eur": round(self.cost),
            "baseline_price_eur": round(self.baseline_cost),
            "saving_pct": round(self.saving_pct, 1),
            "km": round(self.km),
            "baseline_km": round(self.baseline_km),
            "co2_saved_t": round((self.baseline_km - self.km) * co2_kg_per_km / 1000, 1),
        }
        out.update(self.stats)
        return out


@dataclass
class ScoredPair:
    saving: float
    a: Order
    b: Order
    bundle: Bundle


def score_pairs(
    orders: list[Order], pairs: list[tuple[Order, Order]], truck: Truck, rules: RouteRules
) -> list[ScoredPair]:
    """Route every candidate pair; keep those that save money, best first."""
    rules.distances.prefetch([(a.origin, a.destination, b.origin, b.destination) for a, b in pairs])
    alone = {o.id: standalone_cost(o, truck, rules) for o in orders}
    out: list[ScoredPair] = []
    routed = route_many([[a, b] for a, b in pairs], truck, rules)
    for (a, b), pb in zip(pairs, routed):
        if pb is None:
            continue
        saving = alone[a.id] + alone[b.id] - bundle_cost(pb, truck)
        if saving > 0:
            out.append(ScoredPair(saving, a, b, pb))
    out.sort(key=lambda s: -s.saving)
    return out


def single(o: Order, rules: RouteRules) -> Bundle:
    return Bundle(orders=[o], route=[("P", o), ("D", o)], distance_km=direct_km(o, rules))


def greedy_merge(
    orders: list[Order], scored: list[ScoredPair], truck: Truck, rules: RouteRules,
    log: list | None = None,
) -> list[Bundle]:
    """Merge bundles in order of pair saving. If ``log`` is a list, every
    attempt is appended to it as a dict (for explaining the algorithm)."""
    bundles: dict[int, Bundle] = {o.id: single(o, rules) for o in orders}
    owner: dict[int, int] = {o.id: o.id for o in orders}
    for sp in scored:
        ka, kb = owner[sp.a.id], owner[sp.b.id]
        if ka == kb:
            continue
        A, B = bundles[ka], bundles[kb]
        if len(A.orders) == 1 and len(B.orders) == 1:
            merged = sp.bundle  # already routed
        else:
            union = A.orders + B.orders
            if 2 * len(union) > truck.max_stops:
                continue
            rules.distances.prefetch([[p for o in union for p in (o.origin, o.destination)]])
            merged = best_route(union, truck, rules)
        before = bundle_cost(A, truck) + bundle_cost(B, truck)
        ok = merged is not None and bundle_cost(merged, truck) < before
        if log is not None:
            log.append({"pair": (sp.a.id, sp.b.id), "pair_saving": sp.saving,
                        "a": A.ids, "b": B.ids, "accepted": ok,
                        "merged": merged if ok else None,
                        "reason": "merged" if ok else ("no feasible route" if merged is None
                                                       else "costs more than separate")})
        if not ok:
            continue
        bundles[ka] = merged
        del bundles[kb]
        for o in B.orders:
            owner[o.id] = ka
    return list(bundles.values())


def make_result(orders, bundles, n_pairs, t0, truck, rules, method, stats=None) -> Result:
    return Result(
        bundles=bundles,
        pairs_considered=n_pairs,
        seconds=time.perf_counter() - t0,
        baseline_cost=sum(standalone_cost(o, truck, rules) for o in orders),
        cost=sum(bundle_cost(b, truck) for b in bundles),
        baseline_km=sum(direct_km(o, rules) for o in orders),
        km=sum(b.distance_km for b in bundles),
        method=method,
        stats=stats or {},
    )


def bundle_orders(
    orders: list[Order],
    candidate_fn: CandidateFn | None = None,
    truck: Truck | None = None,
    rules: RouteRules | None = None,
) -> Result:
    truck = truck or Truck()
    rules = rules or RouteRules()
    candidate_fn = candidate_fn or (lambda os: h3_pairs(os, H3Config()))
    t0 = time.perf_counter()
    pairs = list(candidate_fn(orders))
    scored = score_pairs(orders, pairs, truck, rules)
    bundles = greedy_merge(orders, scored, truck, rules)
    return make_result(orders, bundles, len(pairs), t0, truck, rules, "greedy")


def bundle_exhaustive(orders: list[Order], **kw) -> Result:
    """Every-pair greedy: route every pair of orders exactly, then merge
    greedily. Exhaustive in the pairs it checks, not in the plans it
    considers; see ``optimise(exhaustive=True)`` for the true optimum."""
    res = bundle_orders(orders, candidate_fn=all_pairs, **kw)
    res.method = "every-pair-greedy"
    return res
