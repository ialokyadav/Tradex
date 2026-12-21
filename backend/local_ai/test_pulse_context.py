from unittest import TestCase
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase as DjangoTestCase
from rest_framework.test import APIClient

from market.services import MarketDataError
from .pulse_context import build_market_pulse_context


class MarketPulseContextTests(TestCase):
    @patch("local_ai.pulse_context.get_index_derivatives")
    @patch("local_ai.pulse_context.get_institutional_activity")
    @patch("local_ai.pulse_context.get_provider")
    def test_context_combines_provider_nse_and_derivatives_evidence(
        self, get_provider, get_activity, get_derivatives
    ):
        provider = get_provider.return_value
        provider.name = "upstox"
        provider.overview.return_value = {
            "updated_at": "2026-12-21T09:15:00+05:30",
            "indices": [
                {"symbol": "NIFTY 50", "value": 25000, "change": 0.4},
                {"symbol": "OTHER", "value": 10, "change": 1},
            ],
            "sectors": [{"name": "IT", "change": 0.5}],
        }
        get_activity.return_value = {
            "updated_at": "2026-12-21T09:16:00+05:30",
            "flows": {"as_of": "2026-12-20", "rows": [{"category": "FII", "net": 100}]},
            "participant_positions": {"as_of": "2026-12-20", "rows": [{"participant": "FII"}]},
        }
        get_derivatives.return_value = {"supported": True, "put_call_ratio_oi": 1.1}

        result = build_market_pulse_context("upstox", "NIFTY")

        self.assertEqual(result["market"]["indices"], [{"symbol": "NIFTY 50", "value": 25000, "change": 0.4}])
        self.assertEqual(result["institutional"]["flows"]["rows"][0]["category"], "FII")
        self.assertEqual(result["derivatives"]["put_call_ratio_oi"], 1.1)
        get_derivatives.assert_called_once_with(provider, "NIFTY", None)

    @patch("local_ai.pulse_context.get_index_derivatives")
    @patch("local_ai.pulse_context.get_institutional_activity", side_effect=MarketDataError("NSE unavailable"))
    @patch("local_ai.pulse_context.get_provider")
    def test_missing_feeds_are_reported_without_inventing_values(
        self, get_provider, _get_activity, get_derivatives
    ):
        provider = get_provider.return_value
        provider.name = "yahoo"
        provider.overview.side_effect = MarketDataError("Quote unavailable")
        get_derivatives.return_value = {"supported": False, "source": "yahoo"}

        result = build_market_pulse_context("yahoo", "NIFTY")

        self.assertEqual(result["market"]["indices"], [])
        self.assertEqual(result["market"]["error"], "Quote unavailable")
        self.assertEqual(result["institutional"]["flows"], {})
        self.assertFalse(result["derivatives"]["supported"])


class LocalAIChatPulseContextAPITests(DjangoTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="logicgrid-pulse-test", password="test-password"
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    @patch("local_ai.views.ask_ollama", return_value={"answer": "Evidence reviewed.", "model": "test-model"})
    @patch("local_ai.views.build_market_pulse_context", return_value={"provider": "upstox", "derivatives": {"supported": True}})
    def test_chat_attaches_live_pulse_context_when_requested(self, build_context, ask):
        response = self.client.post("/api/local-ai/chat/", {
            "message": "Analyze NIFTY with Market Pulse.",
            "provider": "upstox",
            "include_market_pulse": True,
            "pulse_symbol": "NIFTY",
            "context": {"provider": "upstox"},
        }, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["market_pulse_attached"])
        supplied_context = ask.call_args.args[1]
        self.assertEqual(supplied_context["market_pulse"]["provider"], "upstox")
        build_context.assert_called_once()
