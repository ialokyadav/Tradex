from django.urls import path
from .views import LocalAIStatusView, LocalAIChatView, LocalAIChatHistoryView, LocalAIModelPreferenceView, LocalMarketScanView, LocalAgentRunView, LocalAIWatchlistRunView, LocalRiskCheckView, LocalAgentRiskSettingsView, LocalPaperPositionsView

urlpatterns = [
    path('status/', LocalAIStatusView.as_view(), name='local-ai-status'),
    path('chat/', LocalAIChatView.as_view(), name='local-ai-chat'),
    path('chat/history/', LocalAIChatHistoryView.as_view(), name='local-ai-chat-history'),
    path('model/', LocalAIModelPreferenceView.as_view(), name='local-ai-model-preference'),
    path('scan/', LocalMarketScanView.as_view(), name='local-ai-scan'),
    path('agent/run/', LocalAgentRunView.as_view(), name='local-ai-agent-run'),
    path('agent/watchlist/', LocalAIWatchlistRunView.as_view(), name='local-ai-agent-watchlist'),
    path('risk/check/', LocalRiskCheckView.as_view(), name='local-ai-risk-check'),
    path('risk/settings/', LocalAgentRiskSettingsView.as_view(), name='local-ai-risk-settings'),
    path('paper/positions/', LocalPaperPositionsView.as_view(), name='local-ai-paper-positions'),
]
