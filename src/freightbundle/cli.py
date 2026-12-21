"""Command-line entry point: `freightbundle`."""

from __future__ import annotations

import argparse
import json

from .bundler import bundle_exhaustive, bundle_orders
from .candidates import H3Config, h3_pairs
from .distances import OSRMDistances
from .drivers import DriverRules
from .optimize import optimise
from .routing import RouteRules
from .data import generate_orders, read_csv, write_csv


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="freightbundle", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="write synthetic orders to CSV")
    g.add_argument("n", type=int)
    g.add_argument("-o", "--out", default="orders.csv")
    g.add_argument("--seed", type=int, default=7)

    b = sub.add_parser("bundle", help="bundle orders from a CSV")
    b.add_argument("csv")
    b.add_argument("--exhaustive", action="store_true", help="route every pair (slow baseline)")
    b.add_argument("--corridor-rings", type=int, default=1)
    b.add_argument("--optimise", action="store_true", help="solve the set-partitioning MIP after greedy")
    b.add_argument("--fast", action="store_true", help="fast pipeline: screened pairs + pruned MIP (seconds)")
    b.add_argument("--osrm", metavar="URL", help="use road distances from this OSRM server, e.g. http://localhost:5000")
    b.add_argument("--no-driver-rules", action="store_true", help="ignore EU driver hours")
    b.add_argument("--plot", help="save a map of the bundles to this PNG")
    b.add_argument("--json", help="write bundles to this JSON file")

    a = p.parse_args(argv)
    if a.cmd == "generate":
        write_csv(generate_orders(a.n, seed=a.seed), a.out)
        print(f"wrote {a.n} orders to {a.out}")
        return

    orders = read_csv(a.csv)
    rules = RouteRules(
        drivers=DriverRules(enabled=not a.no_driver_rules),
        **({"distances": OSRMDistances(base_url=a.osrm)} if a.osrm else {}),
    )
    cfg = H3Config(corridor_rings=a.corridor_rings)
    cands = lambda os: h3_pairs(os, cfg)  # noqa: E731
    if a.exhaustive:
        res = bundle_exhaustive(orders, rules=rules)
    elif a.fast:
        from .fast import plan_fast

        res = plan_fast(orders, rules=rules, config=cfg)
    elif a.optimise:
        res = optimise(orders, candidate_fn=cands, rules=rules)
    else:
        res = bundle_orders(orders, candidate_fn=cands, rules=rules)
    print(json.dumps({"summary": res.summary(), "kpis": res.kpis(rules=rules)}, indent=2))

    if a.json:
        out = [
            {"orders": list(bd.ids), "km": round(bd.distance_km, 1),
             "stops": [f"{k}{o.id}" for k, o in bd.route]}
            for bd in sorted(res.bundles, key=lambda x: -len(x.orders))
        ]
        with open(a.json, "w") as f:
            json.dump(out, f, indent=1)
    if a.plot:
        from .viz import plot_bundles

        plot_bundles(res, a.plot)
        print(f"map saved to {a.plot}")


if __name__ == "__main__":
    main()
