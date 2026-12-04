"""
Cheapest refuelling plan along a fixed route.

This is the classic "gas station problem" with a single fixed path, and a
greedy pass solves it exactly:

  At each stop, look ahead one tank's worth of road.
  * If there is a station cheaper than this one in reach, buy only enough to
    get to the first such station and drive there.
  * Otherwise fill up here (this is the cheapest fuel for a full tank's
    distance) and drive to the cheapest station in reach.

The destination is treated as a station with price -inf so the car never
carries more fuel than it needs to finish. The car leaves the origin with a
full tank, modelled as a free fill at mile 0.

Pure cost has a practical flaw on long routes: prices drift by fractions of
a cent, so the cheapest plan hops between neighbouring stations buying a gallon
here and there. Passing `stop_cost` (dollars per stop, the price of the
driver's time) switches to a dynamic program over (station, fuel in tank)
that minimises fuel cost + stop_cost * stops. Fuel is tracked in whole miles,
so the buy step is a prefix minimum and each station costs O(range).
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

EPSILON = 1e-9


@dataclass(frozen=True)
class StationOnRoute:
    mile: float  # distance from the origin along the route
    price: float  # USD per gallon
    station: Any = None  # whatever the caller wants back (model instance, id, dict...)


@dataclass(frozen=True)
class FuelStop:
    mile: float
    price: float
    gallons: float
    cost: float
    fuel_on_arrival_miles: float
    station: Any = None


@dataclass
class FuelPlan:
    total_miles: float
    stops: list[FuelStop] = field(default_factory=list)

    @property
    def gallons_purchased(self) -> float:
        return sum(s.gallons for s in self.stops)

    @property
    def total_cost(self) -> float:
        return sum(s.cost for s in self.stops)


class NoFuelPathError(Exception):
    """A stretch of the route is longer than one tank and has no station."""

    def __init__(self, from_mile: float, next_station_mile: float | None, range_miles: float):
        self.from_mile = from_mile
        self.next_station_mile = next_station_mile
        self.range_miles = range_miles
        gap_end = "the destination" if next_station_mile is None else f"mile {next_station_mile:.0f}"
        super().__init__(
            f"No fuel station within {range_miles:.0f} miles after mile {from_mile:.0f} (next option is {gap_end})."
        )


def plan_fuel_stops(
    stations: Sequence[StationOnRoute],
    total_miles: float,
    range_miles: float,
    mpg: float,
    stop_cost: float = 0.0,
) -> FuelPlan:
    if range_miles <= 0 or mpg <= 0:
        raise ValueError("range_miles and mpg must be positive")
    if stop_cost > 0:
        return _plan_with_stop_cost(stations, total_miles, range_miles, mpg, stop_cost)

    on_route = sorted((s for s in stations if 0 < s.mile < total_miles), key=lambda s: s.mile)
    origin = StationOnRoute(mile=0.0, price=0.0)
    destination = StationOnRoute(mile=total_miles, price=float("-inf"))
    nodes = [origin, *on_route, destination]
    last = len(nodes) - 1

    plan = FuelPlan(total_miles=total_miles)
    fuel = range_miles  # tank contents, measured in miles of driving
    i = 0

    while i != last:
        here = nodes[i]
        reach = here.mile + range_miles + EPSILON

        next_cheaper = None
        cheapest = None
        k = i + 1
        while k <= last and nodes[k].mile <= reach:
            node = nodes[k]
            if node.price < here.price:
                next_cheaper = k
                break
            # On ties prefer the farther station: fewer stops for the same price.
            if cheapest is None or node.price <= nodes[cheapest].price:
                cheapest = k
            k += 1

        if next_cheaper is not None:
            target = next_cheaper
            needed = nodes[target].mile - here.mile
            buy = max(0.0, needed - fuel)
        elif cheapest is not None:
            target = cheapest
            buy = range_miles - fuel
        else:
            following = nodes[k] if k <= last else None
            raise NoFuelPathError(
                from_mile=here.mile,
                next_station_mile=None if following is None or k == last else following.mile,
                range_miles=range_miles,
            )

        if i != 0 and buy > EPSILON:
            gallons = buy / mpg
            plan.stops.append(
                FuelStop(
                    mile=here.mile,
                    price=here.price,
                    gallons=gallons,
                    cost=gallons * here.price,
                    fuel_on_arrival_miles=fuel,
                    station=here.station,
                )
            )

        fuel = fuel + buy - (nodes[target].mile - here.mile)
        i = target

    return plan


def _plan_with_stop_cost(
    stations: Sequence[StationOnRoute],
    total_miles: float,
    range_miles: float,
    mpg: float,
    stop_cost: float,
) -> FuelPlan:
    on_route = sorted((s for s in stations if 0 < s.mile < total_miles), key=lambda s: s.mile)
    tank = int(math.floor(range_miles))
    levels = np.arange(tank + 1)

    # Snap positions to whole miles. Rounding positions (not gaps) keeps the
    # error under half a mile per station instead of letting it pile up.
    positions = [round(s.mile) for s in on_route] + [round(total_miles)]

    # cost[f] = cheapest way to be at the current node with f miles of fuel.
    cost = np.full(tank + 1, np.inf)
    cost[tank] = 0.0
    position = 0
    choices = []  # per station: fuel level on arrival for each level on leaving

    for k, station in enumerate(on_route):
        cost = _drive(cost, positions[k] - position)
        if not np.isfinite(cost).any():
            raise NoFuelPathError(_last_reachable_mile(on_route, k), station.mile, range_miles)
        position = positions[k]

        per_mile = station.price / mpg
        # Buying up to level g from level f costs (g - f) * per_mile, so the
        # best f for every g is a running minimum of cost[f] - f * per_mile.
        shifted = cost - levels * per_mile
        running = np.minimum.accumulate(shifted)
        best_from = np.maximum.accumulate(np.where(shifted == running, levels, 0))
        buy_cost = np.full(tank + 1, np.inf)
        buy_cost[1:] = running[:-1] + levels[1:] * per_mile + stop_cost
        buy_from = np.empty(tank + 1, dtype=int)
        buy_from[0] = 0
        buy_from[1:] = best_from[:-1]

        buy = buy_cost < cost
        choices.append(np.where(buy, buy_from, levels))
        cost = np.where(buy, buy_cost, cost)

    cost = _drive(cost, positions[-1] - position)
    if not np.isfinite(cost).any():
        raise NoFuelPathError(_last_reachable_mile(on_route, len(on_route)), None, range_miles)

    # Walk back from the cheapest arrival to recover what was bought where.
    leave = int(np.argmin(cost)) + positions[-1] - position
    plan = FuelPlan(total_miles=total_miles)
    for k in range(len(on_route) - 1, -1, -1):
        arrive = int(choices[k][leave])
        if leave > arrive:
            station = on_route[k]
            gallons = (leave - arrive) / mpg
            plan.stops.append(
                FuelStop(
                    mile=station.mile,
                    price=station.price,
                    gallons=gallons,
                    cost=gallons * station.price,
                    fuel_on_arrival_miles=float(arrive),
                    station=station.station,
                )
            )
        if k:
            leave = arrive + positions[k] - positions[k - 1]
    plan.stops.reverse()
    return plan


def _drive(cost: np.ndarray, miles: int) -> np.ndarray:
    """Shift a fuel-level cost vector down by the fuel a leg burns."""
    out = np.full_like(cost, np.inf)
    if miles < len(cost):
        out[: len(cost) - miles] = cost[miles:]
    return out


def _last_reachable_mile(on_route: Sequence[StationOnRoute], k: int) -> float:
    return on_route[k - 1].mile if k else 0.0
