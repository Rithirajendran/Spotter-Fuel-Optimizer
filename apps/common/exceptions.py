"""Custom exceptions and DRF exception handler for consistent JSON error payloads."""

import logging
from typing import Any
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError as DRFValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger(__name__)


class SpotterAPIError(APIException):
    """Base exception for domain and integration errors."""

    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "An error occurred while processing the request."
    default_code = "api_error"

    def __init__(self, detail: str | None = None, code: str | None = None, details: Any = None):
        self.error_code = code or self.default_code
        self.error_details = details
        super().__init__(detail=detail or self.default_detail, code=self.error_code)


class OutsideUSBoundsError(SpotterAPIError):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Location must be within the geographic boundaries of the United States."
    default_code = "outside_us_bounds"


class LocationGeocodingError(SpotterAPIError):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Unable to geocode the provided location."
    default_code = "geocoding_failed"


class RoutingServiceError(SpotterAPIError):
    status_code = status.HTTP_502_BAD_GATEWAY
    default_detail = "Routing service failed to compute a driving route."
    default_code = "routing_error"


class NoRouteFoundError(SpotterAPIError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    default_detail = "No drivable route was found between origin and destination."
    default_code = "no_route_found"


class InfeasibleFuelRouteError(SpotterAPIError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    default_detail = "No feasible fuel stop sequence exists within the 500-mile range constraint."
    default_code = "infeasible_fuel_route"


def custom_exception_handler(exc: Exception, context: dict[str, Any]) -> Response:
    """Return consistent JSON error structures without leaking sensitive internals."""
    response = exception_handler(exc, context)

    if isinstance(exc, SpotterAPIError):
        payload = {
            "success": False,
            "error": {
                "code": exc.error_code,
                "message": str(exc.detail),
            },
        }
        if exc.error_details is not None:
            payload["error"]["details"] = exc.error_details
        return Response(payload, status=exc.status_code)

    if isinstance(exc, DRFValidationError) and response is not None:
        return Response(
            {
                "success": False,
                "error": {
                    "code": "validation_error",
                    "message": "Invalid request payload.",
                    "details": response.data,
                },
            },
            status=response.status_code,
        )

    if response is not None:
        message = (
            response.data.get("detail", "Request failed.")
            if isinstance(response.data, dict)
            else "Request failed."
        )
        return Response(
            {
                "success": False,
                "error": {
                    "code": "request_error",
                    "message": str(message),
                    "details": response.data,
                },
            },
            status=response.status_code,
        )

    logger.exception("Unhandled exception in API view: %s", exc)
    return Response(
        {
            "success": False,
            "error": {
                "code": "internal_server_error",
                "message": "An unexpected internal error occurred.",
            },
        },
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
