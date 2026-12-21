"""Speed and accuracy of each method.

Usage: python benchmarks/run_benchmark.py [--sizes 500,1000,2000]
Writes benchmarks/results.md and benchmarks/results.json (used by the
explainer page) and docs/bundles_map.png.

Methods
-------
every-pair greedy  route every pair of orders exactly, then merge greedily.
                   Exhaustive in the pairs it checks, greedy in how it
                   combines them; the usual baseline at scale.
greedy             H3 candidate pairs, greedy merge
optimiser          H3 pairs + triples, set-partitioning MIP
fast               vectorised screen of every pair (H3 above 3,000 orders),
                   exact routing of the survivors on all cores, pruned MIP
true optimum       every pair and every triple, MIP: the best possible plan
                   with up to three shipments per load (small instances only)

Accuracy is measured against the true optimum where it can be computed, and
against every-pair greedy at scale.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from freightbundle import (
    bundle_exhaustive,
    bundle_orders,
    generate_orders,
    optimise,
    plan_fast,
)
from freightbundle.viz import plot_bundles

HERE = Path(__file__).resolve().parent


def run(sizes: list[int], max_every_pair: int) -> None:
    rows = []
    for n in sizes:
        orders = generate_orders(n, seed=7)
        res = {}
        if n <= max_every_pair:
            res["every-pair greedy"] = bundle_exhaustive(orders)
        res["greedy"] = bundle_orders(orders)
        res["optimiser"] = optimise(orders, time_limit_s=120)
        res["fast"] = plan_fast(orders)
        ref = res.get("every-pair greedy")
        for name, r in res.items():
            rows.append({"orders": n, "method": name, "seconds": round(r.seconds, 2),
                         "load_offers": r.trucks, "saving_pct": round(r.saving_pct, 2),
                         "price_vs_every_pair_pct": round(100 * (r.cost / ref.cost - 1), 2) if ref else None})
            print(rows[-1], flush=True)
        if n == 1000:
            plot_bundles(res["fast"], str(HERE.parent / "docs" / "bundles_map.png"))

    small = []
    for n in (40, 60, 100):
        orders = generate_orders(n, seed=3)
        ex = optimise(orders, exhaustive=True)
        for name, r in (("every-pair greedy", bundle_exhaustive(orders)), ("greedy", bundle_orders(orders)),
                        ("fast", plan_fast(orders)), ("true optimum", ex)):
            small.append({"orders": n, "method": name, "seconds": round(r.seconds, 2), "load_offers": r.trucks,
                          "saving_pct": round(r.saving_pct, 2),
                          "price_vs_optimum_pct": round(100 * (r.cost / ex.cost - 1), 2)})
            print(small[-1], flush=True)

    (HERE / "results.json").write_text(json.dumps({"scale": rows, "small": small}, indent=1))
    t = ["Accuracy, on instances small enough to compute the true optimum:", "",
         "| shipments | method | runtime (s) | load offers | price saving | price above optimum |",
         "|---:|---|---:|---:|---:|---:|"]
    for r in small:
        t.append(f"| {r['orders']} | {r['method']} | {r['seconds']} | {r['load_offers']} | {r['saving_pct']}% | "
                 f"{r['price_vs_optimum_pct']:+.2f}% |")
    t += ["", "Speed at scale (the true optimum is out of reach here):", "",
          "| shipments | method | runtime (s) | load offers | price saving | price vs every-pair greedy |",
          "|---:|---|---:|---:|---:|---:|"]
    for r in rows:
        vs = "" if r["price_vs_every_pair_pct"] is None else f"{r['price_vs_every_pair_pct']:+.2f}%"
        t.append(f"| {r['orders']:,} | {r['method']} | {r['seconds']} | {r['load_offers']:,} | "
                 f"{r['saving_pct']}% | {vs} |")
    (HERE / "results.md").write_text("\n".join(t) + "\n")
    print("\n".join(t))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="500,1000,2000")
    ap.add_argument("--max-every-pair", type=int, default=2000)
    a = ap.parse_args()
    run([int(s) for s in a.sizes.split(",")], a.max_every_pair)
