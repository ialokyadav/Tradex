from django.urls import path

from .consumers import MarketTickConsumer

websocket_urlpatterns = [
    path('ws/market/', MarketTickConsumer.as_asgi()),
]
