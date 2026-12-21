# freightbundle

**Bundle European part-load freight onto shared trucks, using Uber's H3 hexagonal grid to find which orders are worth combining.**

![1,000 synthetic orders bundled by the optimiser](docs/bundles_map.png)

Road freight in Europe runs with a lot of empty space: many trucks leave half full or drive home empty. A freight platform that sees thousands of part-load orders a day can save money and CO2 by putting several orders on one truck. The hard part is scale: there are n²/2 pairs of orders to check, and checking a pair means solving a small routing problem with capacity, time windows and detour limits.

This repository is a clean-room re-implementation of an approach I worked on as a data scientist at a European freight platform. All data here is synthetic; no company code or data is used.

**[Interactive explainer](docs/explainer/index.html)**: seven steps on a map, from raw orders to the optimal plan, with live KPIs. Serve it with `python -m http.server -d docs/explainer`.

## The idea

1. **Index every order on the H3 grid.** Origins and destinations are mapped to hexagons. H3 cells have near-equal area across Europe and six equidistant neighbours, so "within k rings" is a near-circular neighbourhood, unlike a lat/lng grid whose cells shrink towards the north.
2. **Generate candidate pairs only where bundling can pay off.** Three kinds of pair:
   - *co-loading*: origins and destinations in neighbouring hexagons (same lane);
   - *corridor*: one order's pickup and drop both lie in the H3 corridor of another order's route (`grid_path_cells` widened by k rings, wider for longer trips since their detour budget is larger);
   - *chaining*: one order's destination is near another's origin, so the truck takes a paying load instead of driving back empty.
3. **Route each candidate exactly.** A bundle has at most three orders (six stops), so we enumerate every stop order that respects pickup-before-drop (90 sequences for three orders) and keep the cheapest one that meets:
   - truck capacity (24 t, 13.6 loading metres);
   - pickup time windows and a waiting limit;
   - a per-order detour limit (35%);
   - **EU driver hours** (Regulation 561/2006, simplified): a 45 min break after 4.5 h driving and an 11 h rest after 9 h.
4. **Greedy merge** (Clarke-Wright style): walk pairs by saving and merge whenever the combined route is legal and cheaper. Fast and explainable.
5. **Optimise** (set partitioning): every routed bundle (singles, pairs, triples) is a column; a mixed-integer program solved with HiGHS picks the cheapest set that carries every order exactly once. Heuristics keep it fast:
   - only H3 candidate pairs, and triples only from each order's 6 best partners;
   - greedy's bundles added as columns, so the optimiser is never worse than greedy;
   - independent components solved separately;
   - **LP-and-fix** for big components: solve the LP relaxation, fix the bundles it already picks, then solve the small MIP that is left; the LP value is a valid lower bound, so the reported gap is honest.

## Road distances

