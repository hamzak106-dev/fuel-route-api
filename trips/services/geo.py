"""Small set of spherical helpers. Everything here works on numpy arrays of degrees."""

import numpy as np

EARTH_RADIUS_MILES = 3958.8
METERS_PER_MILE = 1609.344


def to_unit_vectors(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Lat/lon in degrees -> points on the unit sphere, shape (n, 3).

    The dot product of two such vectors is the cosine of the angle between
    them, which turns "nearest point" into "largest dot product".
    """
    lat_r, lon_r = np.radians(lat), np.radians(lon)
    cos_lat = np.cos(lat_r)
    return np.column_stack((cos_lat * np.cos(lon_r), cos_lat * np.sin(lon_r), np.sin(lat_r)))


def haversine_miles(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))


def cumulative_miles(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Distance along a polyline at each vertex, starting at 0."""
    steps = haversine_miles(lat[:-1], lon[:-1], lat[1:], lon[1:])
    return np.concatenate(([0.0], np.cumsum(steps)))


def sample_indices(along: np.ndarray, spacing_miles: float) -> np.ndarray:
    """Indices of roughly one vertex per `spacing_miles`, always keeping both ends."""
    if len(along) <= 2 or spacing_miles <= 0:
        return np.arange(len(along))
    buckets = np.floor(along / spacing_miles)
    keep = np.flatnonzero(np.diff(buckets, prepend=-1) > 0)
    if keep[-1] != len(along) - 1:
        keep = np.append(keep, len(along) - 1)
    return keep


def thin_polyline(coords: np.ndarray, along: np.ndarray, spacing_miles: float) -> np.ndarray:
    """Keep roughly one vertex per `spacing_miles` (plus both ends).

    Long routes come back from ORS with tens of thousands of points. That
    detail matters for matching stations, not for drawing a line on a map.
    """
    return coords[sample_indices(along, spacing_miles)]
