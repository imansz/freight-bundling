# freightbundle

**Turn shippers' part loads into fuller load offers for carriers, using Uber's H3 hexagonal grid to find which shipments are worth combining.**

Road freight in Europe runs with a lot of empty space: many trucks leave half full or drive home empty. A freight marketplace sees thousands of part-load shipments a day but owns no trucks. What it can do is combine shipments that travel the same way at the same time into one well-filled, legally drivable trip, and offer that trip to carriers and owner-drivers. Shippers pay less than for separate part loads, carriers get fuller trucks and fewer empty kilometres, and the road sees fewer trucks.

The hard part is scale: there are n²/2 pairs of shipments to check, and checking a pair means solving a small routing problem with capacity, time windows, detour and driver-hours limits.

This repository is a clean-room rebuild of the load-bundling project I built as a data scientist at Alpega, a European freight marketplace, in 2022. It is rewritten from scratch in 2026. All data here is synthetic; no Alpega code or data is used.

## One bundle, step by step

![One real bundle through each stage: H3 candidate search, exact routing of every stop order, driver-hours simulation and price](docs/anim/one_bundle.gif)

Two part loads, Rotterdam→Munich and Antwerp→Stuttgart, become one load offer that is 38% cheaper. The H3 grid finds that Antwerp and Stuttgart lie in the corridor of the Rotterdam→Munich trip. All six stop orders are checked for capacity, detour, pickup windows and driver hours. The winning route is then simulated under EU break and rest rules and priced. Road distances come from OSRM. An interactive version is in [`docs/animation/`](docs/animation/index.html).

## At scale

![40 shipments driven alone (40 trucks) next to the same shipments bundled (16 trucks), with km and price counters](docs/anim/before_after.gif)

The same 40 shipments, each driven alone (left) and bundled by `plan_fast` (right): 40 trucks become 16, carrier price drops 27% and truck km 22%. On 2,000 shipments, fast mode plans in about 5 seconds and cuts the price by 49%.

## How prices are modelled

A load offer is priced as a carrier would quote it: a per-load charge (120 EUR) plus a per-km rate (1.60 EUR/km, a typical European spot rate). "Saving" is the drop in total carrier price compared with offering every shipment as its own load. Both numbers are parameters of `Truck`.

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
4. **Greedy merge** (Clarke-Wright style): walk pairs by saving and merge whenever the combined trip is legal and cheaper. Fast and explainable.
5. **Optimise** (set partitioning): every routed bundle (singles, pairs, triples) is a column; a mixed-integer program solved with HiGHS picks the cheapest set of load offers that covers every shipment exactly once. Heuristics keep it fast:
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

`result.kpis()` reports what matters to each side of the marketplace: load offers and shipments per offer; total carrier price, saving and price per shipment (shippers); weight and floor fill and empty-km share (carriers: how full their truck is over the trip); the average extra km a shipment rides (service quality); and truck km and CO2 saved (assumed 0.85 kg per truck-km).

## Fast mode

`plan_fast(orders)` plans 1,000 shipments in about 2 s and 2,000 in about 5 s:

1. **Screen every pair at once with numpy.** For all n²/2 pairs (in chunks; above 3,000 orders, only H3 candidate pairs) compute the six stop orders' distances, capacity and detour limits exactly, and time windows with an approximate driver clock. Pairs that cannot save money are dropped.
2. **Keep each order's 12 most promising partners** and route only those exactly, in parallel on all CPU cores, abandoning any stop order as soon as it passes the break-even distance.
3. **Pruned optimiser:** triples from each order's best partners, each order's 20 best bundles as columns, LP-and-fix, a 3 s time limit.

Every bundle in the final plan is still routed and checked exactly; the screen can only miss bundles, never accept an illegal one.

## Results

Synthetic shipments from a gravity model over 40 European freight hubs, five-day horizon, driver-hours rules on, 4 CPU cores. Method names:

