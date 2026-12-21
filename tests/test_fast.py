from freightbundle import (
    Order,
    Truck,
    bundle_exhaustive,
    generate_orders,
    h3_pairs,
    plan_fast,
    screen_pairs,
)
from freightbundle.bundler import score_pairs
from freightbundle.routing import RouteRules


def test_screen_keeps_every_pair_that_really_saves():
    """With no top-k cut, the screen should drop (almost) only pairs that
    exact routing also rejects."""
    os_ = generate_orders(300, seed=8)
    pairs = list(h3_pairs(os_))
    exact = {(s.a.id, s.b.id) for s in score_pairs(os_, pairs, Truck(), RouteRules())}
    kept = {(a.id, b.id) for a, b in screen_pairs(pairs, top_k=None)}
    missed = exact - kept
    assert len(missed) <= 0.02 * len(exact)
    assert len(kept) < len(pairs)


def test_screen_rejects_overweight_co_loading_only_when_sequential_fails():
    a = Order(1, (51.92, 4.48), (48.14, 11.58), 15000, 8, 0, 2)
    b = Order(2, (51.22, 4.40), (48.78, 9.18), 15000, 8, 0, 2)
    assert screen_pairs([(a, b)], top_k=None) == []


def test_fast_plan_is_close_to_every_pair_greedy():
    os_ = generate_orders(400, seed=9)
    fast = plan_fast(os_)
    every_pair = bundle_exhaustive(os_)
    assert fast.cost <= every_pair.cost * 1.02
    served = sorted(o.id for b in fast.bundles for o in b.orders)
    assert served == [o.id for o in os_]
