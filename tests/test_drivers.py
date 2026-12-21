from itertools import pairwise

from freightbundle import DriverRules, Order, RouteRules, best_route
from freightbundle.drivers import DriverClock
from freightbundle.routing import timeline


def test_break_after_four_and_a_half_hours():
    c = DriverClock(0.0, log=[])
    c.drive(6.0)
    kinds = [k for k, _, _ in c.log]
    assert kinds == ["drive", "break", "drive"]
    assert c.t == 6.75 and c.breaks == 1


def test_daily_rest_after_nine_hours():
    c = DriverClock(0.0)
    c.drive(12.0)
    # 4.5 drive, 0.75 break, 4.5 drive, 11 rest, 3 drive
    assert c.rests == 1 and c.breaks == 1
    assert abs(c.t - (12.0 + 0.75 + 11.0)) < 1e-9


def test_long_wait_counts_as_break():
    c = DriverClock(0.0)
    c.drive(4.0)
    c.wait_until(5.0)  # 1 h wait resets the 4.5 h counter
    c.drive(4.0)
    assert c.breaks == 0


def test_rules_can_be_switched_off():
    c = DriverClock(0.0, DriverRules(enabled=False))
    c.drive(20.0)
    assert c.t == 20.0


def test_driver_hours_can_make_a_bundle_infeasible():
    # Rotterdam -> Milan (~1,000 km road) then a pickup that closes too early
    # once breaks and a daily rest are counted.
    a = Order(1, (51.92, 4.48), (45.46, 9.19), 5000, 3, 0, 1)
    b = Order(2, (45.50, 9.20), (44.49, 11.34), 5000, 3, 16, 17.5)
    no_rules = RouteRules(drivers=DriverRules(enabled=False), max_wait_hours=24)
    with_rules = RouteRules(max_wait_hours=24)
    assert best_route([a, b], rules=no_rules) is not None
    assert best_route([a, b], rules=with_rules) is None


def test_timeline_is_continuous():
    a = Order(1, (51.92, 4.48), (48.14, 11.58), 5000, 3, 0, 24)
    b = Order(2, (51.22, 4.40), (48.78, 9.18), 5000, 3, 0, 24)
    tl = timeline(best_route([a, b]))
    for (_, _, e), (_, s, _) in pairwise(tl):
        assert abs(e - s) < 1e-9
    assert {k for k, _, _ in tl} >= {"drive", "load", "break"}
