"""Compare H3 candidate generation against routing every pair.

Usage: python benchmarks/run_benchmark.py [--max-exhaustive 2000]
Writes benchmarks/results.md and docs/bundles_map.png.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from freightbundle import H3Config, bundle_exhaustive, bundle_orders, generate_orders, h3_pairs
from freightbundle.viz import plot_bundles

HERE = Path(__file__).resolve().parent


def run(max_exhaustive: int) -> None:
    rows = []
    for n in (250, 500, 1000, 2000, 5000, 10000):
        orders = generate_orders(n, seed=7)
        fast = bundle_orders(orders)
        full = bundle_exhaustive(orders) if n <= max_exhaustive else None
        rows.append((n, fast, full))
        print(n, fast.summary(), full.summary() if full else "-")
        if n == 1000:
            (HERE.parent / "docs").mkdir(exist_ok=True)
            plot_bundles(fast, str(HERE.parent / "docs" / "bundles_map.png"))

    lines = [
        "| orders | method | pairs routed | runtime (s) | trucks | cost saving | share of exhaustive saving |",
        "|---:|---|---:|---:|---:|---:|---:|",
    ]
    for n, fast, full in rows:
        if full:
            lines.append(f"| {n:,} | exhaustive | {full.pairs_considered:,} | {full.seconds:.1f} | "
                         f"{full.trucks:,} | {full.saving_pct:.1f}% | 100% |")
        share = f"{100 * fast.saving_pct / full.saving_pct:.0f}%" if full else "n/a"
        lines.append(f"| {n:,} | H3 | {fast.pairs_considered:,} | {fast.seconds:.1f} | "
                     f"{fast.trucks:,} | {fast.saving_pct:.1f}% | {share} |")

    # Ring sweep at n=1000: the speed/quality knob.
    orders = generate_orders(1000, seed=7)
    full = next(f for n, _, f in rows if n == 1000)
    sweep = ["", "Corridor width sweep (1,000 orders):", "",
             "| corridor rings | pairs routed | runtime (s) | cost saving | share of exhaustive |",
             "|---:|---:|---:|---:|---:|"]
    for k in (0, 1, 2, 3):
        cfg = H3Config(corridor_rings=k)
        r = bundle_orders(orders, candidate_fn=lambda os, c=cfg: h3_pairs(os, c))
        share = f"{100 * r.saving_pct / full.saving_pct:.0f}%" if full else "n/a"
        sweep.append(f"| {k} | {r.pairs_considered:,} | {r.seconds:.1f} | {r.saving_pct:.1f}% | {share} |")

    (HERE / "results.md").write_text("\n".join(lines + sweep) + "\n")
    print("\n".join(lines + sweep))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-exhaustive", type=int, default=2000)
    run(ap.parse_args().max_exhaustive)
