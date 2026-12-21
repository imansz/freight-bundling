from freightbundle import (
    bundle_exhaustive,
    bundle_orders,
    generate_orders,
    read_csv,
    write_csv,
)


def test_every_order_is_served_exactly_once():
    os_ = generate_orders(200, seed=3)
    res = bundle_orders(os_)
    served = [o.id for b in res.bundles for o in b.orders]
    assert sorted(served) == [o.id for o in os_]


def test_bundling_never_costs_more_than_baseline():
    os_ = generate_orders(200, seed=4)
    res = bundle_orders(os_)
    assert res.cost <= res.baseline_cost
    assert res.trucks <= len(os_)


def test_h3_keeps_most_of_the_exhaustive_saving():
    os_ = generate_orders(300, seed=5)
    fast = bundle_orders(os_)
    full = bundle_exhaustive(os_)
    assert fast.pairs_considered < 0.2 * full.pairs_considered
    assert fast.saving_pct >= 0.75 * full.saving_pct


def test_csv_roundtrip(tmp_path):
    os_ = generate_orders(20, seed=6)
    p = tmp_path / "o.csv"
    write_csv(os_, p)
    assert read_csv(p) == os_
