"""Build the data behind docs/explainer.html: one small instance, every step.

    python examples/explainer_data.py --seed 11 > docs/explainer/data.json
"""

from __future__ import annotations

import argparse
import json
from itertools import combinations
from pathlib import Path

import h3

from freightbundle import (
    H3Config,
    RouteRules,
    Truck,
    generate_orders,
    optimise,
    plan_fast,
)
from freightbundle.bundler import greedy_merge, score_pairs
from freightbundle.candidates import LaneIndex, corridor, h3_pairs
from freightbundle.data import HUBS
from freightbundle.routing import bundle_cost, route_metrics, standalone_cost, timeline

REGION = {"Rotterdam", "Antwerp", "Duisburg", "Cologne", "Frankfurt", "Paris", "Lille",
          "Hamburg", "Munich", "Stuttgart", "Lyon", "Milan", "Brussels", "Amsterdam",
          "Nuremberg", "Leipzig", "Berlin", "Prague", "Zurich", "Bremen"}
HUB_SUBSET = [h for h in HUBS if h[0] in REGION]


def nearest_hub(p):
    return min(HUB_SUBSET, key=lambda h: (h[1] - p[0]) ** 2 + (h[2] - p[1]) ** 2)[0]


def r(x, n=3):
    return round(float(x), n)


def build(seed: int, n: int):
    orders = generate_orders(n, seed=seed, horizon_hours=48, hubs=HUB_SUBSET)
    truck, rules, cfg = Truck(), RouteRules(), H3Config()
    pairs = list(h3_pairs(orders, cfg))
    scored = score_pairs(orders, pairs, truck, rules)
    log: list = []
    greedy = greedy_merge(orders, scored, truck, rules, log=log)
    opt = optimise(orders, truck=truck, rules=rules)
    exact = optimise(orders, truck=truck, rules=rules, exhaustive=True)
    global FAST
    FAST = plan_fast(orders, truck=truck, rules=rules)
    return orders, pairs, scored, log, greedy, opt, exact, truck, rules, cfg


def bundle_json(b, truck, rules):
    m = route_metrics(b, rules)
    return {"ids": list(b.ids), "km": r(b.distance_km, 1), "cost": r(bundle_cost(b, truck), 0),
            "tkm": r(m["tkm"], 1), "lm_km": r(m["lm_km"], 1), "empty_km": r(m["empty_km"], 1),
            "excess_km": r(m["excess_km"], 1), "direct_km": r(m["direct_km"], 1),
            "alone": r(sum(standalone_cost(o, truck, rules) for o in b.orders), 0),
            "stops": [[k, o.id] for k, o in b.route]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--n", type=int, default=40)
    a = ap.parse_args()
    orders, pairs, scored, log, greedy, opt, exact, truck, rules, cfg = build(a.seed, a.n)

    index = LaneIndex(orders, cfg)
    cand = {o.id: [] for o in orders}
    for x, y in pairs:
        cand[x.id].append(y.id)
        cand[y.id].append(x.id)

    def hexes(cells):
        return [[[r(lat), r(lng)] for lat, lng in h3.cell_to_boundary(c)] for c in cells]

    per_order = {}
    for o in orders:
        oc, dc = index.lane_of[o.id]
        per_order[o.id] = {
            "origin_cells": hexes(h3.grid_disk(oc, cfg.origin_rings)),
            "dest_cells": hexes(h3.grid_disk(dc, cfg.dest_rings)),
            "corridor": hexes(corridor(o.origin, o.destination, cfg.corridor_res, cfg.corridor_rings)),
            "candidates": sorted(cand[o.id]),
        }

    # A greedy-merged bundle with a break or rest, for the driver timeline.
    multi = sorted([b for b in greedy if len(b.orders) > 1], key=lambda b: (-len(b.orders), -b.distance_km))
    showcase = None
    for b in multi:
        tl = timeline(b, rules)
        if any(k in ("break", "rest") for k, _, _ in tl):
            showcase = (b, tl)
            break
    if showcase is None and multi:
        showcase = (multi[0], timeline(multi[0], rules))

    out = {
        "seed": a.seed,
        "truck": {"max_weight_kg": truck.max_weight_kg, "max_ldm": truck.max_ldm,
                  "cost_per_km": truck.cost_per_km, "fixed_cost": truck.fixed_cost},
        "rules": {"max_detour": rules.max_detour, "max_wait_hours": rules.max_wait_hours,
                  "service_hours": rules.service_hours},
        "hubs": [[h[0], h[1], h[2]] for h in HUB_SUBSET],
        "orders": [{"id": o.id, "o": [r(o.origin[0]), r(o.origin[1])], "d": [r(o.destination[0]), r(o.destination[1])],
                    "from": nearest_hub(o.origin), "to": nearest_hub(o.destination),
                    "kg": o.weight_kg, "ldm": o.ldm, "start": o.pickup_start, "end": o.pickup_end,
                    "alone": r(standalone_cost(o, truck, rules), 0),
                    "km": r(rules.km(o.origin, o.destination), 0)} for o in orders],
        "per_order": per_order,
        "all_pairs": len(list(combinations(orders, 2))),
        "candidate_pairs": len(pairs),
        "profitable_pairs": [{"a": s.a.id, "b": s.b.id, "saving": r(s.saving, 0),
                              "bundle": bundle_json(s.bundle, truck, rules)} for s in scored],
        "greedy_log": [{"pair": list(e["pair"]), "pair_saving": r(e["pair_saving"], 0),
                        "a": list(e["a"]), "b": list(e["b"]), "accepted": e["accepted"],
                        "reason": e["reason"],
                        "merged": bundle_json(e["merged"], truck, rules) if e["merged"] else None}
                       for e in log],
        "greedy": [bundle_json(b, truck, rules) for b in greedy],
        "optimal": [bundle_json(b, truck, rules) for b in opt.bundles],
        "exact": [bundle_json(b, truck, rules) for b in exact.bundles],
        "fast": [bundle_json(b, truck, rules) for b in FAST.bundles],
        "kpis": {"alone": None, "greedy": None, "optimal": opt.kpis(truck, rules), "exact": exact.kpis(truck, rules)},
        "summary": {
            "baseline": r(sum(standalone_cost(o, truck, rules) for o in orders), 0),
            "greedy": r(sum(bundle_cost(b, truck) for b in greedy), 0),
            "optimal": r(opt.cost, 0), "optimal_lower": opt.stats["lower_bound_eur"],
            "optimal_columns": opt.stats["columns"], "optimal_components": opt.stats["components"],
            "exact": r(exact.cost, 0), "exact_columns": exact.stats["columns"],
            "exact_triples": exact.stats["triples_routed"], "opt_triples": opt.stats["triples_routed"],
            "trucks_greedy": len(greedy), "trucks_optimal": opt.trucks, "trucks_exact": exact.trucks,
            "fast": r(FAST.cost, 0), "trucks_fast": FAST.trucks, "fast_s": r(FAST.seconds, 3),
            "exact_s": r(exact.seconds, 2), "fast_screened": FAST.stats.get("screened_pairs"),
        },
        "timeline": {"bundle": bundle_json(showcase[0], truck, rules),
                     "rows": [[k, r(s, 2), r(e, 2)] for k, s, e in showcase[1]]} if showcase else None,
    }
    bench = Path(__file__).resolve().parent.parent / "benchmarks" / "results.json"
    if bench.exists():
        out["benchmark"] = json.loads(bench.read_text())
    print(json.dumps(out, separators=(",", ":")))


if __name__ == "__main__":
    main()
