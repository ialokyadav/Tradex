from django.urls import path

from .views import SMCAnalyzeView, SMCBacktestView, SMCMultiTimeframeView, SMCScanView


urlpatterns = [
    path("analyze/<str:symbol>/", SMCAnalyzeView.as_view(), name="smc-analyze"),
    path("scan/", SMCScanView.as_view(), name="smc-scan"),
    path("multi-timeframe/<str:symbol>/", SMCMultiTimeframeView.as_view(), name="smc-multi-timeframe"),
    path("backtest/<str:symbol>/", SMCBacktestView.as_view(), name="smc-backtest"),
]
