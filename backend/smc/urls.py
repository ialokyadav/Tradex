from django.urls import path

from .views import (
    SMCAnalyzeView,
    SMCBacktestView,
    SMCMultiTimeframeView,
    SMCScanView,
    SavedSMCScanDeleteView,
    SavedSMCScanListCreateView,
)


urlpatterns = [
    path("analyze/<str:symbol>/", SMCAnalyzeView.as_view(), name="smc-analyze"),
    path("scan/", SMCScanView.as_view(), name="smc-scan"),
    path("saved-scans/", SavedSMCScanListCreateView.as_view(), name="smc-saved-scans"),
    path("saved-scans/<int:scan_id>/", SavedSMCScanDeleteView.as_view(), name="smc-saved-scan-delete"),
    path("multi-timeframe/<str:symbol>/", SMCMultiTimeframeView.as_view(), name="smc-multi-timeframe"),
    path("backtest/<str:symbol>/", SMCBacktestView.as_view(), name="smc-backtest"),
]
