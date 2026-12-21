"""Compare candidate generation and solvers.

Usage: python benchmarks/run_benchmark.py [--max-exhaustive 2000]
Writes benchmarks/results.md and docs/bundles_map.png.

Methods
-------
greedy-exhaustive  route every pair, greedy merge (slow baseline)
greedy             H3 candidate pairs, greedy merge
optimal-h3         H3 pairs + top-k triples, set-partitioning MIP (HiGHS)
optimal-exhaustive every pair and every triple, MIP: the true optimum for
                   bundles of up to three orders (small instances only)
"""

from __future__ import annotations

import argparse
from pathlib import Path

from freightbundle import bundle_exhaustive, bundle_orders, generate_orders, optimise
from freightbundle.viz import plot_bundles

HERE = Path(__file__).resolve().parent


def row(n, r, ref=None):
    share = f"{100 * r.saving_pct / ref.saving_pct:.0f}%" if ref else "n/a"
    gap = f"{r.stats['gap_pct']:.2f}%" if "gap_pct" in r.stats else ""
    return (f"| {n:,} | {r.method} | {r.pairs_considered:,} | {r.seconds:.1f} | {r.trucks:,} | "
            f"{r.saving_pct:.1f}% | {share} | {gap} | {r.kpis()['weight_fill_pct']:.0f}% |")


def run(max_exhaustive: int, sizes: list[int]) -> None:
    head = ["| orders | method | pairs routed | runtime (s) | trucks | cost saving | vs greedy-exhaustive | MIP gap | weight fill |",
            "|---:|---|---:|---:|---:|---:|---:|---:|---:|"]
    lines = list(head)
    for n in sizes:
        orders = generate_orders(n, seed=7)
        full = bundle_exhaustive(orders) if n <= max_exhaustive else None
        fast = bundle_orders(orders)
        opt = optimise(orders, time_limit_s=120)
        for r in (full, fast, opt):
            if r is not None:
                lines.append(row(n, r, full))
                print(r.summary(), flush=True)
        if n == 1000:
            plot_bundles(opt, str(HERE.parent / "docs" / "bundles_map.png"))

    small = ["", "Small instances, against the true optimum (every pair and triple):", "",
             "| orders | method | runtime (s) | trucks | cost saving | share of optimum saving |",
             "|---:|---|---:|---:|---:|---:|"]
    for n in (40, 60):
        orders = generate_orders(n, seed=3)
        ex = optimise(orders, exhaustive=True)
        for r in (bundle_orders(orders), optimise(orders), ex):
            small.append(f"| {n} | {r.method} | {r.seconds:.2f} | {r.trucks} | {r.saving_pct:.1f}% | "
                         f"{100 * r.saving_pct / ex.saving_pct:.0f}% |")
    text = "\n".join(lines + small) + "\n"
    (HERE / "results.md").write_text(text)
    print(text)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-exhaustive", type=int, default=2000)
    ap.add_argument("--sizes", default="500,1000,2000,5000")
    a = ap.parse_args()
    run(a.max_exhaustive, [int(s) for s in a.sizes.split(",")])
