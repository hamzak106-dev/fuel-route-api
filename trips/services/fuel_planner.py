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
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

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
) -> FuelPlan:
    if range_miles <= 0 or mpg <= 0:
        raise ValueError("range_miles and mpg must be positive")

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
