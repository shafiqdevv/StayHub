from apps.common.views import HealthCheckView
from django.urls import include, path

urlpatterns = [
    path("health/", HealthCheckView.as_view(), name="health"),
    path(
        "listings/",
        include("apps.listings.api.v1.urls"),
    ),
    path(
        "staff/listings/",
        include("apps.listings.api.v1.staff_urls"),
    ),
]
