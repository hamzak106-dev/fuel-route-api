"""
Thin OpenRouteService client: one geocode call per free-text place, one
directions call per trip. Responses are cached, so a repeat trip makes no
external calls at all.
"""

import hashlib
import logging
import re
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from trips.exceptions import LocationNotFound, RouteNotFound, RoutingNotConfigured, RoutingUnavailable

from .geo import METERS_PER_MILE

logger = logging.getLogger(__name__)

# "40.7128,-74.0060" or "40.7128, -74.0060"
COORDINATE_PATTERN = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*$")


@dataclass(frozen=True)
class Place:
    query: str
    label: str
    lat: float
    lon: float


@dataclass(frozen=True)
class Route:
    distance_miles: float
    duration_seconds: float
    coordinates: list[list[float]]  # GeoJSON order: [lon, lat]


def parse_coordinates(text: str) -> tuple[float, float] | None:
    match = COORDINATE_PATTERN.match(text)
    if not match:
        return None
    lat, lon = float(match.group(1)), float(match.group(2))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def _cache_key(prefix: str, *parts) -> str:
    raw = "|".join(str(p) for p in parts).lower()
    return f"{prefix}:{hashlib.sha1(raw.encode()).hexdigest()}"


class ORSClient:
    def __init__(self, api_key: str | None = None, base_url: str | None = None, profile: str | None = None):
        self.api_key = api_key if api_key is not None else settings.ORS_API_KEY
        self.base_url = (base_url or settings.ORS_BASE_URL).rstrip("/")
        self.profile = profile or settings.ORS_PROFILE
        self.timeout = settings.ORS_TIMEOUT_SECONDS
        self.session = requests.Session()
        self.calls_made = 0  # external HTTP calls made by this instance

    # -- public API ---------------------------------------------------------

    def resolve(self, text: str) -> Place:
        """Turn user input into a point. Coordinates skip the network entirely."""
        text = text.strip()
        coords = parse_coordinates(text)
        if coords:
            return Place(query=text, label=text, lat=coords[0], lon=coords[1])
        return self.geocode(text)

    def geocode(self, text: str) -> Place:
        key = _cache_key("geocode", text)
        cached = cache.get(key)
        if cached:
            return Place(**cached)

        data = self._get(
            "/pelias/v1/search",
            params={"text": text, "boundary.country": "USA", "size": 1},
        )
        features = data.get("features") or []
        if not features:
            raise LocationNotFound(f"Could not find a place in the USA matching '{text}'.", query=text)

        feature = features[0]
        lon, lat = feature["geometry"]["coordinates"][:2]
        place = Place(query=text, label=feature["properties"].get("label", text), lat=lat, lon=lon)
        cache.set(key, place.__dict__, settings.GEOCODE_CACHE_SECONDS)
        return place

    def directions(self, start: Place, finish: Place) -> Route:
        key = _cache_key(
            "route", self.profile, round(start.lat, 5), round(start.lon, 5), round(finish.lat, 5), round(finish.lon, 5)
        )
        cached = cache.get(key)
        if cached:
            return Route(**cached)

        data = self._post(
            f"/openrouteservice/v2/directions/{self.profile}/geojson",
            json={
                "coordinates": [[start.lon, start.lat], [finish.lon, finish.lat]],
                "instructions": False,
            },
        )
        features = data.get("features") or []
        if not features:
            raise RouteNotFound("No drivable route between these two places.")

        feature = features[0]
        summary = feature["properties"].get("summary", {})
        route = Route(
            distance_miles=summary.get("distance", 0.0) / METERS_PER_MILE,
            duration_seconds=summary.get("duration", 0.0),
            coordinates=feature["geometry"]["coordinates"],
        )
        cache.set(key, route.__dict__, settings.ROUTE_CACHE_SECONDS)
        return route

    # -- HTTP ---------------------------------------------------------------

    def _get(self, path: str, **kwargs) -> dict:
        return self._request("GET", path, **kwargs)

    def _post(self, path: str, **kwargs) -> dict:
        return self._request("POST", path, **kwargs)

    def _request(self, method: str, path: str, **kwargs) -> dict:
        if not self.api_key:
            raise RoutingNotConfigured("ORS_API_KEY is not set. Get a free key at openrouteservice.org.")

        self.calls_made += 1
        try:
            response = self.session.request(
                method,
                f"{self.base_url}{path}",
                headers={"Authorization": self.api_key, "Accept": "application/json, application/geo+json"},
                timeout=self.timeout,
                **kwargs,
            )
        except requests.RequestException as exc:
            logger.warning("ORS %s %s failed: %s", method, path, exc)
            raise RoutingUnavailable("The routing service could not be reached. Try again shortly.") from exc

        if response.ok:
            return response.json()

        message = _ors_error_message(response)
        logger.warning("ORS %s %s -> %s: %s", method, path, response.status_code, message)

        # ORS answers 404 when a point is too far from any road, and 400 for
        # things like routes over the distance limit. Both are the caller's input.
        if response.status_code in (400, 404):
            raise RouteNotFound(message)
        raise RoutingUnavailable(f"Routing service error ({response.status_code}): {message}")


def _ors_error_message(response: requests.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        # Gateways sometimes answer with an HTML page; don't echo that back.
        return response.reason or "unexpected response"
    error = body.get("error")
    if isinstance(error, dict):
        return error.get("message") or str(error)
    return str(error or body)
