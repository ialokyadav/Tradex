from django.urls import path
from .views import LocalAIStatusView, LocalAIChatView, LocalMarketScanView, LocalAgentRunView, LocalRiskCheckView

urlpatterns = [
    path('status/', LocalAIStatusView.as_view(), name='local-ai-status'),
    path('chat/', LocalAIChatView.as_view(), name='local-ai-chat'),
    path('scan/', LocalMarketScanView.as_view(), name='local-ai-scan'),
    path('agent/run/', LocalAgentRunView.as_view(), name='local-ai-agent-run'),
    path('risk/check/', LocalRiskCheckView.as_view(), name='local-ai-risk-check'),
]
