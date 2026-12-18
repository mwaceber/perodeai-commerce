from django.urls import path

from .views import Assistant, Events, Overview

urlpatterns = [
    path("events/", Events.as_view(), name="insight-events"),
    path("overview/", Overview.as_view(), name="insight-overview"),
    path("assistant/", Assistant.as_view(), name="shopping-assistant"),
]
