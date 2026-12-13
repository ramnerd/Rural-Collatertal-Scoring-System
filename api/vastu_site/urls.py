"""Root URL configuration for Vastu Area Intelligence Engine."""

from django.urls import include, path

urlpatterns = [
    path("", include("area_api.urls")),
]
