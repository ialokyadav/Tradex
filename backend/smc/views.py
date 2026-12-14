from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from market.services import MarketDataError
from .services import analyze_symbol, backtest_symbol, scan_market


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
            payload = scan_market(
                request.query_params.get("provider"),
                request.query_params.get("interval", "15min"),
                request.query_params.get("symbols"),
                request.query_params.get("limit", 40),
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
