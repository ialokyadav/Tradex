from unittest.mock import patch
from decimal import Decimal

from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from django.contrib.auth import get_user_model

from market.services import MarketDataError
from market.models import WatchlistItem
from .services import build_agent_run_report, scan_provider_market
from .models import AgentRiskSettings, PaperPosition, ChatConversation, ChatMessage, AgentScanRun
from .execution import run_paper_cycle, validate_risk_settings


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

    @patch("local_ai.services.get_option_chain", side_effect=MarketDataError("Option chain unavailable"))
    @patch("local_ai.services.scan_market", return_value={"results": [{"symbol": "ABC"}]})
    def test_missing_option_chain_does_not_discard_equity_scan(self, _equity_scan, _option_chain):
        result = scan_provider_market("upstox")
        self.assertEqual(result["equities"]["results"][0]["symbol"], "ABC")
        self.assertFalse(result["options"]["available"])
        self.assertEqual(result["options"]["results"], [])



class AgentRiskSettingsValidationTests(SimpleTestCase):
    def test_auto_paper_requires_a_valid_capital_and_limits(self):
        values = validate_risk_settings({
            "paper_capital": "100000",
            "risk_percent": "0.5",
            "max_daily_loss_percent": "2",
            "max_exposure_percent": "50",
            "max_open_positions": 3,
            "max_trades_per_day": 5,
            "auto_paper_enabled": True,
            "kill_switch_enabled": False,
        })
        self.assertEqual(str(values["paper_capital"]), "100000")
        self.assertTrue(values["auto_paper_enabled"])

    def test_risk_percent_above_hard_cap_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_risk_settings({"risk_percent": "2.01"})


class PaperExecutionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="paper-agent-test", password="test-password"
        )
        self.settings = AgentRiskSettings.objects.create(
            user=self.user, paper_capital="100000", risk_percent="0.5",
            max_daily_loss_percent="2", max_exposure_percent="50",
            max_open_positions=3, max_trades_per_day=5,
            auto_paper_enabled=True,
        )
        self.scan = {
            "provider": "upstox",
            "equities": {"interval": "15min", "results": [
                {"symbol": "ABC", "bias": "bullish", "score": 82,
                 "last_price": 100, "atr": 2, "last_candle_time": timezone.now().isoformat()},
            ]},
            "options": {"available": True, "results": []},
        }

    def test_automatic_paper_cycle_opens_risk_sized_position(self):
        result = run_paper_cycle(self.user, self.scan)
        position = PaperPosition.objects.get(user=self.user)
        self.assertEqual(result["opened"], ["ABC"])
        self.assertEqual(position.side, "LONG")
        self.assertGreater(position.quantity, 0)
        self.assertEqual(position.stop_loss, Decimal("97.0000"))
        self.assertEqual(position.target_price, Decimal("106.0000"))
        self.assertEqual(result["orders_submitted"], 0)

    def test_idempotency_prevents_repeated_entry_for_same_symbol_day(self):
        run_paper_cycle(self.user, self.scan)
        run_paper_cycle(self.user, self.scan)
        self.assertEqual(PaperPosition.objects.filter(user=self.user).count(), 1)

    def test_kill_switch_blocks_new_paper_positions(self):
        self.settings.kill_switch_enabled = True
        self.settings.save()
        result = run_paper_cycle(self.user, self.scan)
        self.assertEqual(result["opened"], [])
        self.assertEqual(PaperPosition.objects.filter(user=self.user).count(), 0)

    def test_auto_paper_disabled_by_default(self):
        self.settings.auto_paper_enabled = False
        self.settings.save()
        result = run_paper_cycle(self.user, self.scan)
        self.assertEqual(result["opened"], [])
        self.assertEqual(PaperPosition.objects.filter(user=self.user).count(), 0)

    def test_missing_atr_never_creates_position(self):
        self.scan["equities"]["results"][0].pop("atr")
        result = run_paper_cycle(self.user, self.scan)
        self.assertEqual(result["opened"], [])
        self.assertEqual(PaperPosition.objects.filter(user=self.user).count(), 0)

    def test_stale_provider_candle_cannot_open_position(self):
        self.scan["equities"]["results"][0]["last_candle_time"] = "2020-01-01T09:15:00+05:30"
        result = run_paper_cycle(self.user, self.scan)
        self.assertEqual(result["opened"], [])
        self.assertEqual(PaperPosition.objects.filter(user=self.user).count(), 0)

    def test_missing_provider_timestamp_cannot_open_position(self):
        self.scan["equities"]["results"][0].pop("last_candle_time")
        result = run_paper_cycle(self.user, self.scan)
        self.assertEqual(result["opened"], [])
        self.assertEqual(PaperPosition.objects.filter(user=self.user).count(), 0)


    def test_open_position_risk_is_reserved_against_daily_loss_cap(self):
        self.settings.max_daily_loss_percent = "0.1"
        self.settings.save()
        result = run_paper_cycle(self.user, self.scan)
        self.assertEqual(result["opened"], [])
        self.assertTrue(any("remaining daily loss budget" in item for item in result["skipped"]))
        self.assertEqual(PaperPosition.objects.filter(user=self.user).count(), 0)

    def test_paper_position_closes_when_fresh_mark_crosses_stop(self):
        run_paper_cycle(self.user, self.scan)
        self.scan["equities"]["results"][0]["last_price"] = 96
        self.scan["equities"]["results"][0]["bias"] = "bearish"
        result = run_paper_cycle(self.user, self.scan)
        position = PaperPosition.objects.get(user=self.user)
        self.assertEqual(result["closed"], ["ABC"])
        self.assertEqual(position.status, "CLOSED")
        self.assertEqual(position.close_reason, "STOP_LOSS")
        self.assertLess(position.realized_pnl, 0)


class AgentRiskSettingsAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="agent-settings-test", password="test-password"
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_settings_are_disabled_by_default(self):
        response = self.client.get("/api/local-ai/risk/settings/")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["auto_paper_enabled"])
        self.assertIsNone(response.data["paper_capital"])

    def test_settings_reject_risk_above_two_percent(self):
        response = self.client.post("/api/local-ai/risk/settings/", {
            "paper_capital": 100000,
            "risk_percent": 3,
        }, format="json")
        self.assertEqual(response.status_code, 400)

    def test_settings_can_enable_paper_only_with_explicit_capital(self):
        response = self.client.post("/api/local-ai/risk/settings/", {
            "paper_capital": 100000,
            "risk_percent": 0.5,
            "max_daily_loss_percent": 2,
            "max_exposure_percent": 50,
            "max_open_positions": 3,
            "max_trades_per_day": 5,
            "auto_paper_enabled": True,
            "kill_switch_enabled": False,
        }, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["auto_paper_enabled"])



class LocalAIConversationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="chat-owner", password="test-password")
        self.other = get_user_model().objects.create_user(username="chat-other", password="test-password")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    @patch("local_ai.views.ask_ollama")
    def test_chat_creates_and_persists_user_and_assistant_messages(self, ask):
        ask.return_value = {"model": "qwen2.5:3b", "answer": "Market is mixed; wait for confirmation."}
        response = self.client.post("/api/local-ai/chat/", {"message": "Analyse NIFTY"}, format="json")
        self.assertEqual(response.status_code, 200)
        conversation = ChatConversation.objects.get(user=self.user)
        self.assertEqual(conversation.messages.count(), 2)
        self.assertEqual(response.data["conversation_id"], conversation.id)

    @patch("local_ai.views.ask_ollama")
    def test_chat_passes_only_same_conversation_history(self, ask):
        conversation = ChatConversation.objects.create(user=self.user, title="Prior chat")
        ChatMessage.objects.create(conversation=conversation, role="user", content="Earlier question")
        ChatMessage.objects.create(conversation=conversation, role="assistant", content="Earlier answer")
        ask.return_value = {"model": "qwen2.5:3b", "answer": "Follow-up answer"}
        response = self.client.post("/api/local-ai/chat/", {
            "message": "Continue", "conversation_id": conversation.id,
        }, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ask.call_args.kwargs["history"][0]["content"], "Earlier question")

    def test_user_cannot_read_another_users_conversation(self):
        conversation = ChatConversation.objects.create(user=self.other, title="Private")
        response = self.client.get("/api/local-ai/chat/history/?conversation_id=" + str(conversation.id))
        self.assertEqual(response.status_code, 404)

    def test_history_can_be_cleared_without_touching_other_users(self):
        own = ChatConversation.objects.create(user=self.user)
        foreign = ChatConversation.objects.create(user=self.other)
        response = self.client.delete("/api/local-ai/chat/history/?conversation_id=" + str(own.id))
        self.assertEqual(response.status_code, 204)
        self.assertFalse(ChatConversation.objects.filter(pk=own.id).exists())
        self.assertTrue(ChatConversation.objects.filter(pk=foreign.id).exists())