By default distances are great-circle × 1.25 at 65 km/h. `OSRMDistances` swaps in real road distances and drive times from an [OSRM](https://project-osrm.org) server: points are snapped to H3 cells (resolution 7, ~1.4 km) so nearby addresses share a cache entry, answers are kept in SQLite, and missing legs are fetched in batched `table` requests. Car durations are slowed by 20% for trucks.

```python
from freightbundle import OSRMDistances, RouteRules, optimise
rules = RouteRules(distances=OSRMDistances(base_url="http://localhost:5000"))
result = optimise(orders, rules=rules)
```

The public demo server works for small tests (Rotterdam→Munich: 840 km, 10.6 h); run your own for real volumes (see `distances.py` for the Docker commands).

## KPIs

`result.kpis()` reports trucks, orders per truck, cost and saving, truck km and km saved, CO2 saved (assumed 0.85 kg per truck-km), weight and floor fill (tonne-km and loading-metre-km carried over capacity × km), empty km share, and the average extra km each order rides.

## Results

Synthetic orders from a gravity model over 40 European freight hubs, five-day horizon, 1.60 EUR/km plus 120 EUR per truck dispatched, driver-hours rules on. "greedy-exhaustive" routes every pair of orders.

| orders | method | pairs routed | runtime (s) | trucks | cost saving | vs greedy-exhaustive | MIP gap |
|---:|---|---:|---:|---:|---:|---:|---:|
| 500 | greedy-exhaustive | 124,750 | 4.8 | 209 | 37.2% | 100% | |
| 500 | greedy (H3) | 17,137 | 0.8 | 211 | 35.1% | 94% | |
| 500 | optimal (H3) | 17,137 | 1.6 | 203 | 36.6% | 98% | 0.13% |
| 1,000 | greedy-exhaustive | 499,500 | 19.5 | 378 | 43.6% | 100% | |
| 1,000 | greedy (H3) | 68,065 | 3.2 | 384 | 41.7% | 96% | |
| 1,000 | optimal (H3) | 68,065 | 5.8 | 382 | 43.2% | 99% | 0.57% |
| 2,000 | greedy-exhaustive | 1,999,000 | 78.3 | 731 | 48.8% | 100% | |
| 2,000 | greedy (H3) | 281,626 | 12.5 | 736 | 47.3% | 97% | |
| 2,000 | optimal (H3) | 281,626 | 34.2 | 736 | 48.9% | 100% | 0.52% |

At 2,000 orders the H3 optimiser routes 14% of the pairs and beats greedy over every pair, in less than half the time. The heuristics took the optimiser from 158 s to 6 s at 1,000 orders.

On small instances we can afford the true optimum (every pair and every triple):

| orders | greedy (H3) | optimal (H3) | true optimum |
|---:|---:|---:|---:|
| 40 | 9.7% (71%) | 11.7% (85%) | 13.6% |
| 60 | 17.5% (84%) | 19.1% (92%) | 20.8% |

Percentages are cost savings; brackets give the share of the optimum's saving. Full output: [`benchmarks/results.md`](benchmarks/results.md). Reproduce with `python benchmarks/run_benchmark.py`.

Savings grow with volume because denser networks offer more matches, which is the economic case for a freight marketplace. The absolute numbers depend on the synthetic data and cost model; the comparison between methods is the point.

## Usage

```bash
pip install -e ".[dev]"
freightbundle generate 1000 -o orders.csv
freightbundle bundle orders.csv --plot map.png --json bundles.json      # greedy
freightbundle bundle orders.csv --optimise                              # MIP
freightbundle bundle orders.csv --optimise --osrm http://localhost:5000 # road distances
freightbundle bundle orders.csv --exhaustive                            # slow baseline
pytest
```

```python
from freightbundle import generate_orders, bundle_orders, optimise

orders = generate_orders(1000)
greedy = bundle_orders(orders)
best = optimise(orders)
print(best.summary(), best.kpis())
```

## Layout

| file | what it does |
|---|---|
| `src/freightbundle/candidates.py` | H3 lane, corridor and chaining index; exhaustive baseline |
| `src/freightbundle/routing.py` | exact best route for a small bundle; driver timeline; route KPIs |
| `src/freightbundle/drivers.py` | EU driver-hours clock (breaks, daily rests) |
| `src/freightbundle/distances.py` | straight-line and OSRM road distances, H3-snapped SQLite cache |
| `src/freightbundle/bundler.py` | savings-based greedy merge, results and KPIs |
| `src/freightbundle/optimize.py` | set-partitioning MIP with the speed-up heuristics |
| `src/freightbundle/data.py` | synthetic gravity-model orders, CSV in and out |
| `src/freightbundle/viz.py` | static map of bundles with their H3 corridors |
| `docs/explainer/` | interactive step-by-step explainer (`examples/explainer_data.py` builds its data) |

## Simplifications and next steps

- Driver rules are simplified: no 10 h extension days, reduced rests, split breaks or weekly limits.
- Only pickup windows; delivery windows and trailer types (reefer, tautliner) would be the next constraints.
- Bundles hold up to three orders; larger ones would need column generation instead of enumeration.
- Candidate scoring could be learned: a model that predicts which H3 lane pairs historically produce good bundles would prune further than fixed rings.

## License

MIT
