"""Glue between routing, the station index and the fuel planner."""

from dataclasses import dataclass

import numpy as np
from django.conf import settings

from stations.models import FuelStation
from trips.exceptions import NoFuelPath

from .fuel_planner import FuelPlan, NoFuelPathError, StationOnRoute, plan_fuel_stops
from .geo import thin_polyline
from .ors import ORSClient, Place, Route
from .station_index import get_station_index

# Enough detail for a map, small enough for a JSON response.
GEOMETRY_SPACING_MILES = 0.5


@dataclass
class TripPlan:
    start: Place
    finish: Place
    route: Route
    fuel: FuelPlan
    stations: dict[int, FuelStation]
    off_route: dict[int, float]
    stations_considered: int
    external_calls: int
    geometry: list[list[float]]
    range_miles: float
    mpg: float
    stop_cost: float

    @property
    def fuel_used_gallons(self) -> float:
        return self.route.distance_miles / self.mpg


def plan_trip(start_text: str, finish_text: str, client: ORSClient | None = None) -> TripPlan:
    client = client or ORSClient()
    range_miles = settings.VEHICLE_RANGE_MILES
    mpg = settings.VEHICLE_MPG

    start = client.resolve(start_text)
    finish = client.resolve(finish_text)
    route = client.directions(start, finish)

    coords = np.asarray(route.coordinates, dtype=float)
    nearby, along = get_station_index().along_route(coords[:, 0], coords[:, 1], settings.STATION_CORRIDOR_MILES)

    # The polyline we measured is a touch shorter than ORS's own figure
    # (it ignores curvature between vertices), so rescale mile markers to it.
    scale = route.distance_miles / along[-1] if along[-1] > 0 else 1.0
    candidates = [StationOnRoute(mile=s.mile * scale, price=s.price, station=s.station_id) for s in nearby]

    try:
        fuel = plan_fuel_stops(
            candidates, route.distance_miles, range_miles, mpg, stop_cost=settings.FUEL_STOP_COST_USD
        )
    except NoFuelPathError as exc:
        raise NoFuelPath(str(exc), from_mile=round(exc.from_mile, 1)) from exc

    stop_ids = [stop.station for stop in fuel.stops]
    stations = FuelStation.objects.in_bulk(stop_ids)

    return TripPlan(
        start=start,
        finish=finish,
        route=route,
        fuel=fuel,
        stations=stations,
        off_route={s.station_id: s.off_route_miles for s in nearby if s.station_id in stations},
        stations_considered=len(candidates),
        external_calls=client.calls_made,
        geometry=thin_polyline(coords, along, GEOMETRY_SPACING_MILES).round(5).tolist(),
        range_miles=range_miles,
        mpg=mpg,
        stop_cost=settings.FUEL_STOP_COST_USD,
    )