class LocalOllamaHistoryPayloadTests(SimpleTestCase):
    @patch("local_ai.services.requests.post")
    def test_ollama_receives_recent_conversation_history(self, post):
        response = post.return_value
        response.json.return_value = {"message": {"content": "A cautious answer."}}
        response.raise_for_status.return_value = None
        history = [
            {"role": "user", "content": "Earlier question"},
            {"role": "assistant", "content": "Earlier answer"},
        ]
        from .services import ask_ollama
        result = ask_ollama("Current question", {"ticker": "NIFTY"}, history=history)
        self.assertEqual(result["answer"], "A cautious answer.")
        messages = post.call_args.kwargs["json"]["messages"]
        self.assertEqual(messages[1]["content"], "Earlier question")
        self.assertEqual(messages[2]["content"], "Earlier answer")
        self.assertIn("Current question", messages[3]["content"])

    @patch("local_ai.services.requests.post")
    def test_ollama_history_is_bounded_to_twelve_messages(self, post):
        response = post.return_value
        response.json.return_value = {"message": {"content": "Answer"}}
        response.raise_for_status.return_value = None
        history = [{"role": "user", "content": f"Question {i}"} for i in range(20)]
        from .services import ask_ollama
        ask_ollama("Latest", history=history)
        messages = post.call_args.kwargs["json"]["messages"]
        self.assertEqual(len(messages), 14)
        self.assertEqual(messages[1]["content"], "Question 8")


class LocalAgentRunValidationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="agent-run-validation", password="test-password")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_agent_run_rejects_unsupported_timeframe(self):
        response = self.client.post("/api/local-ai/agent/run/", {"interval": "2min"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_agent_run_rejects_invalid_custom_symbol_list(self):
        response = self.client.post("/api/local-ai/agent/run/", {"symbols": "NIFTY"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_agent_run_rejects_blank_custom_symbols(self):
        response = self.client.post("/api/local-ai/agent/run/", {"symbols": ["NIFTY", " "]}, format="json")
        self.assertEqual(response.status_code, 400)


class LocalAIModelPreferenceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="model-preference-test", password="test-password")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    @patch("local_ai.views.ollama_status")
    def test_model_list_is_scoped_to_installed_ollama_models(self, status_mock):
        status_mock.return_value = {
            "available": True, "configured_model": "qwen2.5:3b",
            "installed_models": ["qwen2.5:3b", "gemma3:1b"],
        }
        response = self.client.get("/api/local-ai/model/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["installed_models"], ["qwen2.5:3b", "gemma3:1b"])

    @patch("local_ai.views.ollama_status")
    def test_user_can_select_only_an_installed_model(self, status_mock):
        status_mock.return_value = {
            "available": True, "configured_model": "qwen2.5:3b",
            "installed_models": ["qwen2.5:3b", "gemma3:1b"],
        }
        response = self.client.post("/api/local-ai/model/", {"model": "gemma3:1b"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(AgentRiskSettings.objects.get(user=self.user).ollama_model, "gemma3:1b")

    @patch("local_ai.views.ollama_status")
    def test_uninstalled_model_cannot_be_selected(self, status_mock):
        status_mock.return_value = {
            "available": True, "configured_model": "qwen2.5:3b",
            "installed_models": ["qwen2.5:3b"],
        }
        response = self.client.post("/api/local-ai/model/", {"model": "not-installed:latest"}, format="json")
        self.assertEqual(response.status_code, 400)


    @patch("local_ai.services.requests.post")
    def test_selected_model_is_used_for_local_inference(self, post):
        response = post.return_value
        response.json.return_value = {"message": {"content": "Selected model response."}}
        response.raise_for_status.return_value = None
        from .services import ask_ollama
        result = ask_ollama("Hello", model="gemma3:1b")
        self.assertEqual(result["model"], "gemma3:1b")
        self.assertEqual(post.call_args.kwargs["json"]["model"], "gemma3:1b")


class LocalAIWatchlistScanTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="ai-watchlist-owner", password="test-password")
        self.other = get_user_model().objects.create_user(username="ai-watchlist-other", password="test-password")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_empty_watchlist_is_rejected(self):
        response = self.client.post("/api/local-ai/agent/watchlist/", {}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("watchlist is empty", response.data["detail"])

    @patch("local_ai.views.run_paper_cycle")
    @patch("local_ai.views.scan_provider_market")
    def test_watchlist_scan_uses_only_authenticated_users_symbols(self, scan, paper):
        WatchlistItem.objects.create(user=self.user, symbol="TCS")
        WatchlistItem.objects.create(user=self.user, symbol="RELIANCE")
        WatchlistItem.objects.create(user=self.other, symbol="INFY")
        scan.return_value = {
            "provider": "upstox",
            "equities": {"results": [], "interval": "1h"},
            "options": {"results": [], "available": False},
        }
        paper.return_value = {"mode": "PAPER_ONLY", "opened": [], "closed": [], "skipped": [], "orders_submitted": 0}
        response = self.client.post("/api/local-ai/agent/watchlist/", {
            "provider": "upstox", "interval": "1h",
        }, format="json")
        self.assertEqual(response.status_code, 200)
        scan.assert_called_once_with("upstox", "1h", ["RELIANCE", "TCS"], 2)
        self.assertEqual(response.data["scan_scope"], "USER_WATCHLIST")
        self.assertEqual(response.data["symbols_scanned"], ["RELIANCE", "TCS"])

    def test_watchlist_scan_rejects_invalid_interval(self):
        WatchlistItem.objects.create(user=self.user, symbol="TCS")
        response = self.client.post("/api/local-ai/agent/watchlist/", {
            "interval": "2min",
        }, format="json")
        self.assertEqual(response.status_code, 400)


class LocalAIScanHistoryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="scan-history-owner", password="test-password")
        self.other = get_user_model().objects.create_user(username="scan-history-other", password="test-password")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    @patch("local_ai.views.run_paper_cycle")
    @patch("local_ai.views.scan_provider_market")
    def test_market_scan_is_saved_and_returned_in_private_history(self, scan, paper):
        scan.return_value = {
            "provider": "yahoo",
            "equities": {"interval": "1h", "results": []},
            "options": {"results": [], "available": False},
        }
        paper.return_value = {"mode": "PAPER_ONLY", "opened": [], "closed": [], "skipped": [], "orders_submitted": 0}
        response = self.client.post("/api/local-ai/agent/run/", {
            "provider": "yahoo", "interval": "1h", "symbols": ["TCS"],
        }, format="json")
        self.assertEqual(response.status_code, 200)
        run = AgentScanRun.objects.get(user=self.user)
        self.assertEqual(run.provider, "yahoo")
        self.assertEqual(run.interval, "1h")
        self.assertEqual(run.symbols, ["TCS"])
        self.assertEqual(response.data["scan_run_id"], run.id)
        history = self.client.get("/api/local-ai/history/scans/")
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.data["results"][0]["id"], run.id)

    @patch("local_ai.views.run_paper_cycle")
    @patch("local_ai.views.scan_provider_market")
    def test_watchlist_scan_is_saved_with_watchlist_scope(self, scan, paper):
        WatchlistItem.objects.create(user=self.user, symbol="INFY")
        scan.return_value = {
            "provider": "upstox",
            "equities": {"interval": "15min", "results": []},
            "options": {"results": [], "available": False},
        }
        paper.return_value = {"mode": "PAPER_ONLY", "opened": [], "closed": [], "skipped": [], "orders_submitted": 0}
        response = self.client.post("/api/local-ai/agent/watchlist/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        run = AgentScanRun.objects.get(user=self.user)
        self.assertEqual(run.scan_scope, "USER_WATCHLIST")
        self.assertEqual(run.symbols, ["INFY"])

    def test_scan_history_isolated_between_users(self):
        own = AgentScanRun.objects.create(user=self.user, provider="yahoo", symbols=["TCS"], report={"status": "SCAN_COMPLETE"})
        AgentScanRun.objects.create(user=self.other, provider="upstox", symbols=["INFY"], report={"status": "SCAN_COMPLETE"})
        response = self.client.get("/api/local-ai/history/scans/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["id"] for item in response.data["results"]], [own.id])

    def test_user_can_delete_only_their_own_scan_run(self):
        own = AgentScanRun.objects.create(user=self.user, provider="yahoo")
        foreign = AgentScanRun.objects.create(user=self.other, provider="upstox")
        response = self.client.delete(f"/api/local-ai/history/scans/{own.id}/")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(AgentScanRun.objects.filter(pk=own.id).exists())
        self.assertTrue(AgentScanRun.objects.filter(pk=foreign.id).exists())


class ScheduledAIWatchlistMonitorTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="scheduled-watchlist-user", password="test-password")
        self.preference = AgentRiskSettings.objects.create(
            user=self.user,
            ai_watchlist_monitor_enabled=True,
            ai_watchlist_provider="yahoo",
            ai_watchlist_interval="1h",
            ai_watchlist_min_score=75,
        )
        WatchlistItem.objects.create(user=self.user, symbol="TCS")
        WatchlistItem.objects.create(user=self.user, symbol="RELIANCE")

    @patch("local_ai.management.commands.scan_ai_watchlists.run_paper_cycle")
    @patch("local_ai.management.commands.scan_ai_watchlists.scan_provider_market")
    def test_scheduled_command_scans_and_persists_enabled_user_watchlist(self, scan, paper):
        scan.return_value = {
            "provider": "yahoo",
            "equities": {"interval": "1h", "results": []},
            "options": {"available": False, "results": []},
        }
        paper.return_value = {"mode": "PAPER_ONLY", "opened": [], "closed": [], "skipped": [], "orders_submitted": 0}
        from django.core.management import call_command
        call_command("scan_ai_watchlists")
        scan.assert_called_once_with("yahoo", "1h", ["RELIANCE", "TCS"], 2)
        run = AgentScanRun.objects.get(user=self.user)
        self.assertEqual(run.scan_scope, "USER_WATCHLIST")
        self.assertEqual(run.symbols, ["RELIANCE", "TCS"])
        self.assertIn("75/100", run.report["candidate_policy"])

    @patch("local_ai.management.commands.scan_ai_watchlists.scan_provider_market")
    def test_disabled_monitor_does_not_call_provider(self, scan):
        self.preference.ai_watchlist_monitor_enabled = False
        self.preference.save()
        from django.core.management import call_command
        call_command("scan_ai_watchlists")
        scan.assert_not_called()
        self.assertFalse(AgentScanRun.objects.filter(user=self.user).exists())

    def test_watchlist_monitor_settings_default_to_disabled(self):
        other = get_user_model().objects.create_user(username="watchlist-monitor-default", password="test-password")
        response = APIClient()
        response.force_authenticate(user=other)
        settings_response = response.get("/api/local-ai/risk/settings/")
        self.assertFalse(settings_response.data["ai_watchlist_monitor_enabled"])
        self.assertEqual(settings_response.data["ai_watchlist_provider"], "upstox")


class AIWatchlistMonitorSettingsValidationTests(SimpleTestCase):
    def test_monitor_provider_must_be_supported(self):
        with self.assertRaises(ValueError):
            validate_risk_settings({"ai_watchlist_provider": "demo"})

    def test_monitor_score_must_be_between_fifty_and_ninety_five(self):
        with self.assertRaises(ValueError):
            validate_risk_settings({"ai_watchlist_min_score": 99})


class AIWatchlistMonitorSettingsAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="monitor-settings-api", password="test-password")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_user_can_enable_and_configure_scheduled_monitor(self):
        response = self.client.post("/api/local-ai/risk/settings/", {
            "ai_watchlist_monitor_enabled": True,
            "ai_watchlist_provider": "yahoo",
            "ai_watchlist_interval": "1h",
            "ai_watchlist_min_score": 80,
        }, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["ai_watchlist_monitor_enabled"])
        self.assertEqual(response.data["ai_watchlist_provider"], "yahoo")
        self.assertEqual(response.data["ai_watchlist_interval"], "1h")
        self.assertEqual(response.data["ai_watchlist_min_score"], 80)

    def test_monitor_rejects_unsupported_provider(self):
        response = self.client.post("/api/local-ai/risk/settings/", {
            "ai_watchlist_provider": "demo",
        }, format="json")
        self.assertEqual(response.status_code, 400)


class PaperExecutionConfiguredScoreTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="paper-score-threshold", password="test-password")
        AgentRiskSettings.objects.create(
            user=self.user, paper_capital="100000", auto_paper_enabled=True,
            risk_percent="0.5", max_daily_loss_percent="2", max_exposure_percent="50",
        )
        self.scan = {
            "provider": "upstox",
            "equities": {"interval": "15min", "results": [{
                "symbol": "ABC", "bias": "bullish", "score": 75,
                "last_price": 100, "atr": 2, "last_candle_time": timezone.now().isoformat(),
            }]},
            "options": {"available": False, "results": []},
        }

    def test_custom_minimum_score_is_applied_to_paper_entries(self):
        result = run_paper_cycle(self.user, self.scan, min_score=80)
        self.assertEqual(result["opened"], [])
        self.assertEqual(PaperPosition.objects.filter(user=self.user).count(), 0)
