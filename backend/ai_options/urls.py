from django.urls import path
from .views import AIRecommendationView, ExpiryAnalyticsView, GreeksView, ModelTrainView, OptionsChainView, RiskCalculatorView, StrategyPayoffView

urlpatterns=[
    path('chain/',OptionsChainView.as_view(),name='options-chain'),
    path('greeks/',GreeksView.as_view(),name='options-greeks'),
    path('strategy/payoff/',StrategyPayoffView.as_view(),name='options-strategy-payoff'),
    path('ai/recommendation/',AIRecommendationView.as_view(),name='options-ai-recommendation'),
    path('ai/train/',ModelTrainView.as_view(),name='options-ai-train'),
    path('expiry/',ExpiryAnalyticsView.as_view(),name='options-expiry'),
    path('risk/calculate/',RiskCalculatorView.as_view(),name='options-risk-calculate'),
]
