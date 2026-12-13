"""URL routing for area_api."""

from django.urls import path
from area_api import views

urlpatterns = [
    path("", views.map_ui, name="map-ui"),
    path("api/v1/geocode", views.geocode_place_view, name="place-geocode"),
    path("api/v1/area/evaluate", views.evaluate_area_view, name="area-evaluate"),
    path("api/v1/area/<str:report_id>", views.get_report_view, name="area-report"),
    path("api/v1/area/<str:report_id>/pdf", views.get_report_pdf_view, name="area-report-pdf"),
    path("api/v1/sources/status", views.sources_status_view, name="sources-status"),
    path("api/v1/rules", views.rules_view, name="scoring-rules"),
]
