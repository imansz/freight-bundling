"""Fast mode: vectorised pair screening.

Routing a pair exactly (six stop orders, capacity, detour, time windows and
driver hours, in Python) costs about 40 microseconds. With hundreds of
thousands of H3 candidate pairs that is most of the run time, and most of
those pairs turn out not to save money.

``screen_pairs`` scores every candidate pair at once with numpy:

* the six stop orders of a pair, as straight-line distances x road factor;
* capacity and detour limits, exactly;
* time windows with an approximate driver clock (breaks and rests added as a
  function of driving time, waiting allowed up to the limit).

It keeps only pairs whose estimated saving is positive and that rank in the
top ``top_k`` partners of either order. Those few are then routed exactly,
so every bundle in the final plan is still fully checked. The screen can
only lose bundles, never accept an illegal one.
"""

from __future__ import annotations

import time
from typing import Callable

import numpy as np

from .candidates import H3Config, h3_pairs
from .distances import HaversineDistances
from .model import Order, Truck
from .routing import RouteRules

R_KM = 6371.0088


def _hav(lat1, lng1, lat2, lng2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lng2 - lng1) / 2) ** 2
    return 2 * R_KM * np.arcsin(np.sqrt(a))


def _elapsed(drive_h, rules: RouteRules):
    """Hours from start to arrival for ``drive_h`` hours of driving, with EU
    breaks and rests added (fresh driver, no waiting on the way)."""
    d = rules.drivers
    if not d.enabled:
        return drive_h
    x = np.maximum(drive_h - 1e-9, 0)
    rests = np.floor(x / d.max_daily_driving)
    breaks = np.floor(x / d.max_continuous_driving) - rests
    return drive_h + breaks * d.break_hours + rests * d.daily_rest_hours


def _order_matrix(orders: list[Order]) -> np.ndarray:
    return np.array([[o.origin[0], o.origin[1], o.destination[0], o.destination[1], o.weight_kg, o.ldm,
                      o.pickup_start, o.pickup_end, o.id] for o in orders], dtype=float)


def _estimate_saving(A: np.ndarray, B: np.ndarray, truck: Truck, rules: RouteRules,
                     rf: float, v: float) -> np.ndarray:
    """Estimated saving of putting each (A[i], B[i]) on one truck; -inf if no
    stop order looks feasible. Rows are ``_order_matrix`` rows."""
    PA, DA, PB, DB = A[:, 0:2], A[:, 2:4], B[:, 0:2], B[:, 2:4]

    def d(p, q):
        return rf * _hav(p[:, 0], p[:, 1], q[:, 0], q[:, 1])

    aa, bb = d(PA, DA), d(PB, DB)
    papb, pbda, dadb, pbdb, dbda, padb, dapb, dbpa = (
        d(PA, PB), d(PB, DA), d(DA, DB), d(PB, DB), d(DB, DA), d(PA, DB), d(DA, PB), d(DB, PA))
    fits = (A[:, 4] + B[:, 4] <= truck.max_weight_kg) & (A[:, 5] + B[:, 5] <= truck.max_ldm)
    det = rules.max_detour
    svc, wait = rules.service_hours, rules.max_wait_hours

    def reach(first, second, km_between, n_services):
        lead = n_services * svc + _elapsed(km_between / v, rules)
        return (first[:, 6] + lead <= second[:, 7]) & (first[:, 7] + lead >= second[:, 6] - wait)

    seqs = [  # (route km, ride A, ride B, both on board, time check)
        (papb + pbda + dadb, papb + pbda, pbda + dadb, True, reach(A, B, papb, 1)),
        (papb + pbdb + dbda, papb + pbdb + dbda, pbdb, True, reach(A, B, papb, 1)),
        (papb + aa + dadb, aa, papb + aa + dadb, True, reach(B, A, papb, 1)),
        (papb + padb + dbda, padb + dbda, papb + padb, True, reach(B, A, papb, 1)),
        (aa + dapb + bb, aa, bb, False, reach(A, B, aa + dapb, 2)),
        (bb + dbpa + aa, aa, bb, False, reach(B, A, bb + dbpa, 2)),
    ]
    best = np.full(len(A), np.inf)
    for km, ra, rb, both, ok_t in seqs:
        ok = ok_t & (ra <= det * aa + 1e-9) & (rb <= det * bb + 1e-9)
        if both:
            ok &= fits
        best = np.where(ok & (km < best), km, best)
    saving = truck.fixed_cost + truck.cost_per_km * (aa + bb - best)
    return np.where(np.isfinite(best), saving, -np.inf)


def _top_k(ia: np.ndarray, ib: np.ndarray, saving: np.ndarray, top_k: int | None):
    """Indices of positive-saving pairs that rank in the top k of either order."""
    idx = np.flatnonzero(saving > 0)
    if top_k is None or len(idx) == 0:
        return idx
    idx = idx[np.argsort(-saving[idx], kind="stable")]
    n = int(max(ia.max(), ib.max())) + 1
    count = np.zeros(n, dtype=np.int64)
    keep = []
    for i in idx.tolist():
        a, b = ia[i], ib[i]
        if count[a] < top_k or count[b] < top_k:
            keep.append(i)
            count[a] += 1
            count[b] += 1
    return np.array(keep, dtype=np.int64)


def _speed(rules: RouteRules, road_factor, speed_kmh):
    dist = rules.distances
    return (road_factor or getattr(dist, "road_factor", 1.25),
            speed_kmh or getattr(dist, "speed_kmh", 65.0))


