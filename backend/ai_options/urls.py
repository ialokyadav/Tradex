from django.urls import path
from .views import AIRecommendationView, ExpiryAnalyticsView, GreeksView, ModelTrainView, OptionsChainView, RiskCalculatorView, SmartAlertCheckView, SmartAlertDeleteView, SmartAlertListCreateView, StrategyPayoffView

urlpatterns=[
    path('chain/',OptionsChainView.as_view(),name='options-chain'),
    path('greeks/',GreeksView.as_view(),name='options-greeks'),
    path('strategy/payoff/',StrategyPayoffView.as_view(),name='options-strategy-payoff'),
    path('ai/recommendation/',AIRecommendationView.as_view(),name='options-ai-recommendation'),
    path('ai/train/',ModelTrainView.as_view(),name='options-ai-train'),
    path('expiry/',ExpiryAnalyticsView.as_view(),name='options-expiry'),
    path('risk/calculate/',RiskCalculatorView.as_view(),name='options-risk-calculate'),
    path('alerts/',SmartAlertListCreateView.as_view(),name='options-alerts'),
    path('alerts/check/',SmartAlertCheckView.as_view(),name='options-alerts-check'),
    path('alerts/<int:alert_id>/',SmartAlertDeleteView.as_view(),name='options-alert-delete'),
]
