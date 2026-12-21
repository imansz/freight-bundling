from freightbundle import H3Config, Order, all_pairs, generate_orders, h3_pairs
from freightbundle.candidates import corridor, cell

ROTTERDAM = (51.92, 4.48)
ANTWERP = (51.22, 4.40)
MUNICH = (48.14, 11.58)
PARIS = (48.86, 2.35)
HAMBURG = (53.55, 9.99)
MADRID = (40.42, -3.70)
WARSAW = (52.23, 21.01)


def order(i, o, d, start=0.0, end=24.0):
    return Order(i, o, d, 5000, 3.0, start, end)


def ids(pairs):
    return {(a.id, b.id) for a, b in pairs}


def test_same_lane_is_a_candidate():
    os_ = [order(0, ROTTERDAM, MUNICH), order(1, ANTWERP, MUNICH)]
    assert ids(h3_pairs(os_)) == {(0, 1)}


def test_unrelated_lanes_are_pruned():
    os_ = [order(0, ROTTERDAM, MUNICH), order(1, MADRID, WARSAW, start=0, end=24)]
    # Warsaw is not near Rotterdam/Munich and Madrid->Warsaw is not on the way.
    assert ids(h3_pairs(os_)) == set()


def test_corridor_catches_on_the_way_orders():
    os_ = [order(0, MADRID, HAMBURG), order(1, PARIS, HAMBURG)]
    assert (0, 1) in ids(h3_pairs(os_, H3Config(origin_rings=0, dest_rings=0, chaining=False)))


def test_chaining_catches_backhauls():
    os_ = [order(0, ROTTERDAM, MUNICH, 0, 4), order(1, MUNICH, PARIS, 10, 30)]
    cfg = H3Config(corridors=False)
    assert (0, 1) in ids(h3_pairs(os_, cfg))


def test_corridor_contains_endpoints():
    cells = corridor(MADRID, HAMBURG, 3, 1)
    assert cell(MADRID, 3) in cells and cell(HAMBURG, 3) in cells


def test_h3_pairs_are_a_subset_of_all_pairs_and_unique():
    os_ = generate_orders(300, seed=1)
    h = list(h3_pairs(os_))
    assert len(h) == len(ids(h))
    assert ids(h) <= ids(all_pairs(os_))
    assert len(h) < 0.25 * len(list(all_pairs(os_)))
