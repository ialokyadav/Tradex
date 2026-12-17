from django.urls import path

from .views import (
    SMCAnalyzeView,
    SMCBacktestView,
    SMCMultiTimeframeView,
    SMCScanView,
    SavedSMCScanDeleteView,
    SavedSMCScanListCreateView,
    SMCReviewJournalView,
    SMCReviewJournalDetailView,
    SMCReviewJournalEvaluateView,
    SMCReviewEvidenceListUploadView,
    SMCReviewEvidenceDetailView,
)


urlpatterns = [
    path("analyze/<str:symbol>/", SMCAnalyzeView.as_view(), name="smc-analyze"),
    path("scan/", SMCScanView.as_view(), name="smc-scan"),
    path("saved-scans/", SavedSMCScanListCreateView.as_view(), name="smc-saved-scans"),
    path("saved-scans/<int:scan_id>/", SavedSMCScanDeleteView.as_view(), name="smc-saved-scan-delete"),
    path("review-journal/", SMCReviewJournalView.as_view(), name="smc-review-journal"),
    path("review-journal/evaluate/", SMCReviewJournalEvaluateView.as_view(), name="smc-review-journal-evaluate"),
    path("review-journal/<int:review_id>/evidence/", SMCReviewEvidenceListUploadView.as_view(), name="smc-review-evidence"),
    path("review-journal/evidence/<int:evidence_id>/", SMCReviewEvidenceDetailView.as_view(), name="smc-review-evidence-detail"),
    path("review-journal/<int:review_id>/", SMCReviewJournalDetailView.as_view(), name="smc-review-journal-detail"),
    path("multi-timeframe/<str:symbol>/", SMCMultiTimeframeView.as_view(), name="smc-multi-timeframe"),
    path("backtest/<str:symbol>/", SMCBacktestView.as_view(), name="smc-backtest"),
]
