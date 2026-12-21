from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from decimal import InvalidOperation
import json
from django.core.serializers.json import DjangoJSONEncoder
from django.shortcuts import get_object_or_404
from django.utils import timezone

from market.services import MarketDataError
from market.models import WatchlistItem
from ai_options.risk import calculate_position_risk
from .services import ollama_status, ask_ollama, scan_provider_market, build_agent_run_report
from .pulse_context import build_market_pulse_context
from .models import AgentRiskSettings, PaperPosition, ChatConversation, ChatMessage, AgentScanRun
from .execution import risk_settings_payload, position_payload, validate_risk_settings, run_paper_cycle


class LocalAIStatusView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response({
            "ollama": ollama_status(),
            "market_data": {
                "primary": "upstox",
                "fallback": "yahoo",
                "demo_data": False,
            },
            "execution": {
                "requested_mode": "automatic",
                "active_mode": "paper_only",
                "live_enabled": False,
                "reason": "Live broker order execution is not enabled for the local agent.",
            },
        })


class LocalAIChatView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        message = str(request.data.get("message", "")).strip()
        if not message or len(message) > 2000:
            return Response({"detail": "message is required and must be at most 2,000 characters."}, status=status.HTTP_400_BAD_REQUEST)
        context = request.data.get("context")
        if context is not None and not isinstance(context, (dict, list, str)):
            return Response({"detail": "context must be an object, array or string."}, status=status.HTTP_400_BAD_REQUEST)
        include_market_pulse = request.data.get("include_market_pulse", False)
        if not isinstance(include_market_pulse, bool):
            return Response({"detail": "include_market_pulse must be a boolean."}, status=status.HTTP_400_BAD_REQUEST)
        if include_market_pulse:
            try:
                selected_provider = request.data.get("provider")
                if not selected_provider and isinstance(context, dict):
                    selected_provider = context.get("provider")
                pulse_context = build_market_pulse_context(
                    provider_name=str(selected_provider or "upstox"),
                    symbol=request.data.get("pulse_symbol", "NIFTY"),
                    expiry=request.data.get("pulse_expiry") or None,
                )
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            except MarketDataError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
            if isinstance(context, dict):
                context = {**context, "market_pulse": pulse_context}
            else:
                context = {"existing_context": context, "market_pulse": pulse_context}
        conversation_id = request.data.get("conversation_id")
        if conversation_id is not None:
            conversation = get_object_or_404(ChatConversation, pk=conversation_id, user=request.user)
        else:
            conversation = ChatConversation.objects.create(
                user=request.user,
                title=message[:117] + ("..." if len(message) > 117 else ""),
            )
        history = list(conversation.messages.order_by("-created_at").values("role", "content")[:12])
        history.reverse()
        try:
            agent_settings, _ = AgentRiskSettings.objects.get_or_create(user=request.user)
            result = ask_ollama(message, context, history=history, model=agent_settings.ollama_model or None)
        except MarketDataError as exc:
            if not conversation.messages.exists():
                conversation.delete()
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        user_message = ChatMessage.objects.create(conversation=conversation, role="user", content=message)
        assistant_message = ChatMessage.objects.create(
            conversation=conversation, role="assistant",
            content=result["answer"], model=result["model"],
        )
        conversation.updated_at = timezone.now()
        conversation.save(update_fields=["updated_at"])
        return Response({
            **result,
            "conversation_id": conversation.id,
            "market_pulse_attached": include_market_pulse,
            "messages": [
                {"id": user_message.id, "role": user_message.role, "content": user_message.content, "created_at": user_message.created_at},
                {"id": assistant_message.id, "role": assistant_message.role, "content": assistant_message.content, "model": assistant_message.model, "created_at": assistant_message.created_at},
            ],
        })


class LocalAIChatHistoryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        conversation_id = request.query_params.get("conversation_id")
        if conversation_id:
            conversation = get_object_or_404(ChatConversation, pk=conversation_id, user=request.user)
        else:
            conversation = ChatConversation.objects.filter(user=request.user).first()
        if conversation is None:
            return Response({"conversation": None, "conversations": [], "messages": []})
        conversations = ChatConversation.objects.filter(user=request.user)[:30]
        messages = conversation.messages.order_by("created_at")[:100]
        return Response({
            "conversation": {"id": conversation.id, "title": conversation.title, "updated_at": conversation.updated_at},
            "conversations": [{"id": item.id, "title": item.title, "updated_at": item.updated_at} for item in conversations],
            "messages": [{"id": item.id, "role": item.role, "content": item.content, "model": item.model, "created_at": item.created_at} for item in messages],
        })

    def delete(self, request):
        conversation_id = request.query_params.get("conversation_id")
        queryset = ChatConversation.objects.filter(user=request.user)
        if conversation_id:
            get_object_or_404(queryset, pk=conversation_id).delete()
        else:
            queryset.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class LocalAIModelPreferenceView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        settings_item, _ = AgentRiskSettings.objects.get_or_create(user=request.user)
        status_data = ollama_status()
        selected = settings_item.ollama_model or status_data["configured_model"]
        return Response({
            "available": status_data["available"],
            "configured_model": status_data["configured_model"],
            "installed_models": status_data["installed_models"],
            "selected_model": selected,
            "model_installed": selected in status_data["installed_models"],
        })

    def post(self, request):
        model = str(request.data.get("model", "")).strip()
        if not model or len(model) > 80:
            return Response({"detail": "model must be a non-empty installed Ollama model name."}, status=status.HTTP_400_BAD_REQUEST)
        status_data = ollama_status()
        if not status_data["available"]:
            return Response({"detail": "Ollama is not reachable on the configured local endpoint."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        if model not in status_data["installed_models"]:
            return Response({"detail": "Choose a model that is already installed in Ollama. Pull it locally before selecting it."}, status=status.HTTP_400_BAD_REQUEST)
        settings_item, _ = AgentRiskSettings.objects.get_or_create(user=request.user)
        settings_item.ollama_model = model
        settings_item.save(update_fields=["ollama_model", "updated_at"])
        return Response({"selected_model": model, "model_installed": True})


class LocalMarketScanView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        provider = str(request.data.get("provider", "upstox")).lower()
        if provider not in ("upstox", "yahoo"):
            return Response({"detail": "provider must be upstox or yahoo."}, status=status.HTTP_400_BAD_REQUEST)
        interval = str(request.data.get("interval", "15min"))
        if interval not in ("5min", "15min", "30min", "1h", "4h", "1day"):
            return Response({"detail": "Unsupported scan interval."}, status=status.HTTP_400_BAD_REQUEST)
        symbols = request.data.get("symbols")
        if symbols is not None and (not isinstance(symbols, list) or len(symbols) > 50 or not all(isinstance(x, str) for x in symbols)):
            return Response({"detail": "symbols must be a list of up to 50 ticker strings."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            result = scan_provider_market(provider, interval, symbols, min(max(int(request.data.get("limit", 25)), 1), 40))
            return Response(result)
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response({"status": "UNAVAILABLE", "provider": provider, "detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)


def persist_agent_scan(user, scan, report, scope="MARKET_SCAN", symbols=None):
    run = AgentScanRun.objects.create(
        user=user,
        provider=scan["provider"],
        interval=str(scan.get("equities", {}).get("interval") or "15min"),
        scan_scope=scope,
        symbols=list(symbols or []),
        report=json.loads(json.dumps(report, cls=DjangoJSONEncoder)),
    )
    report["scan_run_id"] = run.id
    return report


class LocalAIScanHistoryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        runs = AgentScanRun.objects.filter(user=request.user)[:30]
        return Response({
            "count": len(runs),
            "results": [{
                "id": item.id,
                "provider": item.provider,
                "interval": item.interval,
                "scan_scope": item.scan_scope,
                "symbols": item.symbols,
                "report": item.report,
                "created_at": item.created_at,
            } for item in runs],
        })

    def delete(self, request, run_id):
        item = get_object_or_404(AgentScanRun, pk=run_id, user=request.user)
        item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class LocalAgentRunView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        provider = str(request.data.get("provider", "upstox")).lower()
        if provider not in ("upstox", "yahoo"):
            return Response({"detail": "provider must be upstox or yahoo."}, status=status.HTTP_400_BAD_REQUEST)
        interval = str(request.data.get("interval", "15min"))
        if interval not in ("5min", "15min", "30min", "1h", "4h", "1day"):
            return Response({"detail": "Unsupported scan interval."}, status=status.HTTP_400_BAD_REQUEST)
        symbols = request.data.get("symbols")
        if symbols is not None and (not isinstance(symbols, list) or len(symbols) > 50 or not all(isinstance(item, str) and item.strip() for item in symbols)):
            return Response({"detail": "symbols must be a list of up to 50 non-empty ticker strings."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            scan = scan_provider_market(
                provider,
                interval,
                symbols,
                min(max(int(request.data.get("limit", 25)), 1), 40),
            )
            report = build_agent_run_report(scan)
            report['paper_execution'] = run_paper_cycle(request.user, scan)
            persist_agent_scan(request.user, scan, report, symbols=symbols)
            return Response(report)
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response({"status": "UNAVAILABLE", "detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)


class LocalAIWatchlistRunView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        provider = str(request.data.get("provider", "upstox")).lower()
        if provider not in ("upstox", "yahoo"):
            return Response({"detail": "provider must be upstox or yahoo."}, status=status.HTTP_400_BAD_REQUEST)
        interval = str(request.data.get("interval", "15min"))
        if interval not in ("5min", "15min", "30min", "1h", "4h", "1day"):
            return Response({"detail": "Unsupported scan interval."}, status=status.HTTP_400_BAD_REQUEST)
        symbols = list(
            WatchlistItem.objects.filter(user=request.user)
            .order_by("symbol").values_list("symbol", flat=True)[:50]
        )
        if not symbols:
            return Response({"detail": "Your watchlist is empty. Add symbols before running an AI watchlist scan."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            scan = scan_provider_market(provider, interval, symbols, min(len(symbols), 40))
            report = build_agent_run_report(scan)
            report["scan_scope"] = "USER_WATCHLIST"
            report["symbols_scanned"] = symbols[:40]
            report["paper_execution"] = run_paper_cycle(request.user, scan)
            persist_agent_scan(request.user, scan, report, scope="USER_WATCHLIST", symbols=symbols[:40])
            return Response(report)
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response({"status": "UNAVAILABLE", "provider": provider, "detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)


class LocalRiskCheckView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            result = calculate_position_risk(
                capital=float(request.data["capital"]),
                risk_percent=float(request.data.get("risk_percent", 1)),
                entry=float(request.data["entry"]),
                stop_loss=float(request.data["stop_loss"]),
                lot_size=int(request.data.get("lot_size", 1)),
                daily_pnl=float(request.data.get("daily_pnl", 0)),
                max_daily_loss=(float(request.data["max_daily_loss"]) if request.data.get("max_daily_loss") not in (None, "") else None),
                exposure=float(request.data.get("exposure", 0)),
                max_exposure=(float(request.data["max_exposure"]) if request.data.get("max_exposure") not in (None, "") else None),
                side=str(request.data.get("side", "BUY")),
            )
            return Response(result)
        except KeyError as exc:
            return Response({"detail": f"Missing required field: {exc.args[0]}."}, status=status.HTTP_400_BAD_REQUEST)
        except (TypeError, ValueError, OverflowError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)



class LocalAgentRiskSettingsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        item, _ = AgentRiskSettings.objects.get_or_create(user=request.user)
        return Response(risk_settings_payload(item))

    def post(self, request):
        item, _ = AgentRiskSettings.objects.get_or_create(user=request.user)
        try:
            values = validate_risk_settings(request.data, item)
        except (ValueError, TypeError, InvalidOperation, OverflowError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        for key, value in values.items():
            setattr(item, key, value)
        item.save()
        return Response(risk_settings_payload(item))


class LocalPaperPositionsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = PaperPosition.objects.filter(user=request.user).order_by("-opened_at")[:100]
        open_rows = PaperPosition.objects.filter(user=request.user, status="OPEN")
        return Response({
            "count": len(rows),
            "open_count": open_rows.count(),
            "results": [position_payload(item) for item in rows],
            "scope": "Simulated equity positions only. These are not broker orders or actual fills.",
        })
