import itertools
import random

import pytest

from trips.services.fuel_planner import NoFuelPathError, StationOnRoute, plan_fuel_stops


def stations(*pairs):
    return [StationOnRoute(mile=m, price=p, station=f"s{m}") for m, p in pairs]


def test_short_trip_needs_no_fuel():
    plan = plan_fuel_stops(stations((100, 3.0)), total_miles=450, range_miles=500, mpg=10)
    assert plan.stops == []
    assert plan.total_cost == 0


def test_buys_only_what_is_needed_to_finish():
    plan = plan_fuel_stops(stations((300, 4.0)), total_miles=700, range_miles=500, mpg=10)
    [stop] = plan.stops
    # Arrives with 200 miles left, needs 400 more -> 200 miles of fuel = 20 gal.
    assert stop.gallons == pytest.approx(20)
    assert plan.total_cost == pytest.approx(80)


def test_prefers_cheaper_station_further_along():
    plan = plan_fuel_stops(
        stations((200, 5.0), (450, 3.0)),
        total_miles=800,
        range_miles=500,
        mpg=10,
    )
    assert [s.station for s in plan.stops] == ["s450"]
    assert plan.stops[0].gallons == pytest.approx(30)


def test_tops_up_just_enough_to_reach_cheaper_fuel():
    # Must stop at 400 (can't reach 600 on the starting tank), but 600 is
    # cheaper, so only buy enough at 400 to get there.
    plan = plan_fuel_stops(
        stations((400, 5.0), (600, 3.0)),
        total_miles=1000,
        range_miles=500,
        mpg=10,
    )
    first, second = plan.stops
    assert first.station == "s400" and first.gallons == pytest.approx(10)
    assert second.station == "s600" and second.gallons == pytest.approx(40)


def test_long_trip_takes_several_stops():
    route = [(m, 3.5) for m in range(150, 2800, 150)]
    plan = plan_fuel_stops(stations(*route), total_miles=2800, range_miles=500, mpg=10)
    assert len(plan.stops) >= 5
    assert plan.gallons_purchased == pytest.approx((2800 - 500) / 10)


def test_gap_longer_than_a_tank_is_reported():
    with pytest.raises(NoFuelPathError) as err:
        plan_fuel_stops(stations((300, 3.0)), total_miles=1000, range_miles=500, mpg=10)
    assert err.value.from_mile == 300


def test_stations_outside_the_route_are_ignored():
    plan = plan_fuel_stops(stations((-5, 1.0), (1200, 1.0), (400, 3.0)), total_miles=900, range_miles=500, mpg=10)
    assert [s.station for s in plan.stops] == ["s400"]


def brute_force_cost(points, total, tank, stop_cost=0.0):
    """Exhaustive search over (station, fuel units) for small integer instances."""
    nodes = [(0, 0.0)] + sorted(points) + [(total, 0.0)]
    best = {(0, tank): 0.0}
    for i in range(len(nodes) - 1):
        here, price = nodes[i]
        gap = nodes[i + 1][0] - here
        for (idx, fuel), cost in list(best.items()):
            if idx != i:
                continue
            for buy in range(0, tank - fuel + 1):
                if i == 0 and buy:
                    break
                left = fuel + buy - gap
                if left < 0:
                    continue
                key = (i + 1, left)
                value = cost + buy * price + (stop_cost if buy else 0)
                if value < best.get(key, float("inf")):
                    best[key] = value
    finals = [c for (idx, _), c in best.items() if idx == len(nodes) - 1]
    return min(finals) if finals else None


@pytest.mark.parametrize("seed", range(200))
def test_matches_brute_force_on_random_routes(seed):
    rng = random.Random(seed)
    tank, total = 10, rng.randint(12, 40)
    miles = sorted(rng.sample(range(1, total), k=min(total - 1, rng.randint(3, 10))))
    points = [(m, float(rng.randint(1, 9))) for m in miles]

    expected = brute_force_cost(points, total, tank)
    candidates = [StationOnRoute(mile=m, price=p) for m, p in points]
    if expected is None:
        with pytest.raises(NoFuelPathError):
            plan_fuel_stops(candidates, total, tank, mpg=1)
    else:
        plan = plan_fuel_stops(candidates, total, tank, mpg=1)
        assert plan.total_cost == pytest.approx(expected)


@pytest.mark.parametrize("stop_cost", [0.01, 4.0, 15.0])
@pytest.mark.parametrize("seed", range(100))
def test_stop_cost_plan_matches_brute_force(seed, stop_cost):
    rng = random.Random(1000 + seed)
    tank, total = 10, rng.randint(12, 40)
    miles = sorted(rng.sample(range(1, total), k=min(total - 1, rng.randint(3, 10))))
    points = [(m, float(rng.randint(1, 9))) for m in miles]

    expected = brute_force_cost(points, total, tank, stop_cost)
    candidates = [StationOnRoute(mile=m, price=p) for m, p in points]
    if expected is None:
        with pytest.raises(NoFuelPathError):
            plan_fuel_stops(candidates, total, tank, mpg=1, stop_cost=stop_cost)
    else:
        plan = plan_fuel_stops(candidates, total, tank, mpg=1, stop_cost=stop_cost)
        assert plan.total_cost + stop_cost * len(plan.stops) == pytest.approx(expected)
        assert plan.gallons_purchased == pytest.approx(max(0, total - tank))


def test_stop_cost_skips_tiny_top_ups():
    # Pure cost buys a sliver at every slightly-cheaper station; a stop cost
    # should collapse that into one fill-up.
    route = stations((300, 2.97), (320, 2.98), (340, 2.99), (360, 3.00))
    cheapest = plan_fuel_stops(route, total_miles=850, range_miles=500, mpg=10)
    practical = plan_fuel_stops(route, total_miles=850, range_miles=500, mpg=10, stop_cost=10)
    assert len(cheapest.stops) == 4
    assert len(practical.stops) == 1
    assert practical.total_cost - cheapest.total_cost < 1.0
