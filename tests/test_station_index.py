import numpy as np
import pytest

from trips.services.station_index import StationIndex


def test_finds_stations_near_the_route_with_mile_markers():
    # Straight east-west road along 40N from -100 to -95 (~265 miles).
    lon = np.linspace(-100, -95, 500)
    lat = np.full_like(lon, 40.0)

    index = StationIndex(
        ids=[1, 2, 3],
        lat=[40.05, 40.0, 41.0],  # ~3.5 mi off, on the road, ~69 mi off
        lon=[-99.0, -96.0, -97.0],
        price=[3.1, 3.2, 2.5],
    )
    nearby, along = index.along_route(lon, lat, corridor_miles=10)

    found = {s.station_id: s for s in nearby}
    assert set(found) == {1, 2}
    assert found[1].off_route_miles == pytest.approx(3.45, abs=0.1)
    assert found[1].mile < found[2].mile < along[-1]


def test_empty_index_returns_nothing():
    lon = np.linspace(-100, -95, 10)
    lat = np.full_like(lon, 40.0)
    nearby, _ = StationIndex([], [], [], []).along_route(lon, lat, 10)
    assert nearby == []
