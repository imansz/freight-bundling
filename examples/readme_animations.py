"""Render docs/anim/before_after.gif from a real run of the package.

    python examples/readme_animations.py

40 synthetic shipments around 20 western-European hubs, planned with
``plan_fast``: each shipment driven alone (left) next to the bundled load
offers (right), with km and carrier price counting up as the trucks drive.
"""

from __future__ import annotations

import json
from pathlib import Path

import h3
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection, PolyCollection
from PIL import Image

from freightbundle import (
    RouteRules,
    Truck,
    generate_orders,
    plan_fast,
)
from freightbundle.data import HUBS

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "anim"
EUROPE = json.loads((ROOT / "docs" / "anim" / "europe.json").read_text())
REGION = {"Rotterdam", "Antwerp", "Duisburg", "Cologne", "Frankfurt", "Paris", "Lille",
          "Hamburg", "Munich", "Stuttgart", "Lyon", "Milan", "Brussels", "Amsterdam",
          "Nuremberg", "Leipzig", "Berlin", "Prague", "Zurich", "Bremen"}
HUB_SUBSET = [h for h in HUBS if h[0] in REGION]

BG, LAND, COAST = "#0a2540", "#10325a", "#2b5b8c"
SKY, PINK, WHITE, MUTE = "#8fd3ff", "#ff5c8a", "#ffffff", "#9fb6cf"
FPS = 15
W, H = 960, 540
KX = np.cos(np.radians(50))


def xy(p):
    """(lat, lng) -> plot coordinates (equirectangular around 50N)."""
    return (p[1] * KX, p[0])


def ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def phase(t, a, b):
    return ease((t - a) / (b - a))


def new_fig():
    fig = plt.figure(figsize=(W / 100, H / 100), dpi=100, facecolor=BG)
    return fig


def map_axes(fig, rect, extent):
    ax = fig.add_axes(rect)
    ax.set_facecolor(BG)
    # grow the extent so it fills the axes exactly at equal aspect
    x0, x1, y0, y1 = extent[0] * KX, extent[1] * KX, extent[2], extent[3]
    want = (rect[2] * W) / (rect[3] * H)
    if (x1 - x0) / (y1 - y0) < want:
        pad = ((y1 - y0) * want - (x1 - x0)) / 2
        x0, x1 = x0 - pad, x1 + pad
    else:
        pad = ((x1 - x0) / want - (y1 - y0)) / 2
        y0, y1 = y0 - pad, y1 + pad
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal", adjustable="box", anchor="C")
    ax.axis("off")
    polys = [[xy(p) for p in poly] for poly in EUROPE]
    ax.add_collection(PolyCollection(polys, facecolors=LAND, edgecolors=COAST, linewidths=0.6))
    return ax


def grab(fig):
    fig.canvas.draw()
    buf = np.asarray(fig.canvas.buffer_rgba())[:, :, :3]
    return Image.fromarray(buf.copy())


def save_gif(frames, path):
    picks = [frames[int(i * (len(frames) - 1) / 5)] for i in range(6)]
    sheet = Image.new("RGB", (W, H * len(picks)))
    for i, f in enumerate(picks):
        sheet.paste(f, (0, H * i))
    pal = sheet.quantize(colors=128, method=Image.Quantize.MEDIANCUT)
    q = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]
    q[0].save(path, save_all=True, append_images=q[1:], duration=int(1000 / FPS), loop=0, disposal=1)
    print(path, f"{path.stat().st_size / 1e6:.1f} MB, {len(frames)} frames")


def counter(fig, big, small, color=WHITE, x=0.035, y=0.9):
    fig.text(x, y, big, color=color, fontsize=30, va="top", family="DejaVu Sans")
    fig.text(x, y - 0.085, small, color=MUTE, fontsize=12.5, va="top", family="DejaVu Sans")


def route_xy(b):
    return [xy(o.origin if k == "P" else o.destination) for k, o in b.route]


