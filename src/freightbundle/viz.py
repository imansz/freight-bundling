"""Static map of bundles (no basemap tiles needed)."""

from __future__ import annotations

import h3
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from .bundler import Result  # noqa: E402
from .candidates import corridor  # noqa: E402
from .data import HUBS  # noqa: E402


def plot_bundles(res: Result, path: str, top: int = 6) -> None:
    fig, ax = plt.subplots(figsize=(9, 8), dpi=130)
    multi = sorted((b for b in res.bundles if len(b.orders) > 1),
                   key=lambda b: -len(b.orders) * b.distance_km)
    singles = [b for b in res.bundles if len(b.orders) == 1]

    for b in singles:
        o = b.orders[0]
        ax.plot([o.origin[1], o.destination[1]], [o.origin[0], o.destination[0]],
                color="#bbbbbb", lw=0.4, alpha=0.5, zorder=1)

    # Shade the H3 corridor of the longest-running order in each top bundle.
    cmap = plt.get_cmap("tab10")
    for n, b in enumerate(multi[:top]):
        col = cmap(n % 10)
        lead = max(b.orders, key=lambda o: abs(o.origin[0] - o.destination[0]) + abs(o.origin[1] - o.destination[1]))
        for c in corridor(lead.origin, lead.destination, 3, 1):
            ring = h3.cell_to_boundary(c)
            ax.fill([p[1] for p in ring], [p[0] for p in ring], color=col, alpha=0.06, lw=0, zorder=0)
        pts = [o.origin if k == "P" else o.destination for k, o in b.route]
        ax.plot([p[1] for p in pts], [p[0] for p in pts], "-", color=col, lw=1.8, zorder=3)
        for (k, _), p in zip(b.route, pts):
            ax.plot(p[1], p[0], "^" if k == "P" else "v", color=col, ms=5, zorder=4)

    for name, lat, lng, _ in HUBS:
        ax.plot(lng, lat, "o", color="black", ms=2, zorder=5)
        ax.annotate(name, (lng, lat), fontsize=6, xytext=(2, 2), textcoords="offset points")

    s = res.summary()
    ax.set_title(f"{s['orders']} shipments -> {s['load_offers']} load offers, carrier price -{s['saving_pct']}% "
                 f"(top {min(top, len(multi))} bundles highlighted)", fontsize=10)
    ax.set_xlabel("longitude")
    ax.set_ylabel("latitude")
    ax.set_aspect(1.5)
    ax.text(0.01, 0.01, "▲ pickup  ▼ drop  · shaded: H3 corridor (res 3, 1 ring)\ngrey: shipments offered on their own",
            transform=ax.transAxes, fontsize=7, va="bottom")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
