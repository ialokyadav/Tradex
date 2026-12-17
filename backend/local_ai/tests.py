from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient
from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token

from .services import build_agent_run_report


class LocalAgentReportTests(SimpleTestCase):
    def test_report_never_claims_orders_were_submitted(self):
        report = build_agent_run_report({
            "provider": "yahoo",
            "equities": {"results": [
                {"symbol": "ABC", "bias": "bullish", "score": 75},
                {"symbol": "XYZ", "bias": "neutral", "score": 99},
            ]},
            "options": {"results": [], "available": False},
        })
        self.assertEqual(report["orders_submitted"], 0)
        self.assertEqual(report["execution_mode"], "PAPER_ONLY")
        self.assertEqual([x["symbol"] for x in report["equity_candidates"]], ["ABC"])


class LocalAgentAPITests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        user = get_user_model()(username="local-agent-test")
        user.set_password("not-a-real-password")
        self.user = user
        self.client.force_authenticate(user=user)

    @patch("local_ai.views.ollama_status", return_value={"available": False})
    def test_status_is_available_without_ollama(self, _status):
        response = self.client.get("/api/local-ai/status/")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["ollama"]["available"])
        self.assertFalse(response.data["execution"]["live_enabled"])

    def test_chat_requires_a_message(self):
        response = self.client.post("/api/local-ai/chat/", {}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_scan_rejects_unknown_provider(self):
        response = self.client.post("/api/local-ai/scan/", {"provider": "demo"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_risk_check_rejects_invalid_long_stop(self):
        response = self.client.post("/api/local-ai/risk/check/", {
            "capital": 100000, "entry": 100, "stop_loss": 105,
            "max_daily_loss": 2000, "max_exposure": 50000,
        }, format="json")
        self.assertEqual(response.status_code, 400)
