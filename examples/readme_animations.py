"""Render the README animations (GIFs) from real runs of the package.

    python examples/readme_animations.py            # writes docs/anim/*.gif

Three variants, each from the same code the benchmarks use:

* funnel.gif     60 shipments: all pairs -> H3 candidates -> money-saving pairs -> load offers
* before_after.gif  40 shipments driven alone versus bundled
* greedy_vs_opt.gif 14 shipments: greedy merge, then the optimiser finds a cheaper plan
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import h3
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection, PolyCollection
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from explainer_data import HUB_SUBSET  # noqa: E402

from freightbundle import (  # noqa: E402
    RouteRules,
    Truck,
    bundle_orders,
    generate_orders,
    h3_pairs,
    optimise,
    plan_fast,
)
from freightbundle.bundler import score_pairs  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "anim"
EUROPE = json.loads((ROOT / "docs" / "explainer" / "europe.json").read_text())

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


# -- variant 1: the funnel ---------------------------------------------------
def funnel(orders, plan, cand, good):
    mids = {o.id: xy(((o.origin[0] + o.destination[0]) / 2, (o.origin[1] + o.destination[1]) / 2)) for o in orders}
    ids = [o.id for o in orders]
    allp = [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]]
    cand = {tuple(sorted(p)) for p in cand}
    good = {tuple(sorted(p)) for p in good}
    hx = hexes(orders)
    n = len(orders)
    T = 13.0
    frames = []
    for k in range(int(T * FPS)):
        t = k / FPS
        fig = new_fig()
        ax = map_axes(fig, [0.30, 0.0, 0.70, 1.0], EXT)
        if 3.0 <= t < 9.2:
            a = phase(t, 3.0, 3.8) * (1 - phase(t, 8.4, 9.2))
            ax.add_collection(PolyCollection(hx, facecolors=SKY, edgecolors=SKY, alpha=0.10 * a + 0.0, linewidths=0.6))
        ship_a = phase(t, 0.0, 1.0) * (1 - 0.9 * phase(t, 8.2, 9.0))
        arrows(ax, orders, alpha=max(0.06, ship_a))
        # pair web
        if 1.4 <= t < 9.0:
            grow = phase(t, 1.4, 2.6)
            drop1 = phase(t, 3.6, 4.6)
            drop2 = phase(t, 5.8, 6.8)
            fade = 1 - phase(t, 8.2, 9.0)
            m = int(len(allp) * grow)
            segs_all = [[mids[a], mids[b]] for a, b in allp[:m] if (a, b) not in cand]
            segs_c = [[mids[a], mids[b]] for a, b in allp[:m] if (a, b) in cand and (a, b) not in good]
            segs_g = [[mids[a], mids[b]] for a, b in allp[:m] if (a, b) in good]
            ax.add_collection(LineCollection(segs_all, colors=MUTE, linewidths=0.35, alpha=0.30 * (1 - drop1) * fade))
            ax.add_collection(LineCollection(segs_c, colors=SKY if drop1 > 0 else MUTE, linewidths=0.5,
                                             alpha=(0.30 + 0.25 * drop1) * (1 - drop2) * fade))
            ax.add_collection(LineCollection(segs_g, colors=PINK if drop2 > 0 else (SKY if drop1 > 0 else MUTE),
                                             linewidths=0.6 + 0.4 * drop2, alpha=(0.30 + 0.4 * drop1) * fade))
        # bundles
        if t >= 8.6:
            f = phase(t, 8.6, 10.6)
            for b in plan.bundles:
                if len(b.orders) < 2:
                    continue
                p, _ = partial_path(route_xy(b), f)
                ax.plot(p[:, 0], p[:, 1], color=PINK, lw=1.8, solid_capstyle="round", solid_joinstyle="round")
        # counter
        if t < 1.4:
            counter(fig, f"{n}", "shipments posted")
        elif t < 3.6:
            counter(fig, f"{len(allp):,}", "pairs could be combined")
        elif t < 5.8:
            counter(fig, f"{len(cand):,}", f"pairs left after H3 ({100 * len(cand) / len(allp):.0f}%)", SKY)
        elif t < 8.6:
            counter(fig, f"{len(good):,}", "pairs save money when routed", PINK)
        else:
            counter(fig, f"{n} \u2192 {plan.trucks}", "load offers", PINK)
            fig.text(0.035, 0.62, f"\u2212{plan.saving_pct:.0f}%", color=WHITE, fontsize=30, va="top")
            fig.text(0.035, 0.535, "carrier price", color=MUTE, fontsize=12.5, va="top")
        bars = [(len(allp), "all pairs", MUTE, 1.4), (len(cand), "after H3 filter", SKY, 3.6),
                (len(good), "save money when routed", PINK, 5.8)]
        for i, (v, lab, col, a0) in enumerate(bars):
            a = phase(t, a0, a0 + 0.6)
            if a <= 0:
                continue
            y = 0.40 - i * 0.105
            fig.add_artist(plt.Rectangle((0.035, y), 0.23 * v / len(allp) * a, 0.032, color=col, transform=fig.transFigure))
            fig.text(0.035, y - 0.012, f"{v:,}  {lab}", color=MUTE, fontsize=11, va="top")
        frames.append(grab(fig))
        plt.close(fig)
    return frames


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
                     bbox=dict(boxstyle="round,pad=0.4", fc=BG, ec=PINK, alpha=a))
        frames.append(grab(fig))
        plt.close(fig)
    return frames


# -- variant 3: greedy versus optimiser ---------------------------------------
def greedy_vs_opt(orders, greedy, opt, cand):
    ext = (min(o[1] for x in orders for o in (x.origin, x.destination)) - 1.3,
           max(o[1] for x in orders for o in (x.origin, x.destination)) + 1.3,
           min(o[0] for x in orders for o in (x.origin, x.destination)) - 0.8,
           max(o[0] for x in orders for o in (x.origin, x.destination)) + 0.8)
    hx = hexes(orders)
    mids = {o.id: xy(((o.origin[0] + o.destination[0]) / 2, (o.origin[1] + o.destination[1]) / 2)) for o in orders}
    gb = sorted([b for b in greedy.bundles if len(b.orders) > 1], key=lambda b: -sum(len(x.route) for x in [b]))
    ob = [b for b in opt.bundles if len(b.orders) > 1]
    T = 13.0
    frames = []
    for k in range(int(T * FPS)):
        t = k / FPS
        fig = new_fig()
        ax = map_axes(fig, [0.30, 0.02, 0.70, 0.96], ext)
        ha = phase(t, 1.2, 2.0) * (1 - phase(t, 4.0, 4.8))
        if ha > 0:
            ax.add_collection(PolyCollection(hx, facecolors=SKY, edgecolors=SKY, alpha=0.14 * ha, linewidths=0.8))
            segs = [[mids[a.id if hasattr(a, "id") else a], mids[b.id if hasattr(b, "id") else b]] for a, b in cand]
            ax.add_collection(LineCollection(segs, colors=SKY, linewidths=0.8, alpha=0.6 * ha))
        arrows(ax, orders, alpha=0.9 - 0.6 * phase(t, 4.0, 5.0), lw=1.3)
        # greedy bundles appear one by one
        for i, b in enumerate(gb):
            a0 = 4.2 + i * 0.45
            if t < a0:
                continue
            p, _ = partial_path(route_xy(b), phase(t, a0, a0 + 0.5))
            opt_on = phase(t, 8.0, 8.8)
            ax.plot(p[:, 0], p[:, 1], color=SKY, lw=2.2 - 1.2 * opt_on, alpha=1 - 0.65 * opt_on,
                    ls=(0, (4, 3)) if opt_on > 0.5 else "-")
        for i, b in enumerate(ob):
            a0 = 8.4 + i * 0.35
            if t < a0:
                continue
            p, _ = partial_path(route_xy(b), phase(t, a0, a0 + 0.6))
            ax.plot(p[:, 0], p[:, 1], color=PINK, lw=2.6, solid_capstyle="round")
        # numbers
        if t < 4.2:
            counter(fig, f"{len(orders)} shipments", f"{len(cand)} candidate pairs on the H3 grid" if t > 1.2 else "posted")
        else:
            gm = phase(t, 4.2, 4.2 + 0.45 * len(gb))
            fig.text(0.035, 0.9, "greedy", color=SKY, fontsize=13, va="top")
            fig.text(0.035, 0.84, f"{greedy.trucks} offers", color=SKY, fontsize=26, va="top", alpha=0.35 + 0.65 * gm)
            fig.text(0.035, 0.76, f"\u2212{greedy.saving_pct:.0f}% price", color=SKY, fontsize=15, va="top", alpha=0.35 + 0.65 * gm)
            if t > 8.0:
                a = phase(t, 8.0, 8.8)
                fig.text(0.035, 0.6, "optimiser", color=PINK, fontsize=13, va="top", alpha=a)
                fig.text(0.035, 0.54, f"{opt.trucks} offers", color=PINK, fontsize=26, va="top", alpha=a)
                fig.text(0.035, 0.46, f"\u2212{opt.saving_pct:.0f}% price", color=PINK, fontsize=15, va="top", alpha=a)
                fig.text(0.035, 0.35, f"{100 * (1 - opt.cost / greedy.cost):.0f}% cheaper than greedy", color=WHITE,
                         fontsize=12.5, va="top", alpha=phase(t, 10.0, 10.6))
        frames.append(grab(fig))
        plt.close(fig)
    return frames


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["funnel", "before_after", "greedy_vs_opt"])
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    truck, rules = Truck(), RouteRules()

    orders = generate_orders(60, seed=6, horizon_hours=48, hubs=HUB_SUBSET)
    plan = plan_fast(orders, truck=truck, rules=rules)
    if args.only in (None, "funnel"):
        cand = [(a.id, b.id) for a, b in h3_pairs(orders)]
        good = [(s.a.id, s.b.id) for s in score_pairs(orders, list(h3_pairs(orders)), truck, rules)]
        save_gif(funnel(orders, plan, cand, good), OUT / "funnel.gif")
    if args.only in (None, "before_after"):
        mid = generate_orders(40, seed=6, horizon_hours=48, hubs=HUB_SUBSET)
        save_gif(before_after(mid, plan_fast(mid, truck=truck, rules=rules), truck), OUT / "before_after.gif")
    if args.only in (None, "greedy_vs_opt"):
        small = generate_orders(14, seed=17, horizon_hours=24, hubs=HUB_SUBSET)
        greedy = bundle_orders(small, truck=truck, rules=rules)
        opt = optimise(small, truck=truck, rules=rules, exhaustive=True)
        cand = [(a.id, b.id) for a, b in h3_pairs(small)]
        save_gif(greedy_vs_opt(small, greedy, opt, cand), OUT / "greedy_vs_opt.gif")


if __name__ == "__main__":
    main()
