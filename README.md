# freightbundle

**Bundle European part-load freight onto shared trucks, using Uber's H3 hexagonal grid to find which orders are worth combining.**

![1,000 synthetic orders bundled onto 388 trucks](docs/bundles_map.png)

Road freight in Europe runs with a lot of empty space: many trucks leave half full or drive home empty. A freight platform that sees thousands of part-load orders a day can save money and CO2 by putting several orders on one truck. The hard part is scale: there are n²/2 pairs of orders to check, and checking a pair means solving a small routing problem with capacity, time windows and detour limits.

This repository is a clean-room re-implementation of an approach I worked on as a data scientist at a European freight platform. All data here is synthetic; no company code or data is used.

## The idea

1. **Index every order on the H3 grid.** Origins and destinations are mapped to hexagons. H3 cells have near-equal area across Europe and six equidistant neighbours, so "within k rings" is a near-circular neighbourhood, unlike a lat/lng grid whose cells shrink towards the north.
2. **Generate candidate pairs only where bundling can pay off.** Three kinds of pair:
   - *co-loading*: origins and destinations in neighbouring hexagons (same lane);
   - *corridor*: one order's pickup and drop both lie in the H3 corridor of another order's route (`grid_path_cells` widened by k rings), e.g. Madrid→Hamburg picks up Paris→Hamburg on the way;
   - *chaining*: one order's destination is near another's origin, so the truck takes a paying load instead of driving back empty.
3. **Route each candidate pair exactly.** A bundle has at most three orders (six stops), so we enumerate every stop order that respects pickup-before-drop (90 sequences for three orders) and keep the cheapest one that meets truck capacity (24 t, 13.6 loading metres), pickup time windows, a waiting limit and a per-order detour limit.
4. **Merge greedily by savings** (Clarke-Wright style): sort pairs by the money saved by sharing a truck, then merge the bundles they belong to whenever a feasible route exists and the total cost falls.

## Results

Synthetic orders from a gravity model over 40 European freight hubs, five-day planning horizon, 1.60 EUR/km plus 120 EUR per truck dispatched. "Exhaustive" runs the same heuristic but routes every pair of orders.

| orders | method | pairs routed | runtime (s) | trucks | cost saving | share of exhaustive saving |
|---:|---|---:|---:|---:|---:|---:|
| 500 | exhaustive | 124,750 | 2.6 | 205 | 37.1% | 100% |
| 500 | H3 | 11,226 | 0.4 | 207 | 32.5% | 88% |
| 1,000 | exhaustive | 499,500 | 10.7 | 379 | 43.4% | 100% |
| 1,000 | H3 | 45,846 | 1.4 | 388 | 39.1% | 90% |
| 2,000 | exhaustive | 1,999,000 | 51.7 | 723 | 48.9% | 100% |
| 2,000 | H3 | 186,506 | 6.6 | 732 | 46.0% | 94% |
| 10,000 | H3 | 4,641,040 | 187 | 3,426 | 55.4% | (too slow to compare) |

H3 routes about 9% of the pairs and keeps 88–94% of the saving. The corridor width is the speed-quality knob:

| corridor rings | pairs routed | cost saving | share of exhaustive |
|---:|---:|---:|---:|
| 0 | 34,262 | 29.8% | 69% |
| 1 (default) | 45,846 | 39.1% | 90% |
| 2 | 62,157 | 41.4% | 95% |
| 3 | 83,530 | 42.0% | 97% |

Full output: [`benchmarks/results.md`](benchmarks/results.md). Reproduce with `python benchmarks/run_benchmark.py` (about 5 minutes on a laptop).

Savings grow with volume because denser networks offer more matches, which is the economic case for a freight marketplace. The absolute numbers depend on the synthetic data and cost model; the comparison between methods is the point.

## Usage

```bash
pip install -e ".[dev]"
freightbundle generate 1000 -o orders.csv
freightbundle bundle orders.csv --plot map.png --json bundles.json
freightbundle bundle orders.csv --exhaustive   # slow baseline
pytest
```

```python
from freightbundle import generate_orders, bundle_orders, H3Config, h3_pairs

orders = generate_orders(1000)
result = bundle_orders(orders, candidate_fn=lambda os: h3_pairs(os, H3Config(corridor_rings=2)))
print(result.summary())
```

## Layout

| file | what it does |
|---|---|
| `src/freightbundle/candidates.py` | H3 lane, corridor and chaining index; exhaustive baseline |
| `src/freightbundle/routing.py` | exact best route for a small bundle under capacity, time-window, waiting and detour rules |
| `src/freightbundle/bundler.py` | savings-based greedy merge and cost summary |
| `src/freightbundle/data.py` | synthetic gravity-model orders, CSV in and out |
| `src/freightbundle/viz.py` | map of bundles with their H3 corridors |

## Simplifications and next steps

- Distances are great-circle × 1.25. A routing engine (OSRM, Valhalla) would give road distances and drive times.
- No driver hours rules (EU 561/2006), delivery windows or trailer types yet.
- The greedy merge is a heuristic; an exact set-partitioning model (MIP) over the generated candidates would show how far from optimal it is.
- Candidate scoring could be learned: a model that predicts which H3 lane pairs historically produce good bundles would prune further than fixed rings.

## License

MIT
