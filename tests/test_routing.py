from freightbundle import Order, RouteRules, Truck, best_route
from freightbundle.routing import sequences

ROTTERDAM = (51.92, 4.48)
ANTWERP = (51.22, 4.40)
MUNICH = (48.14, 11.58)
STUTTGART = (48.78, 9.18)
MILAN = (45.46, 9.19)
HAMBURG = (53.55, 9.99)
MADRID = (40.42, -3.70)


def order(i, o, d, w=5_000, ldm=3.0, start=0.0, end=24.0):
    return Order(i, o, d, w, ldm, start, end)


def test_sequence_counts_respect_precedence():
    assert len(sequences(1)) == 1
    assert len(sequences(2)) == 6  # 4! / 2^2
    assert len(sequences(3)) == 90  # 6! / 2^3
    for seq in sequences(3):
        seen = set()
        for kind, i in seq:
            if kind == "D":
                assert i in seen
            seen.add(i)


def test_same_lane_orders_share_a_truck():
    a = order(1, ROTTERDAM, MUNICH)
    b = order(2, ANTWERP, STUTTGART)
    bundle = best_route([a, b])
    assert bundle is not None
    kinds = [k for k, _ in bundle.route]
    assert kinds == ["P", "P", "D", "D"]  # co-loaded, not one after the other


def test_capacity_is_enforced():
    a = order(1, ROTTERDAM, MUNICH, w=15_000)
    b = order(2, ANTWERP, STUTTGART, w=15_000)
    bundle = best_route([a, b])
    # 30 t cannot ride together, so any feasible route must run them one
    # after the other; check the load never exceeds the truck's payload.
    if bundle is not None:
        assert [k for k, _ in bundle.route] != ["P", "P", "D", "D"]
        load = 0
        for k, o in bundle.route:
            load += o.weight_kg if k == "P" else -o.weight_kg
            assert load <= Truck().max_weight_kg


def test_detour_limit():
    a = order(1, ROTTERDAM, HAMBURG)
    b = order(2, ROTTERDAM, MADRID)
    # Any co-loaded route makes one of them travel far out of its way.
    bundle = best_route([a, b], rules=RouteRules(max_detour=1.1))
    if bundle is not None:
        assert [k for k, _ in bundle.route] != ["P", "P", "D", "D"]


def test_disjoint_time_windows_cannot_co_load():
    a = order(1, ROTTERDAM, MUNICH, start=0, end=4)
    b = order(2, ANTWERP, STUTTGART, start=80, end=84)
    assert best_route([a, b]) is None


def test_waiting_limit():
    a = order(1, ROTTERDAM, MUNICH, start=0, end=4)
    b = order(2, ROTTERDAM, MUNICH, start=12, end=14)
    assert best_route([a, b], rules=RouteRules(max_wait_hours=1)) is None
    assert best_route([a, b], rules=RouteRules(max_wait_hours=12)) is not None


def test_too_many_stops():
    os_ = [order(i, ROTTERDAM, MUNICH, w=1000, ldm=1) for i in range(4)]
    assert best_route(os_, truck=Truck(max_stops=6)) is None
