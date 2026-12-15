"""URL routes for routing and health endpoints."""

from django.urls import path
from apps.routing.views import HealthCheckView, RouteOptimizeView

urlpatterns = [
    path("health/", HealthCheckView.as_view(), name="api-health"),
    path("route/optimize/", RouteOptimizeView.as_view(), name="route-optimize"),
]
