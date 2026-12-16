from django.urls import path
from .views import (
    CandleView, HealthView, ReadinessView, InstitutionalActivityView, JournalDetailView, JournalView,
    MarketCalendarView, MarketSessionStatusView,
    MarketStreamStatusView,
    MarketBreadthView, MarketInternalsView, ProviderHealthView, SectorHeatmapView,
    LoginView, LogoutView, MarketOrderFlowView, MarketStructureView, OrderBlockView, OverviewView, RegisterView, StockListView,
    WatchlistView,
)

urlpatterns = [
    path('health/', HealthView.as_view(), name='health'),
    path('health/ready/', ReadinessView.as_view(), name='health-readiness'),
    path('market/provider-health/', ProviderHealthView.as_view(), name='market-provider-health'),
    path('market/calendar/', MarketCalendarView.as_view(), name='market-calendar'),
    path('market/session-status/', MarketSessionStatusView.as_view(), name='market-session-status'),
    path('market/stream/status/', MarketStreamStatusView.as_view(), name='market-stream-status'),
    path('market/breadth/', MarketBreadthView.as_view(), name='market-breadth'),
    path('market/market-internals/', MarketInternalsView.as_view(), name='market-internals'),
    path('market/sector-heatmap/', SectorHeatmapView.as_view(), name='market-sector-heatmap'),
    path('market/overview/', OverviewView.as_view(), name='market-overview'),
    path('market/institutional/', InstitutionalActivityView.as_view(), name='market-institutional'),
    path('market/stocks/', StockListView.as_view(), name='market-stocks'),
    path('market/candles/<str:symbol>/', CandleView.as_view(), name='market-candles'),
    path('market/order-blocks/<str:symbol>/', OrderBlockView.as_view(), name='market-order-blocks'),
    path('market/structure/<str:symbol>/', MarketStructureView.as_view(), name='market-structure'),
    path('market/order-flow/<str:symbol>/', MarketOrderFlowView.as_view(), name='market-order-flow'),
    path('auth/register/', RegisterView.as_view(), name='auth-register'),
    path('auth/login/', LoginView.as_view(), name='auth-login'),
    path('auth/logout/', LogoutView.as_view(), name='auth-logout'),
    path('account/watchlist/', WatchlistView.as_view(), name='account-watchlist'),
    path('account/journal/', JournalView.as_view(), name='account-journal'),
    path('account/journal/<int:entry_id>/', JournalDetailView.as_view(), name='account-journal-detail'),
]