- **every-pair greedy**: routes every pair of shipments exactly, then merges greedily. It checks every pair, but it is not a brute force over plans: it commits to the best pair first and never revisits that choice.
- **true optimum**: routes every pair and every triple and solves the set-partitioning model exactly. This is the real brute force, and it is only feasible up to about 100 shipments.
- **fast**: `plan_fast`, described above.

Accuracy, on instances small enough to compute the true optimum:

| shipments | method | runtime (s) | load offers | price saving | price above optimum |
|---:|---|---:|---:|---:|---:|
| 40 | every-pair greedy | 0.02 | 26 | 12.94% | +0.82% |
| 40 | greedy | 0.01 | 29 | 9.74% | +4.52% |
| 40 | fast | 0.03 | 24 | 13.49% | +0.18% |
| 40 | true optimum | 0.4 | 25 | 13.64% | +0.00% |
| 60 | every-pair greedy | 0.05 | 34 | 19.65% | +1.46% |
| 60 | greedy | 0.02 | 36 | 17.5% | +4.17% |
| 60 | fast | 0.08 | 31 | 19.78% | +1.29% |
| 60 | true optimum | 1.25 | 32 | 20.81% | +0.00% |
| 100 | every-pair greedy | 0.1 | 53 | 20.85% | +2.28% |
| 100 | greedy | 0.04 | 51 | 19.77% | +3.68% |
| 100 | fast | 0.33 | 54 | 22.53% | +0.10% |
| 100 | true optimum | 5.46 | 52 | 22.61% | +0.00% |

Speed at scale (the true optimum is out of reach here):

| shipments | method | runtime (s) | load offers | price saving | price vs every-pair greedy |
|---:|---|---:|---:|---:|---:|
| 500 | every-pair greedy | 0.92 | 209 | 37.24% | +0.00% |
| 500 | greedy | 0.45 | 211 | 35.14% | +3.36% |
| 500 | optimiser | 0.74 | 203 | 36.65% | +0.95% |
| 500 | fast | 0.64 | 209 | 38.37% | -1.80% |
| 1,000 | every-pair greedy | 3.83 | 378 | 43.6% | +0.00% |
| 1,000 | greedy | 1.37 | 384 | 41.75% | +3.29% |
| 1,000 | optimiser | 2.44 | 382 | 43.21% | +0.70% |
| 1,000 | fast | 2.18 | 395 | 45.08% | -2.62% |
| 2,000 | every-pair greedy | 14.67 | 731 | 48.85% | +0.00% |
| 2,000 | greedy | 4.27 | 736 | 47.26% | +3.10% |
| 2,000 | optimiser | 22.92 | 736 | 48.91% | -0.12% |
| 2,000 | fast | 4.41 | 778 | 49.45% | -1.17% |

On the instances where the true optimum can be computed, fast mode's total price is 0.1–1.3% above it. At scale it beats every-pair greedy on both speed and price, because its optimiser can revisit combinations that a greedy merge has already committed to. At 5,000 shipments it takes about 21 s.

Fast mode can produce more load offers than every-pair greedy while the total price is lower: at 120 EUR per load and 1.60 EUR/km, saving 75 km is worth one more offer. Raise `Truck(fixed_cost=...)` to favour fewer, larger offers.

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
plan = plan_fast(orders)          # ~2 s for 1,000 shipments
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
| `docs/anim/` | README animations: `examples/one_bundle.py` builds the one-bundle page (`docs/animation/`), recorded to GIF with `docs/animation/record.js`; `examples/readme_animations.py` renders `before_after.gif` |

## Simplifications and next steps

- Driver rules are simplified: no 10 h extension days, reduced rests, split breaks or weekly limits.
- Only pickup windows; delivery windows and trailer types (reefer, tautliner) would be the next constraints.
- Bundles hold up to three orders; larger ones would need column generation instead of enumeration.
- Candidate scoring could be learned: a model that predicts which H3 lane pairs historically produce good bundles would prune further than fixed rings.

## License

MIT