def screen_pairs(
    pairs: list[tuple[Order, Order]],
    truck: Truck | None = None,
    rules: RouteRules | None = None,
    top_k: int | None = 10,
    road_factor: float | None = None,
    speed_kmh: float | None = None,
) -> list[tuple[Order, Order]]:
    """Keep the pairs worth routing exactly (see module docstring)."""
    truck = truck or Truck()
    rules = rules or RouteRules()
    if not pairs:
        return []
    rf, v = _speed(rules, road_factor, speed_kmh)
    uniq: dict[int, Order] = {}
    for a, b in pairs:
        uniq[a.id] = a
        uniq[b.id] = b
    olist = list(uniq.values())
    pos = {o.id: k for k, o in enumerate(olist)}
    M = _order_matrix(olist)
    ia = np.fromiter((pos[a.id] for a, _ in pairs), dtype=np.int64, count=len(pairs))
    ib = np.fromiter((pos[b.id] for _, b in pairs), dtype=np.int64, count=len(pairs))
    saving = _estimate_saving(M[ia], M[ib], truck, rules, rf, v)
    return [pairs[i] for i in _top_k(ia, ib, saving, top_k)]


def screen_all_pairs(
    orders: list[Order],
    truck: Truck | None = None,
    rules: RouteRules | None = None,
    top_k: int | None = 10,
    chunk: int = 400_000,
    road_factor: float | None = None,
    speed_kmh: float | None = None,
) -> list[tuple[Order, Order]]:
    """Screen every pair of orders, vectorised in chunks: every pair is
    looked at, but only the promising ones are routed exactly."""
    truck = truck or Truck()
    rules = rules or RouteRules()
    rf, v = _speed(rules, road_factor, speed_kmh)
    n = len(orders)
    if n < 2:
        return []
    M = _order_matrix(orders)
    IA, IB, S = [], [], []
    rows_per_chunk = max(1, chunk // n)
    for start in range(0, n, rows_per_chunk):
        rows = np.arange(start, min(n, start + rows_per_chunk))
        ia = np.repeat(rows, n)
        ib = np.tile(np.arange(n), len(rows))
        m = ib > ia
        ia, ib = ia[m], ib[m]
        s = _estimate_saving(M[ia], M[ib], truck, rules, rf, v)
        pos = s > 0
        IA.append(ia[pos]); IB.append(ib[pos]); S.append(s[pos])
    ia, ib, s = np.concatenate(IA), np.concatenate(IB), np.concatenate(S)
    keep = _top_k(ia, ib, s, top_k)
    return [(orders[i], orders[j]) for i, j in zip(ia[keep].tolist(), ib[keep].tolist())]


def fast_candidates(
    config: H3Config | None = None,
    truck: Truck | None = None,
    rules: RouteRules | None = None,
    top_k: int = 10,
    stats: dict | None = None,
    source: str = "auto",
    all_pairs_up_to: int = 3000,
) -> Callable[[list[Order]], list[tuple[Order, Order]]]:
    """A candidate function for ``bundle_orders`` / ``optimise``.

    source="h3": H3 pairs, then the vectorised screen.
    source="all": the vectorised screen over every pair (no H3).
    source="auto": "all" up to ``all_pairs_up_to`` orders, where screening
    every pair still takes about a second, and "h3" above it, where the H3
    index keeps memory and time linear in the number of orders.
    """

    def fn(orders: list[Order]) -> list[tuple[Order, Order]]:
        t0 = time.perf_counter()
        use = source if source != "auto" else ("all" if len(orders) <= all_pairs_up_to else "h3")
        if use == "all":
            kept = screen_all_pairs(orders, truck, rules, top_k=top_k)
            if stats is not None:
                stats.update({"candidates": "all pairs", "screened_pairs": len(kept),
                              "time_screen_s": round(time.perf_counter() - t0, 2)})
            return kept
        raw = list(h3_pairs(orders, config))
        t1 = time.perf_counter()
        kept = screen_pairs(raw, truck, rules, top_k=top_k)
        if stats is not None:
            stats.update({"candidates": "h3", "h3_pairs": len(raw), "screened_pairs": len(kept),
                          "time_h3_s": round(t1 - t0, 2),
                          "time_screen_s": round(time.perf_counter() - t1, 2)})
        return kept

    return fn




def plan_fast(
    orders: list[Order],
    truck: Truck | None = None,
    rules: RouteRules | None = None,
    config: H3Config | None = None,
    top_k: int = 12,
    triple_k: int = 6,
    columns_per_order: int = 20,
    time_limit_s: float = 3.0,
    source: str = "auto",
):
    """The fast pipeline: H3 pairs -> vectorised screen -> exact routing of the
    survivors (on all cores) -> top-k triples -> pruned set-partitioning MIP
    with LP-and-fix. About 1.5 s for 1,000 orders and 5 s for 2,000, within
    about 1% of the true optimum where that can be computed
    (see benchmarks/results.md)."""
    from .optimize import optimise

    stats: dict = {}
    res = optimise(orders, candidate_fn=fast_candidates(config, truck, rules, top_k, stats, source),
                   truck=truck, rules=rules, triple_k=triple_k,
                   columns_per_order=columns_per_order, time_limit_s=time_limit_s)
    res.method = "fast"
    res.stats.update(stats)
    return res


__all__ = ["fast_candidates", "plan_fast", "screen_all_pairs", "screen_pairs"]
