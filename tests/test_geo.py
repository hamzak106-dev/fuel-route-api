import numpy as np
import pytest

from trips.services.geo import cumulative_miles, haversine_miles, thin_polyline


def test_haversine_new_york_to_los_angeles():
    assert haversine_miles(40.7128, -74.0060, 34.0522, -118.2437) == pytest.approx(2445, rel=0.01)


def test_cumulative_miles_starts_at_zero_and_grows():
    lat = np.array([40.0, 40.0, 40.0])
    lon = np.array([-100.0, -99.0, -98.0])
    along = cumulative_miles(lat, lon)
    assert along[0] == 0
    assert along[1] == pytest.approx(along[2] - along[1], rel=1e-6)


def test_thin_polyline_keeps_endpoints():
    lon = np.linspace(-100, -90, 5000)
    lat = np.full_like(lon, 40.0)
    coords = np.column_stack((lon, lat))
    along = cumulative_miles(lat, lon)

    thinned = thin_polyline(coords, along, spacing_miles=5)
    assert len(thinned) < 200
    assert thinned[0].tolist() == coords[0].tolist()
    assert thinned[-1].tolist() == coords[-1].tolist()
