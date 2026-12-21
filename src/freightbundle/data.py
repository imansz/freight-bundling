"""Synthetic European part-load orders.

No real shipper data is used anywhere in this repository. Orders are drawn
from a gravity model over major European freight hubs: big hubs send more,
and lanes between nearby hubs are busier than long ones.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np

from .geo import haversine_km
from .model import Order

# (name, lat, lng, relative freight weight)
HUBS: list[tuple[str, float, float, float]] = [
    ("Rotterdam", 51.92, 4.48, 10), ("Antwerp", 51.22, 4.40, 8), ("Hamburg", 53.55, 9.99, 8),
    ("Duisburg", 51.43, 6.76, 7), ("Frankfurt", 50.11, 8.68, 6), ("Munich", 48.14, 11.58, 5),
    ("Berlin", 52.52, 13.40, 5), ("Cologne", 50.94, 6.96, 5), ("Stuttgart", 48.78, 9.18, 4),
    ("Leipzig", 51.34, 12.37, 3), ("Nuremberg", 49.45, 11.08, 3), ("Bremen", 53.08, 8.80, 3),
    ("Paris", 48.86, 2.35, 7), ("Lyon", 45.76, 4.84, 4), ("Lille", 50.63, 3.06, 3),
    ("Marseille", 43.30, 5.37, 3), ("Milan", 45.46, 9.19, 6), ("Verona", 45.44, 10.99, 3),
    ("Bologna", 44.49, 11.34, 3), ("Turin", 45.07, 7.69, 3), ("Madrid", 40.42, -3.70, 5),
    ("Barcelona", 41.39, 2.17, 5), ("Valencia", 39.47, -0.38, 3), ("Vienna", 48.21, 16.37, 4),
    ("Linz", 48.31, 14.29, 2), ("Prague", 50.08, 14.44, 4), ("Brno", 49.20, 16.61, 2),
    ("Warsaw", 52.23, 21.01, 5), ("Poznan", 52.41, 16.93, 3), ("Wroclaw", 51.11, 17.04, 3),
    ("Lodz", 51.76, 19.46, 2), ("Budapest", 47.50, 19.04, 3), ("Bratislava", 48.15, 17.11, 2),
    ("Copenhagen", 55.68, 12.57, 3), ("Gothenburg", 57.71, 11.97, 3), ("Zurich", 47.38, 8.54, 3),
    ("Brussels", 50.85, 4.35, 3), ("Amsterdam", 52.37, 4.90, 4), ("Ljubljana", 46.06, 14.51, 1),
    ("Zagreb", 45.81, 15.98, 1),
]


def generate_orders(
    n: int,
    seed: int = 7,
    horizon_hours: float = 120.0,
    jitter_km: float = 20.0,
    hubs: list[tuple[str, float, float, float]] | None = None,
) -> list[Order]:
    rng = np.random.default_rng(seed)
    hubs = hubs or HUBS
    _names, lats, lngs, w = zip(*hubs)
    lats, lngs, w = np.array(lats), np.array(lngs), np.array(w, dtype=float)
    k = len(hubs)

    # Gravity model: flow ~ w_i * w_j / d_ij^1.2
    dist = np.array([[haversine_km(lats[i], lngs[i], lats[j], lngs[j]) for j in range(k)] for i in range(k)])
    with np.errstate(divide="ignore"):
        g = np.outer(w, w) / np.power(dist, 1.2)
    np.fill_diagonal(g, 0.0)
    g[dist < 80] = 0.0  # too short for road part-loads between hubs
    p = (g / g.sum()).ravel()

    lanes = rng.choice(k * k, size=n, p=p)
    jitter_deg = jitter_km / 111.0

    orders: list[Order] = []
    for idx, lane in enumerate(lanes):
        i, j = divmod(int(lane), k)
        o = (lats[i] + rng.normal(0, jitter_deg),
             lngs[i] + rng.normal(0, jitter_deg / math.cos(math.radians(lats[i]))))
        d = (lats[j] + rng.normal(0, jitter_deg),
             lngs[j] + rng.normal(0, jitter_deg / math.cos(math.radians(lats[j]))))
        weight = float(np.clip(rng.lognormal(mean=8.3, sigma=0.7), 300, 20_000))
        density = rng.uniform(0.7, 1.4)  # how bulky the goods are
        ldm = float(np.clip(weight / 24_000 * 13.6 * density, 0.4, 13.6))
        start = float(rng.uniform(0, horizon_hours - 8))
        width = float(rng.choice([4, 8, 12, 24, 48]))
        orders.append(Order(idx, (float(o[0]), float(o[1])), (float(d[0]), float(d[1])),
                            round(weight), round(ldm, 2), round(start, 1), round(start + width, 1)))
    return orders


FIELDS = ["id", "origin_lat", "origin_lng", "dest_lat", "dest_lng",
          "weight_kg", "ldm", "pickup_start", "pickup_end"]


def write_csv(orders: list[Order], path: str | Path) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        for o in orders:
            w.writerow([o.id, *o.origin, *o.destination, o.weight_kg, o.ldm, o.pickup_start, o.pickup_end])


def read_csv(path: str | Path) -> list[Order]:
    with open(path, newline="") as f:
        return [
            Order(int(r["id"]), (float(r["origin_lat"]), float(r["origin_lng"])),
                  (float(r["dest_lat"]), float(r["dest_lng"])), float(r["weight_kg"]),
                  float(r["ldm"]), float(r["pickup_start"]), float(r["pickup_end"]))
            for r in csv.DictReader(f)
        ]
