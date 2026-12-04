from rest_framework import serializers

from stations.models import FuelStation

from .services.trip import TripPlan


class TripRequestSerializer(serializers.Serializer):
    start = serializers.CharField(
        max_length=200,
        help_text='Place name ("Dallas, TX") or "lat,lon" ("32.7767,-96.7970"). Coordinates skip geocoding.',
    )
    finish = serializers.CharField(max_length=200, help_text="Same format as start.")
    include_geometry = serializers.BooleanField(
        default=True, help_text="Set false to leave the route polyline out of the response."
    )

    def validate(self, attrs):
        if attrs["start"].strip().lower() == attrs["finish"].strip().lower():
            raise serializers.ValidationError("Start and finish are the same place.")
        return attrs


class PlaceSerializer(serializers.Serializer):
    query = serializers.CharField()
    label = serializers.CharField()
    lat = serializers.FloatField()
    lon = serializers.FloatField()


class LineStringSerializer(serializers.Serializer):
    type = serializers.CharField(default="LineString")
    coordinates = serializers.ListField(child=serializers.ListField(child=serializers.FloatField()))


class RouteSerializer(serializers.Serializer):
    distance_miles = serializers.DecimalField(max_digits=8, decimal_places=1, coerce_to_string=False)
    duration_hours = serializers.DecimalField(max_digits=6, decimal_places=1, coerce_to_string=False)
    geometry = LineStringSerializer(required=False, help_text="GeoJSON LineString, [lon, lat] pairs.")


class FuelStopSerializer(serializers.Serializer):
    sequence = serializers.IntegerField()
    mile = serializers.DecimalField(max_digits=8, decimal_places=1, coerce_to_string=False)
    opis_id = serializers.IntegerField()
    name = serializers.CharField()
    address = serializers.CharField()
    city = serializers.CharField()
    state = serializers.CharField()
    lat = serializers.FloatField()
    lon = serializers.FloatField()
    price_per_gallon = serializers.DecimalField(max_digits=6, decimal_places=3, coerce_to_string=False)
    gallons = serializers.DecimalField(max_digits=8, decimal_places=2, coerce_to_string=False)
    cost = serializers.DecimalField(max_digits=10, decimal_places=2, coerce_to_string=False)
    fuel_on_arrival_miles = serializers.DecimalField(
        max_digits=6, decimal_places=1, coerce_to_string=False, help_text="Range left in the tank on arrival."
    )
    off_route_miles = serializers.DecimalField(
        max_digits=5, decimal_places=1, coerce_to_string=False, help_text="Distance from the road to the station's town."
    )


class SummarySerializer(serializers.Serializer):
    total_fuel_cost = serializers.DecimalField(max_digits=10, decimal_places=2, coerce_to_string=False)
    gallons_purchased = serializers.DecimalField(max_digits=8, decimal_places=2, coerce_to_string=False)
    fuel_used_gallons = serializers.DecimalField(max_digits=8, decimal_places=2, coerce_to_string=False)
    stop_count = serializers.IntegerField()
    range_miles = serializers.FloatField()
    mpg = serializers.FloatField()
    stop_cost_usd = serializers.FloatField(help_text="Time cost per stop used when choosing stops (not part of total_fuel_cost).")
    assumptions = serializers.CharField()


class MetaSerializer(serializers.Serializer):
    external_api_calls = serializers.IntegerField(help_text="Calls made to ORS for this request (0 when cached).")
    stations_considered = serializers.IntegerField(help_text="Stations found within the route corridor.")
    map_url = serializers.CharField()


class TripResponseSerializer(serializers.Serializer):
    start = PlaceSerializer()
    finish = PlaceSerializer()
    route = RouteSerializer()
    fuel_stops = FuelStopSerializer(many=True)
    summary = SummarySerializer()
    meta = MetaSerializer()


class FuelStationSerializer(serializers.ModelSerializer):
    class Meta:
        model = FuelStation
        fields = ["opis_id", "name", "address", "city", "state", "retail_price", "latitude", "longitude"]


def trip_payload(plan: TripPlan, *, map_url: str, include_geometry: bool = True) -> dict:
    """Shape a TripPlan into the structure TripResponseSerializer describes."""
    stops = []
    for n, stop in enumerate(plan.fuel.stops, start=1):
        station = plan.stations[stop.station]
        stops.append(
            {
                "sequence": n,
                "mile": stop.mile,
                "opis_id": station.opis_id,
                "name": station.name,
                "address": station.address,
                "city": station.city,
                "state": station.state,
                "lat": station.latitude,
                "lon": station.longitude,
                "price_per_gallon": stop.price,
                "gallons": stop.gallons,
                "cost": stop.cost,
                "fuel_on_arrival_miles": stop.fuel_on_arrival_miles,
                "off_route_miles": plan.off_route.get(stop.station, 0.0),
            }
        )

    route = {
        "distance_miles": plan.route.distance_miles,
        "duration_hours": plan.route.duration_seconds / 3600,
    }
    if include_geometry:
        route["geometry"] = {"type": "LineString", "coordinates": plan.geometry}

    payload = {
        "start": plan.start.__dict__,
        "finish": plan.finish.__dict__,
        "route": route,
        "fuel_stops": stops,
        "summary": {
            "total_fuel_cost": plan.fuel.total_cost,
            "gallons_purchased": plan.fuel.gallons_purchased,
            "fuel_used_gallons": plan.fuel_used_gallons,
            "stop_count": len(stops),
            "range_miles": plan.range_miles,
            "mpg": plan.mpg,
            "stop_cost_usd": plan.stop_cost,
            "assumptions": (
                f"Vehicle starts with a full tank ({plan.range_miles:.0f} mi). "
                "Cost covers fuel bought along the way, and only as much as is needed to reach the finish. "
                f"Each stop is weighed as ${plan.stop_cost:.0f} of driver time when choosing where to stop."
            ),
        },
        "meta": {
            "external_api_calls": plan.external_calls,
            "stations_considered": plan.stations_considered,
            "map_url": map_url,
        },
    }
    return TripResponseSerializer(payload).data
