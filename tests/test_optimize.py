from freightbundle import bundle_orders, generate_orders, optimise


def test_optimiser_covers_every_order_once():
    os_ = generate_orders(80, seed=2)
    r = optimise(os_)
    served = sorted(o.id for b in r.bundles for o in b.orders)
    assert served == [o.id for o in os_]


def test_optimiser_never_worse_than_greedy():
    for seed in (1, 2, 3):
        os_ = generate_orders(120, seed=seed)
        g = bundle_orders(os_)
        o = optimise(os_)
        assert o.cost <= g.cost + 1e-6
        assert o.stats["gap_pct"] <= 0.01  # solved to optimality over its columns


def test_exhaustive_is_a_lower_bound_for_h3():
    os_ = generate_orders(30, seed=4)
    h = optimise(os_)
    e = optimise(os_, exhaustive=True)
    assert e.cost <= h.cost + 1e-6
