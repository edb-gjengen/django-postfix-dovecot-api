from django.contrib import admin
from django.urls import path
from django.views.generic import RedirectView

from dpdapi.api import api

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="api:openapi-view")),
    path("api/", api.urls),
    path("admin/", admin.site.urls),
]
