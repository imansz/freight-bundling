"""Speed and accuracy of each method against brute force.

Usage: python benchmarks/run_benchmark.py [--sizes 500,1000,2000,5000]
Writes benchmarks/results.md and benchmarks/results.json (used by the
explainer page) and docs/bundles_map.png.

Methods
-------
brute-force   route every pair exactly, greedy merge (greedy-exhaustive)
greedy        H3 candidate pairs, greedy merge
optimal-h3    H3 pairs + triples, set-partitioning MIP
fast          vectorised screen of every pair (H3 above 3,000 orders),
              exact routing of the survivors on all cores, pruned MIP
true optimum  every pair and every triple, MIP (small instances only)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from freightbundle import bundle_exhaustive, bundle_orders, generate_orders, optimise, plan_fast
from freightbundle.viz import plot_bundles

HERE = Path(__file__).resolve().parent


def run(sizes: list[int], max_brute: int) -> None:
    rows = []
    for n in sizes:
        orders = generate_orders(n, seed=7)
        res = {}
        if n <= max_brute:
            res["brute-force"] = bundle_exhaustive(orders)
        res["greedy"] = bundle_orders(orders)
        res["optimal-h3"] = optimise(orders, time_limit_s=120)
        res["fast"] = plan_fast(orders)
        ref = res.get("brute-force")
        for name, r in res.items():
            rows.append({"orders": n, "method": name, "seconds": round(r.seconds, 2),
                         "trucks": r.trucks, "saving_pct": round(r.saving_pct, 2),
                         "cost_vs_brute_pct": round(100 * (r.cost / ref.cost - 1), 2) if ref else None,
                         "weight_fill_pct": r.kpis()["weight_fill_pct"]})
            print(rows[-1], flush=True)
        if n == 1000:
            plot_bundles(res["fast"], str(HERE.parent / "docs" / "bundles_map.png"))

    small = []
    for n in (40, 60, 100):
        orders = generate_orders(n, seed=3)
        ex = optimise(orders, exhaustive=True)
        for name, r in (("brute-force", bundle_exhaustive(orders)), ("greedy", bundle_orders(orders)),
                        ("fast", plan_fast(orders)), ("true optimum", ex)):
            small.append({"orders": n, "method": name, "seconds": round(r.seconds, 2), "trucks": r.trucks,
                          "saving_pct": round(r.saving_pct, 2),
                          "cost_vs_optimum_pct": round(100 * (r.cost / ex.cost - 1), 2)})
            print(small[-1], flush=True)

    (HERE / "results.json").write_text(json.dumps({"scale": rows, "small": small}, indent=1))
    t = ["| orders | method | runtime (s) | trucks | cost saving | cost vs brute force |",
         "|---:|---|---:|---:|---:|---:|"]
    for r in rows:
        vs = "" if r["cost_vs_brute_pct"] is None else f"{r['cost_vs_brute_pct']:+.2f}%"
        t.append(f"| {r['orders']:,} | {r['method']} | {r['seconds']} | {r['trucks']:,} | {r['saving_pct']}% | {vs} |")
    t += ["", "Small instances, against the true optimum (every pair and triple):", "",
          "| orders | method | runtime (s) | trucks | cost saving | cost vs optimum |", "|---:|---|---:|---:|---:|---:|"]
    for r in small:
        t.append(f"| {r['orders']} | {r['method']} | {r['seconds']} | {r['trucks']} | {r['saving_pct']}% | "
                 f"{r['cost_vs_optimum_pct']:+.2f}% |")
    (HERE / "results.md").write_text("\n".join(t) + "\n")
    print("\n".join(t))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="500,1000,2000")
    ap.add_argument("--max-brute", type=int, default=2000)
    a = ap.parse_args()
    run([int(s) for s in a.sizes.split(",")], a.max_brute)
