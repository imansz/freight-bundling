"""Optimal bundling as a set-partitioning problem, made fast with heuristics.

Formulation
-----------
Each *column* j is a feasible bundle (one, two or three orders on one truck)
with cost c_j. Choose columns so that every order is on exactly one truck:

    minimise   sum_j c_j x_j
    subject to sum_{j covers i} x_j = 1   for every order i
               x_j in {0, 1}

Solved with HiGHS (through ``scipy.optimize.milp``). Given the columns, the
answer is optimal; the solver also returns a lower bound, so we report the
gap. With every possible column (``exhaustive=True``, small instances only)
it is the true optimum for bundles of up to three orders.

Heuristics that keep it fast
----------------------------
1. **H3 candidate pairs.** Only pairs from the H3 lane/corridor/chain index
   are routed (about 9% of all pairs), instead of n^2/2.
2. **Top-k triangles.** A triple {a, b, c} is only routed if (a, b) is a
   profitable pair and c is among the k best partners of both a and b
   (k = 6). Most of the n^3/6 triples are never touched. Up to 300 orders,
   "a or b" is used instead, which routes more triples but is still fast.
3. **Greedy columns.** The greedy solution's bundles are added as columns, so
   the optimiser can never do worse than greedy, and the solver has a good
   incumbent early.
4. **Decomposition.** Orders that share no column cannot interact, so the
   problem splits into independent components solved one by one; tiny ones
   are solved by enumeration.
5. **LP-and-fix for big components.** Above 400 orders, solve the LP
   relaxation first, fix every bundle the LP already picks with value 1
   (set-partitioning LPs are nearly integral), and run the MIP only on what
   is left. The LP value stays a valid lower bound, so the gap is honest.
6. **Dominance and pruning.** Columns that cost at least as much as their
   orders shipped alone are dropped; optionally each order keeps only its
   best few multi-order columns (``columns_per_order``).
7. **Time limit** per component, falling back to greedy if hit without an
   incumbent.
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Iterable
from itertools import combinations

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, linprog, milp
from scipy.sparse import csc_matrix

from .bundler import (
    CandidateFn,
    Result,
    ScoredPair,
    greedy_merge,
    make_result,
    score_pairs,
    single,
)
from .candidates import H3Config, all_pairs, h3_pairs
from .model import Bundle, Order, Truck
from .routing import RouteRules, bundle_cost, route_many, standalone_cost


def _triples_topk(scored: list[ScoredPair], k: int, triangles: bool = False
                  ) -> set[tuple[int, int, int]]:
    partners: dict[int, list[tuple[float, int]]] = defaultdict(list)
    for sp in scored:
        partners[sp.a.id].append((sp.saving, sp.b.id))
        partners[sp.b.id].append((sp.saving, sp.a.id))
    top = {i: [j for _, j in sorted(v, reverse=True)[:k]] for i, v in partners.items()}
    out: set[tuple[int, int, int]] = set()
    for sp in scored:
        a, b = sp.a.id, sp.b.id
        ta, tb = set(top.get(a, [])), set(top.get(b, []))
        for c in (ta & tb if triangles else ta | tb):
            if c != a and c != b:
                out.add(tuple(sorted((a, b, c))))
    return out


def _components(n_orders: int, columns: list[Bundle], index: dict[int, int]) -> list[list[int]]:
    parent = list(range(n_orders))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for col in columns:
        ids = [index[o.id] for o in col.orders]
        for i in ids[1:]:
            ra, rb = find(ids[0]), find(i)
            if ra != rb:
                parent[ra] = rb
    comps: dict[int, list[int]] = defaultdict(list)
    for i in range(n_orders):
        comps[find(i)].append(i)
    return list(comps.values())


def _matrix(rows, cols, index):
    local = {r: k for k, r in enumerate(rows)}
    data, ri, ci = [], [], []
    for j, c in enumerate(cols):
        for o in c.orders:
            data.append(1.0)
            ri.append(local[index[o.id]])
            ci.append(j)
    return csc_matrix((data, (ri, ci)), shape=(len(rows), len(cols)))


def _solve_large(rows, cols, index, truck, time_limit):
    """LP-and-fix: solve the LP relaxation, fix every column the LP already
    sets to 1, then solve the much smaller MIP that is left. The LP value is
    a valid lower bound for the whole component."""
    costs = np.array([bundle_cost(c, truck) for c in cols])
    A = _matrix(rows, cols, index)
    lp = linprog(costs, A_eq=A, b_eq=np.ones(len(rows)), bounds=(0, 1), method="highs")
    if lp.status != 0:
        return None
    fixed = [cols[j] for j in np.flatnonzero(lp.x > 1 - 1e-6)]
    covered = {o.id for c in fixed for o in c.orders}
    id_of = {}
    for c in cols:
        for o in c.orders:
            id_of[index[o.id]] = o.id
    rest_rows = [r for r in rows if id_of[r] not in covered]
    rest_cols = [c for c in cols if not any(o.id in covered for o in c.orders)]
    if not rest_rows:
        return fixed, float(lp.fun), "optimal"
    sol, _, status = _solve_component(rest_rows, rest_cols, index, truck, time_limit, allow_split=False)
    if status == "no-solution":
        return None
    return fixed + sol, float(lp.fun), "lp-fix" if status == "optimal" else status


def _solve_component(
    rows: list[int], cols: list[Bundle], index: dict[int, int], truck: Truck, time_limit: float,
    allow_split: bool = True, large: int = 400,
) -> tuple[list[Bundle], float, str]:
    """Return (chosen bundles, lower bound, status) for one component."""
    if allow_split and len(rows) > large:
        out = _solve_large(rows, cols, index, truck, time_limit)
        if out is not None:
            return out
    local = {r: k for k, r in enumerate(rows)}
    costs = np.array([bundle_cost(c, truck) for c in cols])

    if len(cols) <= 20:  # small: enumerate exact covers
        best, best_cost = None, float("inf")
        n = len(rows)
        for mask in range(1, 1 << len(cols)):
            seen = 0
            ok = True
            cost = 0.0
            for j in range(len(cols)):
                if mask >> j & 1:
                    bits = 0
                    for o in cols[j].orders:
                        bits |= 1 << local[index[o.id]]
                    if seen & bits:
                        ok = False
                        break
                    seen |= bits
                    cost += costs[j]
            if ok and seen == (1 << n) - 1 and cost < best_cost:
                best, best_cost = mask, cost
        chosen = [cols[j] for j in range(len(cols)) if best >> j & 1]
        return chosen, best_cost, "optimal"

    A = _matrix(rows, cols, index)
    res = milp(
        c=costs,
        constraints=LinearConstraint(A, lb=1.0, ub=1.0),
        integrality=np.ones(len(cols)),
        bounds=Bounds(0, 1),
        options={"time_limit": time_limit, "disp": False},
    )
    if res.x is None:
        return [], float("nan"), "no-solution"
    chosen = [cols[j] for j in np.flatnonzero(res.x > 0.5)]
    bound = getattr(res, "mip_dual_bound", None)
    status = "optimal" if res.status == 0 else "time-limit"
    return chosen, float(bound) if bound is not None else res.fun, status


def optimise(
    orders: list[Order],
    candidate_fn: CandidateFn | None = None,
    truck: Truck | None = None,
    rules: RouteRules | None = None,
    triple_k: int = 6,
    triangles_only: bool | None = None,
    columns_per_order: int | None = None,
    exhaustive: bool = False,
    time_limit_s: float = 60.0,
    warm_start: Iterable[Bundle] | None = None,
) -> Result:
    """Set-partitioning optimum over the generated columns.

    ``exhaustive=True`` routes every pair and every triple: the true optimum
    for bundles of up to three orders, but only practical for ~60 orders.
    """
    truck = truck or Truck()
    rules = rules or RouteRules()
    t0 = time.perf_counter()

    if exhaustive:
        candidate_fn = all_pairs
    candidate_fn = candidate_fn or (lambda os: h3_pairs(os, H3Config()))
    pairs = list(candidate_fn(orders))
    scored = score_pairs(orders, pairs, truck, rules)
    t_pairs = time.perf_counter() - t0

    by_id = {o.id: o for o in orders}
    alone = {o.id: standalone_cost(o, truck, rules) for o in orders}
    columns: dict[tuple[int, ...], Bundle] = {(o.id,): single(o, rules) for o in orders}
    for sp in scored:
        columns[sp.bundle.ids] = sp.bundle

    # Triples.
    if truck.max_stops >= 6:
        if exhaustive:
            triples = set(combinations(sorted(by_id), 3))
        else:
            if triangles_only is None:  # small problems can afford the wider net
                triangles_only = len(orders) > 300
            triples = _triples_topk(scored, triple_k, triangles_only)
        triple_list = [[by_id[i] for i in t] for t in triples]
        rules.distances.prefetch(
            [[p for o in t for p in (o.origin, o.destination)] for t in triple_list]
        )
        for t, b in zip(triple_list, route_many(triple_list, truck, rules)):
            if b is not None and bundle_cost(b, truck) < sum(alone[o.id] for o in t):
                columns[b.ids] = b
        n_triples = len(triple_list)
    else:
        n_triples = 0

    # Column pruning: keep each order's best few multi-order columns (by
    # saving). Columns outside every order's shortlist rarely matter.
    if columns_per_order and not exhaustive:
        saving = {k: sum(alone[i] for i in k) - bundle_cost(b, truck) for k, b in columns.items()}
        by_order: dict[int, list[tuple[int, ...]]] = defaultdict(list)
        for k in columns:
            if len(k) > 1:
                for i in k:
                    by_order[i].append(k)
        keep = {k for k in columns if len(k) == 1}
        for ks in by_order.values():
            keep.update(sorted(ks, key=lambda k: -saving[k])[:columns_per_order])
        columns = {k: columns[k] for k in keep}

    # Greedy columns (warm start): optimiser can never be worse than greedy.
    greedy = list(warm_start) if warm_start is not None else greedy_merge(orders, scored, truck, rules)
    for b in greedy:
        columns.setdefault(b.ids, b)
    t_cols = time.perf_counter() - t0 - t_pairs

    # Decompose and solve.
    cols = list(columns.values())
    index = {o.id: k for k, o in enumerate(orders)}
    comps = _components(len(orders), [c for c in cols if len(c.orders) > 1], index)
    comp_of = {}
    for ci, rows in enumerate(comps):
        for r in rows:
            comp_of[r] = ci
    cols_by_comp: dict[int, list[Bundle]] = defaultdict(list)
    for c in cols:
        cols_by_comp[comp_of[index[c.orders[0].id]]].append(c)
    greedy_by_comp: dict[int, list[Bundle]] = defaultdict(list)
    for b in greedy:
        greedy_by_comp[comp_of[index[b.orders[0].id]]].append(b)

    chosen: list[Bundle] = []
    lower = 0.0
    statuses: dict[str, int] = defaultdict(int)
    biggest = 0
    for ci, rows in enumerate(comps):
        cc = cols_by_comp[ci]
        biggest = max(biggest, len(rows))
        if len(rows) == 1:
            chosen.extend(cc)
            lower += bundle_cost(cc[0], truck)
            statuses["optimal"] += 1
            continue
        sol, bound, status = _solve_component(rows, cc, index, truck, time_limit_s)
        if status == "no-solution":
            sol = greedy_by_comp[ci]
            bound = sum(bundle_cost(b, truck) for b in sol)
        chosen.extend(sol)
        lower += bound
        statuses[status] += 1
    t_solve = time.perf_counter() - t0 - t_pairs - t_cols

    cost = sum(bundle_cost(b, truck) for b in chosen)
    stats = {
        "columns": len(cols),
        "triples_routed": n_triples,
        "components": len(comps),
        "largest_component": biggest,
        "lower_bound_eur": round(lower),
        "gap_pct": float(round(100 * (cost - lower) / cost, 3)) if cost else 0.0,
        "status": dict(statuses),
        "time_pairs_s": round(t_pairs, 2),
        "time_columns_s": round(t_cols, 2),
        "time_solve_s": round(t_solve, 2),
    }
    return make_result(orders, chosen, len(pairs), t0, truck, rules,
                       "true-optimum" if exhaustive else "optimiser", stats)
