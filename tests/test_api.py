from decimal import Decimal

import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient

from stations.models import FuelStation
from trips.exceptions import LocationNotFound
from trips.services import trip as trip_service
from trips.services.ors import ORSClient, Place, Route
from trips.services.station_index import reset_station_index

# A straight road along 40N, about 1000 miles long.
ROAD = [[-110 + i * 0.05, 40.0] for i in range(379)]


class FakeORS:
    def __init__(self, *args, **kwargs):
        self.calls_made = 0

    def resolve(self, text):
        if text == "Nowhere":
            raise LocationNotFound("Could not find a place in the USA matching 'Nowhere'.", query=text)
        self.calls_made += 1
        lon, lat = ROAD[0] if "start" in text.lower() else ROAD[-1]
        return Place(query=text, label=text.title(), lat=lat, lon=lon)

    def directions(self, start, finish):
        self.calls_made += 1
        return Route(distance_miles=1000.0, duration_seconds=15 * 3600, coordinates=ROAD)


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def stations(db):
    reset_station_index()
    rows = [
        (1, "EXPENSIVE STOP", -106.0, "4.50"),
        (2, "CHEAP STOP", -104.0, "3.00"),
        (3, "MIDWAY STOP", -100.5, "3.90"),
    ]
    for opis_id, name, lon, price in rows:
        FuelStation.objects.create(
            opis_id=opis_id, name=name, address="I-70, EXIT 1", city="Town", state="KS",
            retail_price=Decimal(price), latitude=40.0, longitude=lon,
        )
    yield
    reset_station_index()


@pytest.fixture
def fake_ors(monkeypatch):
    monkeypatch.setattr(trip_service, "ORSClient", FakeORS)


def test_plan_trip_returns_route_stops_and_cost(api, stations, fake_ors):
    response = api.post(reverse("trip-plan"), {"start": "Start City", "finish": "End City"}, format="json")

    assert response.status_code == 200, response.content
    body = response.json()
    assert body["route"]["distance_miles"] == 1000.0
    assert body["route"]["geometry"]["type"] == "LineString"
    # Skips the $4.50 stop, fills up at the $3.00 one, then tops up just
    # enough at the $3.90 one to finish.
    cheap, midway = body["fuel_stops"]
    assert (cheap["name"], midway["name"]) == ("CHEAP STOP", "MIDWAY STOP")
    assert cheap["gallons"] + cheap["fuel_on_arrival_miles"] / 10 == pytest.approx(50, abs=0.1)
    assert body["summary"]["gallons_purchased"] == pytest.approx(50, abs=0.1)
    expected_cost = cheap["gallons"] * 3.0 + midway["gallons"] * 3.9
    assert body["summary"]["total_fuel_cost"] == pytest.approx(expected_cost, abs=0.02)
    assert body["meta"]["external_api_calls"] == 3
    assert body["summary"]["stop_cost_usd"] == 15.0
    assert "/map/?" in body["meta"]["map_url"]


def test_geometry_can_be_left_out(api, stations, fake_ors):
    response = api.post(
        reverse("trip-plan"), {"start": "Start", "finish": "End", "include_geometry": False}, format="json"
    )
    assert "geometry" not in response.json()["route"]


def test_unknown_place_gives_a_clear_error(api, stations, fake_ors):
    response = api.post(reverse("trip-plan"), {"start": "Nowhere", "finish": "End"}, format="json")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "location_not_found"


def test_missing_fields_are_rejected(api, db):
    response = api.post(reverse("trip-plan"), {"start": "Dallas, TX"}, format="json")
    assert response.status_code == 400
    assert "finish" in response.json()["error"]["fields"]


def test_same_start_and_finish_is_rejected(api, db):
    response = api.post(reverse("trip-plan"), {"start": "Dallas, TX", "finish": " dallas, tx"}, format="json")
    assert response.status_code == 400


def test_missing_api_key_is_reported(api, stations, settings):
    settings.ORS_API_KEY = ""
    response = api.post(reverse("trip-plan"), {"start": "Dallas, TX", "finish": "Austin, TX"}, format="json")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "routing_not_configured"


def test_map_page_renders(client, stations, fake_ors):
    response = client.get(reverse("trip-map"), {"start": "Start", "finish": "End"})
    assert response.status_code == 200
    assert b"CHEAP STOP" in response.content


def test_station_list_filters_by_state(api, stations):
    response = api.get(reverse("station-list"), {"state": "ks"})
    assert response.status_code == 200
    assert response.json()["count"] == 3
    assert response.json()["results"][0]["name"] == "CHEAP STOP"


def test_openapi_schema_is_served(api, db):
    response = api.get(reverse("schema"))
    assert response.status_code == 200
    assert b"/api/v1/trips/plan/" in response.content


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
        self.ok = True
        self.status_code = 200

    def json(self):
        return self.payload


def test_ors_client_caches_geocodes_and_routes(settings, monkeypatch):
    settings.ORS_API_KEY = "test-key"
    cache.clear()
    sent = []

    def fake_request(method, url, **kwargs):
        sent.append(url)
        if "/pelias/" in url:
            return FakeResponse({"features": [{"geometry": {"coordinates": [-96.8, 32.78]}, "properties": {"label": "Dallas, TX, USA"}}]})
        return FakeResponse({"features": [{"geometry": {"coordinates": ROAD}, "properties": {"summary": {"distance": 1609344, "duration": 3600}}}]})

    first = ORSClient()
    monkeypatch.setattr(first.session, "request", fake_request)
    start = first.resolve("Dallas, TX")
    finish = first.resolve("29.76,-95.37")  # coordinates: no call
    route = first.directions(start, finish)
    assert first.calls_made == 2
    assert route.distance_miles == pytest.approx(1000)

    second = ORSClient()
    monkeypatch.setattr(second.session, "request", fake_request)
    second.directions(second.resolve("Dallas, TX"), second.resolve("29.76,-95.37"))
    assert second.calls_made == 0
    assert len(sent) == 2


def test_stop_cost_can_be_turned_off(api, stations, fake_ors, settings):
    settings.FUEL_STOP_COST_USD = 0
    response = api.post(reverse("trip-plan"), {"start": "Start", "finish": "End"}, format="json")
    assert response.status_code == 200
    assert response.json()["summary"]["stop_cost_usd"] == 0
