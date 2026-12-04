"""
In-memory view of every fuel station, kept as numpy arrays.

There are only ~6.7k stations, so loading them once per process and doing the
corridor search in numpy is far faster than a spatial query per request.
Restart the app (or call `reset_station_index`) after reloading the data.
"""

import threading
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from stations.models import FuelStation

from .geo import EARTH_RADIUS_MILES, chord_to_miles, cumulative_miles, to_unit_vectors

_lock = threading.Lock()
_index: "StationIndex | None" = None


@dataclass(frozen=True)
class NearbyStation:
    station_id: int
    mile: float  # where along the route it sits
    off_route_miles: float
    price: float


class StationIndex:
    def __init__(self, ids, lat, lon, price):
        self.ids = np.asarray(ids, dtype=np.int64)
        self.lat = np.asarray(lat, dtype=float)
        self.lon = np.asarray(lon, dtype=float)
        self.price = np.asarray(price, dtype=float)
        self.xyz = to_unit_vectors(self.lat, self.lon)

    @classmethod
    def from_db(cls) -> "StationIndex":
        rows = list(FuelStation.objects.values_list("id", "latitude", "longitude", "retail_price"))
        if not rows:
            return cls([], [], [], [])
        ids, lat, lon, price = zip(*rows)
        return cls(ids, lat, lon, [float(p) for p in price])

    def __len__(self) -> int:
        return len(self.ids)

    def along_route(self, route_lon: np.ndarray, route_lat: np.ndarray, corridor_miles: float):
        """Stations within `corridor_miles` of the route, with their mile marker.

        Returns (NearbyStation list, cumulative mile array of the route).
        """
        along = cumulative_miles(route_lat, route_lon)
        if len(self) == 0 or len(route_lat) < 2:
            return [], along

        # Cheap bounding-box cut first, then exact distances on what's left.
        pad_lat = corridor_miles / 69.0
        pad_lon = corridor_miles / (69.0 * max(np.cos(np.radians(np.abs(route_lat).max())), 0.1))
        in_box = (
            (self.lat >= route_lat.min() - pad_lat)
            & (self.lat <= route_lat.max() + pad_lat)
            & (self.lon >= route_lon.min() - pad_lon)
            & (self.lon <= route_lon.max() + pad_lon)
        )
        candidates = np.flatnonzero(in_box)
        if candidates.size == 0:
            return [], along

        tree = cKDTree(to_unit_vectors(route_lat, route_lon))
        chord, vertex = tree.query(self.xyz[candidates], distance_upper_bound=corridor_miles / EARTH_RADIUS_MILES * 1.01)
        hit = np.isfinite(chord)
        off_route = chord_to_miles(chord[hit])
        within = off_route <= corridor_miles

        picked = candidates[hit][within]
        miles = along[vertex[hit][within]]
        off = off_route[within]

        nearby = [
            NearbyStation(int(self.ids[i]), float(m), float(o), float(self.price[i]))
            for i, m, o in zip(picked, miles, off)
        ]
        return nearby, along


def get_station_index() -> StationIndex:
    global _index
    if _index is None:
        with _lock:
            if _index is None:
                _index = StationIndex.from_db()
    return _index


def reset_station_index() -> None:
    global _index
    with _lock:
        _index = None
