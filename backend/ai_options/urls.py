from django.urls import path

from .views import (
    AIRecommendationView,
    ExpiryAnalyticsView,
    GreeksSurfaceView,
    GreeksView,
    ModelTrainView,
    OptionChainHistoryView,
    OptionsChainView,
    RiskCalculatorView,
    SmartAlertCheckView,
    SmartAlertDeleteView,
    SmartAlertEventListView,
    SmartAlertListCreateView,
    StrategyChargesView,
    StrategyPayoffView,
    StrategyPresetView,
)

urlpatterns = [
    path('chain/', OptionsChainView.as_view(), name='options-chain'),
    path('history/', OptionChainHistoryView.as_view(), name='options-chain-history'),
    path('greeks/', GreeksView.as_view(), name='options-greeks'),
    path('greeks/surface/', GreeksSurfaceView.as_view(), name='options-greeks-surface'),
    path('strategy/payoff/', StrategyPayoffView.as_view(), name='options-strategy-payoff'),
    path('strategy/presets/', StrategyPresetView.as_view(), name='options-strategy-presets'),
    path('strategy/charges/', StrategyChargesView.as_view(), name='options-strategy-charges'),
    path('ai/recommendation/', AIRecommendationView.as_view(), name='options-ai-recommendation'),
    path('ai/train/', ModelTrainView.as_view(), name='options-ai-train'),
    path('expiry/', ExpiryAnalyticsView.as_view(), name='options-expiry'),
    path('risk/calculate/', RiskCalculatorView.as_view(), name='options-risk-calculate'),
    path('alerts/', SmartAlertListCreateView.as_view(), name='options-alerts'),
    path('alerts/check/', SmartAlertCheckView.as_view(), name='options-alerts-check'),
    path('alerts/events/', SmartAlertEventListView.as_view(), name='options-alert-events'),
    path('alerts/<int:alert_id>/', SmartAlertDeleteView.as_view(), name='options-alert-delete'),
]
