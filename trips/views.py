from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from stations.models import FuelStation

from .exceptions import TripError
from .serializers import FuelStationSerializer, TripRequestSerializer, TripResponseSerializer, trip_payload
from .services.trip import plan_trip


def _map_url(request, start: str, finish: str) -> str:
    return request.build_absolute_uri(f"{reverse('trip-map')}?{urlencode({'start': start, 'finish': finish})}")


class TripPlanView(APIView):
    @extend_schema(
        summary="Plan the cheapest fuel stops for a trip",
        request=TripRequestSerializer,
        responses={200: TripResponseSerializer},
        examples=[
            OpenApiExample("Place names", value={"start": "New York, NY", "finish": "Los Angeles, CA"}),
            OpenApiExample(
                "Coordinates (no geocoding calls)",
                value={"start": "41.8781,-87.6298", "finish": "29.7604,-95.3698", "include_geometry": False},
            ),
        ],
        tags=["trips"],
    )
    def post(self, request):
        params = TripRequestSerializer(data=request.data)
        params.is_valid(raise_exception=True)
        start, finish = params.validated_data["start"], params.validated_data["finish"]

        plan = plan_trip(start, finish)
        body = trip_payload(
            plan,
            map_url=_map_url(request, start, finish),
            include_geometry=params.validated_data["include_geometry"],
        )
        return Response(body, status=status.HTTP_200_OK)


@extend_schema(
    summary="Browse fuel stations",
    parameters=[OpenApiParameter("state", str, description="Two-letter state code, e.g. TX")],
    tags=["stations"],
)
class FuelStationListView(generics.ListAPIView):
    serializer_class = FuelStationSerializer

    def get_queryset(self):
        qs = FuelStation.objects.order_by("retail_price")
        state = self.request.query_params.get("state")
        if state:
            qs = qs.filter(state=state.upper())
        return qs


@require_GET
def trip_map(request):
    """Leaflet page for a trip. Same planning code as the API, rendered server-side."""
    start = request.GET.get("start", "").strip()
    finish = request.GET.get("finish", "").strip()
    context = {"start": start, "finish": finish, "trip": None, "error": None}

    if start and finish:
        try:
            plan = plan_trip(start, finish)
            context["trip"] = trip_payload(plan, map_url=_map_url(request, start, finish))
        except TripError as exc:
            context["error"] = exc.message

    return render(request, "trips/map.html", context)
