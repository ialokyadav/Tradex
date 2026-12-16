from django.urls import path
from .views import (
    CandleView, HealthView, InstitutionalActivityView, JournalDetailView, JournalView,
    LoginView, LogoutView, MarketOrderFlowView, MarketStructureView, OrderBlockView, OverviewView, RegisterView, StockListView,
    WatchlistView,
)

urlpatterns = [
    path('health/', HealthView.as_view(), name='health'),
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
