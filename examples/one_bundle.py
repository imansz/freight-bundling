"""Build docs/animation/index.html: one real bundle, every stage of the pipeline.

    python examples/one_bundle.py

Two shipments (Rotterdam -> Munich, Antwerp -> Stuttgart) are routed with
OSRM road distances (router.project-osrm.org by default), checked in every
stop order, simulated under EU driver-hours rules and priced. The numbers
are injected into docs/animation/template.html. docs/anim/one_bundle.gif is
a screen recording of the result (docs/animation/record.js, Playwright).
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path

import h3

from freightbundle import (
    Order,
    OSRMDistances,
    RouteRules,
    Truck,
    best_route,
    generate_orders,
    plan_fast,
)
from freightbundle.routing import (
    _arrival_offsets,
    _matrices,
    _stop,
    break_even_km,
    bundle_cost,
    route_metrics,
    sequences,
    simulate,
    standalone_cost,
    timeline,
)

ROOT = Path(__file__).resolve().parents[1]
CITY = {"Rotterdam": (51.905, 4.466), "Antwerp": (51.236, 4.395),
        "Stuttgart": (48.776, 9.180), "Munich": (48.137, 11.575)}


def geometry(base, pts):
    s = ";".join(f"{lng},{lat}" for lat, lng in pts)
    url = f"{base}/route/v1/driving/{s}?overview=simplified&geometries=geojson"
    with urllib.request.urlopen(url, timeout=30) as r:
        coords = json.load(r)["routes"][0]["geometry"]["coordinates"]
    return [[round(x, 4), round(y, 4)] for x, y in coords]


def stop_orders(orders, truck, rules):
    """Every precedence-feasible stop order with each limit checked."""
    km, hrs = _matrices(orders, rules)
    name = {("P", 0): "Rotterdam", ("D", 0): "Munich", ("P", 1): "Antwerp", ("D", 1): "Stuttgart"}
    out = []
    for seq in sequences(2):
        st = [_stop(k, i) for k, i in seq]
        run, pos, w, ldm, maxw, maxl, det = 0.0, {}, 0.0, 0.0, 0.0, 0.0, {}
        for j, (k, i) in enumerate(seq):
            if j:
                run += km[st[j - 1]][st[j]]
            o = orders[i]
            if k == "P":
                pos[i] = run
                w, ldm = w + o.weight_kg, ldm + o.ldm
                maxw, maxl = max(maxw, w), max(maxl, ldm)
            else:
                det[i] = (run - pos[i]) / km[2 * i][2 * i + 1] - 1
                w, ldm = w - o.weight_kg, ldm - o.ldm
        legs = [hrs[st[j - 1]][st[j]] for j in range(1, len(st))]
        first = orders[seq[0][1]]
        starts, off = {first.pickup_start}, _arrival_offsets(legs, rules)
        for j, (k, i) in enumerate(seq):
            if k == "P" and j:
                t0 = orders[i].pickup_start - off[j]
                if first.pickup_start <= t0 <= first.pickup_end:
                    starts.add(t0)
        time_ok = any(simulate(orders, seq, legs, t0, rules) is not None for t0 in sorted(starts))
        out.append({"stops": [name[x] for x in seq], "km": round(run), "t": round(maxw / 1000, 1),
                    "ldm": round(maxl, 1), "detA": round(100 * det[0]), "detB": round(100 * det[1]),
                    "time": time_ok, "cost": round(truck.fixed_cost + truck.cost_per_km * run)})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--osrm", default="https://router.project-osrm.org")
    args = ap.parse_args()

    a = Order(1, CITY["Rotterdam"], CITY["Munich"], 9200, 5.6, 6, 14)
    b = Order(2, CITY["Antwerp"], CITY["Stuttgart"], 7400, 4.8, 7, 16)
    truck = Truck()
    rules = RouteRules(distances=OSRMDistances(args.osrm, cache_path=str(ROOT / ".osrm_cache.sqlite")))
    bundle = best_route([a, b], truck, rules)
    pts = [o.origin if k == "P" else o.destination for k, o in bundle.route]

    # H3 corridor of A at resolution 3, widened by one ring
    path = h3.grid_path_cells(h3.latlng_to_cell(*a.origin, 3), h3.latlng_to_cell(*a.destination, 3))
    corridor = set()
    for c in path:
        corridor |= set(h3.grid_disk(c, 1))
    hits = {h3.latlng_to_cell(*b.origin, 3), h3.latlng_to_cell(*b.destination, 3)}
    assert hits <= corridor, "B should lie in A's corridor"

    europe = json.loads((ROOT / "docs" / "anim" / "europe.json").read_text())
    big = plan_fast(generate_orders(2000, seed=7), truck=truck)

    data = {
        "route": [[k, o.id] for k, o in bundle.route],
        "km": bundle.distance_km,
        "timeline": timeline(bundle, rules),
        "metrics": route_metrics(bundle, rules),
        "alone": [standalone_cost(o, truck, rules) for o in (a, b)],
        "bundle": bundle_cost(bundle, truck),
        "direct": [rules.km(o.origin, o.destination) for o in (a, b)],
        "legs": [rules.km(pts[i], pts[i + 1]) for i in range(len(pts) - 1)],
        "geom": geometry(args.osrm, pts),
        "geomA": geometry(args.osrm, [a.origin, a.destination]),
        "geomB": geometry(args.osrm, [b.origin, b.destination]),
        "hexes": [{"b": [[round(x, 3), round(y, 3)] for x, y in h3.cell_to_boundary(c)],
                   "path": c in path, "hit": c in hits} for c in corridor],
        "orders": {"A": {"from": "Rotterdam", "to": "Munich", "t": 9.2, "ldm": 5.6, "o": a.origin, "d": a.destination},
                   "B": {"from": "Antwerp", "to": "Stuttgart", "t": 7.4, "ldm": 4.8, "o": b.origin, "d": b.destination}},
        "seqs2": stop_orders([a, b], truck, rules),
        "cells": {k: h3.latlng_to_cell(*v, 3) for k, v in CITY.items()},
        "pathlen": len(path),
        "breakeven": break_even_km([a, b], truck, rules),
        "land": [p for p in europe if any(45 < y < 55 and 0 < x < 16 for y, x in p)],
        "k2000": big.kpis(truck),
    }
    tpl = (ROOT / "docs" / "animation" / "template.html").read_text()
    out = ROOT / "docs" / "animation" / "index.html"
    out.write_text(tpl.replace("/*DATA*/", json.dumps(data, separators=(",", ":"))))
    print(out, f"bundle {bundle.distance_km:.0f} km, {bundle_cost(bundle, truck):.0f} EUR")


if __name__ == "__main__":
    main()
