from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler


class TripError(Exception):
    """Base class for errors we want to show to the API client as-is."""

    status_code = status.HTTP_400_BAD_REQUEST
    code = "trip_error"

    def __init__(self, message: str, **details):
        super().__init__(message)
        self.message = message
        self.details = details


class LocationNotFound(TripError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    code = "location_not_found"


class RouteNotFound(TripError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    code = "route_not_found"


class NoFuelPath(TripError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    code = "no_fuel_path"


class RoutingUnavailable(TripError):
    status_code = status.HTTP_502_BAD_GATEWAY
    code = "routing_unavailable"


class RoutingNotConfigured(TripError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "routing_not_configured"


def api_exception_handler(exc, context):
    """Give every error response the same shape: {"error": {"code", "message", ...}}."""
    if isinstance(exc, TripError):
        return Response(
            {"error": {"code": exc.code, "message": exc.message, **exc.details}},
            status=exc.status_code,
        )

    response = exception_handler(exc, context)
    if response is None:
        return None

    code = getattr(exc, "default_code", "error")
    if isinstance(response.data, dict) and "detail" in response.data:
        payload = {"code": code, "message": str(response.data["detail"])}
    else:
        payload = {"code": code, "message": "Invalid request.", "fields": response.data}
    response.data = {"error": payload}
    return response
