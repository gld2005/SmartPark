"""URL configuration for SmartPark."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("", include("parking.urls")),
    path("admin/", admin.site.urls),
]