def arrows(ax, orders, alpha=1.0, color=WHITE, lw=1.1):
    segs = [[xy(o.origin), xy(o.destination)] for o in orders]
    ax.add_collection(LineCollection(segs, colors=color, linewidths=lw, alpha=alpha))
    pts = np.array([xy(o.origin) for o in orders])
    ax.scatter(pts[:, 0], pts[:, 1], s=9, color=color, alpha=alpha, zorder=3, linewidths=0)
    dst = np.array([xy(o.destination) for o in orders])
    ax.scatter(dst[:, 0], dst[:, 1], s=9, facecolor=BG, edgecolor=color, alpha=alpha, zorder=3, linewidths=0.9)


def hexes(orders, res=3):
    cells = set()
    for o in orders:
        cells.add(h3.latlng_to_cell(*o.origin, res))
        cells.add(h3.latlng_to_cell(*o.destination, res))
    return [[xy(p) for p in h3.cell_to_boundary(c)] for c in cells]


def partial_path(pts, f):
    """First fraction f of a polyline."""
    pts = np.array(pts)
    seg = np.hypot(*np.diff(pts, axis=0).T)
    total = seg.sum()
    if f >= 1 or total == 0:
        return pts, pts[-1]
    goal, acc, out = f * total, 0.0, [pts[0]]
    for i, s in enumerate(seg):
        if acc + s >= goal:
            p = pts[i] + (pts[i + 1] - pts[i]) * ((goal - acc) / s)
            out.append(p)
            return np.array(out), p
        out.append(pts[i + 1])
        acc += s
    return pts, pts[-1]


EXT = (-1.0, 15.5, 44.6, 54.2)


# -- variant 2: before / after -------------------------------------------------
def before_after(orders, plan, truck):
    alone_routes = [[xy(o.origin), xy(o.destination)] for o in orders]
    bundle_routes = [route_xy(b) for b in plan.bundles]
    alone_km, alone_cost = plan.baseline_km, plan.baseline_cost
    T = 10.0
    frames = []
    for k in range(int(T * FPS)):
        t = k / FPS
        f = phase(t, 0.8, 7.0)
        fig = new_fig()
        for side, (routes, label, km, cost, color) in enumerate([
            (alone_routes, "each shipment alone", alone_km, alone_cost, MUTE),
            (bundle_routes, "bundled into load offers", plan.km, plan.cost, PINK),
        ]):
            ax = map_axes(fig, [0.0 + 0.5 * side, 0.0, 0.5, 0.80], EXT)
            for r in routes:
                p, head = partial_path(r, f)
                ax.plot(p[:, 0], p[:, 1], color=color, lw=1.1 if side == 0 else 1.6, alpha=0.85)
                ax.scatter([head[0]], [head[1]], s=14, color=WHITE if side == 0 else PINK, zorder=4, linewidths=0)
            x = 0.04 + 0.5 * side
            fig.text(x, 0.95, f"{len(routes)} trucks", color=WHITE if side == 0 else PINK, fontsize=26, va="top")
            fig.text(x, 0.865, label, color=MUTE, fontsize=12, va="top")
            fig.text(x + 0.26, 0.95, f"{km * f:,.0f} km", color=WHITE, fontsize=15, va="top", ha="left")
            fig.text(x + 0.26, 0.895, f"\u20ac{cost * f:,.0f}", color=WHITE, fontsize=15, va="top", ha="left")
        fig.add_artist(plt.Line2D([0.5, 0.5], [0.04, 0.96], color="#ffffff30", lw=1))
        if t > 7.2:
            a = phase(t, 7.2, 7.8)
            fig.text(0.75, 0.08, f"\u2212{plan.saving_pct:.0f}% price  \u00b7  \u2212{100 * (1 - plan.km / alone_km):.0f}% km",
                     color=PINK, fontsize=17, ha="center", alpha=a,
                     bbox={"boxstyle": "round,pad=0.4", "fc": BG, "ec": PINK, "alpha": a})
        frames.append(grab(fig))
        plt.close(fig)
    return frames


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    truck, rules = Truck(), RouteRules()
    orders = generate_orders(40, seed=6, horizon_hours=48, hubs=HUB_SUBSET)
    save_gif(before_after(orders, plan_fast(orders, truck=truck, rules=rules), truck), OUT / "before_after.gif")


if __name__ == "__main__":
    main()
