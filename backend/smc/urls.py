from django.urls import path

from .views import (\n    SMCAnalyzeView, SMCBacktestView, SMCMultiTimeframeView, SMCScanView,\n    SavedSMCScanDeleteView, SavedSMCScanListCreateView,\n)


urlpatterns = [
    path("analyze/<str:symbol>/", SMCAnalyzeView.as_view(), name="smc-analyze"),
    path("scan/", SMCScanView.as_view(), name="smc-scan"),
    path("multi-timeframe/<str:symbol>/", SMCMultiTimeframeView.as_view(), name="smc-multi-timeframe"),
    path("backtest/<str:symbol>/", SMCBacktestView.as_view(), name="smc-backtest"),
]
