from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from market.services import MarketDataError
from .services import analyze_multi_timeframe, analyze_symbol, backtest_symbol, scan_market


class SMCAnalyzeView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, symbol):
        try:
            payload = analyze_symbol(
                symbol,
                request.query_params.get("provider"),
                request.query_params.get("interval", "15min"),
                request.query_params.get("outputsize", 240),
            )
            return Response(payload)
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


class SMCScanView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        try:
            filters = {
                "bias": request.query_params.get("bias", "any"),
                "min_score": request.query_params.get("min_score", 0),
                "min_relative_volume": request.query_params.get("min_relative_volume"),
                "require_fresh_ob": request.query_params.get("require_fresh_ob", "").lower() in ("1", "true", "yes"),
            }
            weights = {
                "structure": request.query_params.get("weight_structure", 35),
                "momentum": request.query_params.get("weight_momentum", 25),
                "volume": request.query_params.get("weight_volume", 20),
                "indicator_alignment": request.query_params.get("weight_indicator_alignment", 20),
            }
            payload = scan_market(
                request.query_params.get("provider"),
                request.query_params.get("interval", "15min"),
                request.query_params.get("symbols"),
                request.query_params.get("limit", 40),
                filters=filters,
                weights=weights,
            )
            return Response(payload)
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


class SMCBacktestView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, symbol):
        try:
            reward_risk = float(request.query_params.get("reward_risk", 2.0))
            max_hold = int(request.query_params.get("max_hold", 30))
            payload = backtest_symbol(
                symbol,
                request.query_params.get("provider"),
                request.query_params.get("interval", "15min"),
                request.query_params.get("outputsize", 300),
                reward_risk,
                max_hold,
            )
            return Response(payload)
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


class SMCMultiTimeframeView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, symbol):
        intervals = request.query_params.get("intervals", "5min,15min,1h,4h").split(",")
        try:
            payload = analyze_multi_timeframe(
                symbol,
                request.query_params.get("provider"),
                intervals,
                request.query_params.get("outputsize", 180),
            )
            return Response(payload)
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
