import pytest

from freightbundle import HaversineDistances, OSRMDistances, Order, RouteRules, best_route


class FakeOSRM:
    """Answers /table like OSRM would, from straight-line distance x 1.3."""

    def __init__(self):
        self.calls = []

    def __call__(self, url):
        import h3  # noqa: F401
        from urllib.parse import parse_qs, urlsplit

        self.calls.append(url)
        u = urlsplit(url)
        coords = [tuple(map(float, c.split(","))) for c in u.path.split("/")[-1].split(";")]
        q = parse_qs(u.query)
        src = [int(i) for i in q["sources"][0].split(";")]
        dst = [int(i) for i in q["destinations"][0].split(";")]
        hv = HaversineDistances(road_factor=1.3, speed_kmh=80)
        d = [[hv.km(coords[i][::-1], coords[j][::-1]) * 1000 for j in dst] for i in src]
        t = [[hv.hours(coords[i][::-1], coords[j][::-1]) * 3600 for j in dst] for i in src]
        return {"code": "Ok", "distances": d, "durations": t}


ROT, MUC, ANT, STR = (51.92, 4.48), (48.14, 11.58), (51.22, 4.40), (48.78, 9.18)


def test_osrm_distances_and_cache(tmp_path):
    fake = FakeOSRM()
    db = tmp_path / "c.sqlite"
    osrm = OSRMDistances(cache_path=str(db), fetch=fake, min_interval_s=0)
    km = osrm.km(ROT, MUC)
    assert km == pytest.approx(HaversineDistances(1.3).km(ROT, MUC), rel=0.02)
    n = len(fake.calls)
    osrm.km(ROT, MUC)
    assert len(fake.calls) == n  # memory cache
    again = OSRMDistances(cache_path=str(db), fetch=fake, min_interval_s=0)
    assert again.km(ROT, MUC) == pytest.approx(km)
    assert len(fake.calls) == n  # disk cache


def test_prefetch_batches_requests():
    fake = FakeOSRM()
    osrm = OSRMDistances(cache_path=None, fetch=fake, min_interval_s=0, max_coords=100)
    osrm.prefetch([(ROT, MUC, ANT, STR)] * 3)
    assert len(fake.calls) == 1
    calls = len(fake.calls)
    osrm.km(ANT, STR), osrm.km(STR, ROT)
    assert len(fake.calls) == calls


def test_routing_uses_osrm():
    fake = FakeOSRM()
    rules = RouteRules(distances=OSRMDistances(cache_path=None, fetch=fake, min_interval_s=0))
    a = Order(1, ROT, MUC, 5000, 3, 0, 24)
    b = Order(2, ANT, STR, 5000, 3, 0, 24)
    assert best_route([a, b], rules=rules) is not None
    assert fake.calls


def test_osrm_error_raises():
    osrm = OSRMDistances(cache_path=None, fetch=lambda url: {"code": "TooBig"}, min_interval_s=0)
    with pytest.raises(RuntimeError):
        osrm.km(ROT, MUC)
