# freightbundle

**Bundle European part-load freight onto shared trucks, using Uber's H3 hexagonal grid to find which orders are worth combining.**

![1,000 synthetic orders bundled by the optimiser](docs/bundles_map.png)

Road freight in Europe runs with a lot of empty space: many trucks leave half full or drive home empty. A freight platform that sees thousands of part-load orders a day can save money and CO2 by putting several orders on one truck. The hard part is scale: there are n²/2 pairs of orders to check, and checking a pair means solving a small routing problem with capacity, time windows and detour limits.

This repository is a clean-room re-implementation of an approach I worked on as a data scientist at a European freight platform. All data here is synthetic; no company code or data is used.

**[Interactive explainer](docs/explainer/index.html)**: eight steps on a map, from raw orders to the optimal plan, with live KPIs, merge playback, clickable trucks and a speed-versus-accuracy chart. Serve it with `python -m http.server -d docs/explainer`.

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

## Fast mode

`plan_fast(orders)` plans 1,000 orders in about 2 s and 2,000 in about 5 s:

1. **Screen every pair at once with numpy.** For all n²/2 pairs (in chunks; above 3,000 orders, only H3 candidate pairs) compute the six stop orders' distances, capacity and detour limits exactly, and time windows with an approximate driver clock. Pairs that cannot save money are dropped.
2. **Keep each order's 12 most promising partners** and route only those exactly, in parallel on all CPU cores, abandoning any stop order as soon as it passes the break-even distance.
3. **Pruned optimiser:** triples from each order's best partners, each order's 20 best bundles as columns, LP-and-fix, a 3 s time limit.

Every bundle in the final plan is still routed and checked exactly; the screen can only miss bundles, never accept an illegal one.

## Results

Synthetic orders from a gravity model over 40 European freight hubs, five-day horizon, 1.60 EUR/km plus 120 EUR per truck dispatched, driver-hours rules on, 4 CPU cores. "Brute force" routes every pair of orders exactly and merges greedily.

| orders | method | runtime (s) | trucks | cost saving | cost vs brute force |
|---:|---|---:|---:|---:|---:|
| 500 | brute-force | 0.89 | 209 | 37.24% | +0.00% |
| 500 | greedy | 0.44 | 211 | 35.14% | +3.36% |
| 500 | optimal-h3 | 0.7 | 203 | 36.65% | +0.95% |
| 500 | fast | 0.66 | 209 | 38.37% | -1.80% |
| 1,000 | brute-force | 3.67 | 378 | 43.6% | +0.00% |
| 1,000 | greedy | 1.22 | 384 | 41.75% | +3.29% |
| 1,000 | optimal-h3 | 2.4 | 382 | 43.21% | +0.70% |
| 1,000 | fast | 1.99 | 395 | 45.08% | -2.62% |
| 2,000 | brute-force | 14.97 | 731 | 48.85% | +0.00% |
| 2,000 | greedy | 4.47 | 736 | 47.26% | +3.10% |
| 2,000 | optimal-h3 | 22.95 | 736 | 48.91% | -0.12% |
| 2,000 | fast | 5.2 | 778 | 49.45% | -1.17% |

Small instances, against the true optimum (every pair and triple):

| orders | method | runtime (s) | trucks | cost saving | cost vs optimum |
|---:|---|---:|---:|---:|---:|
| 40 | brute-force | 0.02 | 26 | 12.94% | +0.82% |
| 40 | greedy | 0.01 | 29 | 9.74% | +4.52% |
| 40 | fast | 0.03 | 24 | 13.49% | +0.18% |
| 40 | true optimum | 0.41 | 25 | 13.64% | +0.00% |
| 60 | brute-force | 0.05 | 34 | 19.65% | +1.46% |
| 60 | greedy | 0.02 | 36 | 17.5% | +4.17% |
| 60 | fast | 0.08 | 31 | 19.78% | +1.29% |
| 60 | true optimum | 1.21 | 32 | 20.81% | +0.00% |
| 100 | brute-force | 0.1 | 53 | 20.85% | +2.28% |
| 100 | greedy | 0.04 | 51 | 19.77% | +3.68% |
| 100 | fast | 0.31 | 54 | 22.53% | +0.10% |
| 100 | true optimum | 5.39 | 52 | 22.61% | +0.00% |

Fast mode is faster than brute force and finds a cheaper plan, because its optimiser can choose triples and better combinations that a greedy merge cannot. On instances small enough to solve exactly it lands within 0.1–1.3% of the true optimum. At 5,000 orders it takes about 21 s.

Fast mode can use more trucks than brute force while costing less: with 120 EUR per truck and 1.60 EUR per km, saving 75 km is worth an extra truck. Change `Truck(fixed_cost=...)` to weigh trucks differently.

Reproduce with `python benchmarks/run_benchmark.py`.

## Usage

```bash
pip install -e ".[dev]"
freightbundle generate 1000 -o orders.csv
freightbundle bundle orders.csv --plot map.png --json bundles.json      # greedy
freightbundle bundle orders.csv --fast                                  # seconds, near-optimal
freightbundle bundle orders.csv --optimise                              # MIP
freightbundle bundle orders.csv --optimise --osrm http://localhost:5000 # road distances
freightbundle bundle orders.csv --exhaustive                            # slow baseline
pytest
```

```python
from freightbundle import generate_orders, plan_fast

orders = generate_orders(1000)
plan = plan_fast(orders)          # ~2 s
print(plan.summary(), plan.kpis())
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
| `src/freightbundle/fast.py` | vectorised pair screening and the fast pipeline |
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
