from django.urls import path

from .views import (
    Assistant,
    BuyerHistory,
    ChannelRecords,
    ClassifyReview,
    Events,
    Forecast,
    InboundOrders,
    JourneyReview,
    Overview,
    ReviewQueue,
    TradingDay,
)

urlpatterns = [
    path("inbound-orders/", InboundOrders.as_view(), name="insight-inbound-orders"),
    path("buyer-history/", BuyerHistory.as_view(), name="insight-buyer-history"),
    path("channel-records/", ChannelRecords.as_view(), name="insight-channel-records"),
    path("reviews/", ReviewQueue.as_view(), name="insight-reviews"),
    path("reviews/classify/", ClassifyReview.as_view(), name="insight-classify"),
    path("journeys/", JourneyReview.as_view(), name="insight-journeys"),
    path("forecast/", Forecast.as_view(), name="insight-forecast"),
    path("events/", Events.as_view(), name="insight-events"),
    path("overview/", Overview.as_view(), name="insight-overview"),
    path("trading-day/", TradingDay.as_view(), name="insight-trading-day"),
    path("assistant/", Assistant.as_view(), name="shopping-assistant"),
]
