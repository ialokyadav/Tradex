from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from market.services import MarketDataError
from .models import SavedSMCScan
from .services import ALLOWED_INTERVALS, analyze_multi_timeframe, analyze_symbol, backtest_symbol, scan_market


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
            spread_bps = float(request.query_params.get("spread_bps", 0))
            slippage_bps = float(request.query_params.get("slippage_bps", 0))
            fee_per_unit = float(request.query_params.get("fee_per_unit_round_trip", 0))
            risk_budget_raw = request.query_params.get("risk_budget")
            risk_budget = float(risk_budget_raw) if risk_budget_raw not in (None, "") else None
            point_value = float(request.query_params.get("point_value", 1))
            quantity_step = int(request.query_params.get("quantity_step", 1))
            payload = backtest_symbol(
                symbol,
                request.query_params.get("provider"),
                request.query_params.get("interval", "15min"),
                request.query_params.get("outputsize", 300),
                reward_risk,
                max_hold,
                spread_bps,
                slippage_bps,
                fee_per_unit,
                risk_budget,
                point_value,
                quantity_step,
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


class SavedSMCScanListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        scans = SavedSMCScan.objects.filter(user=request.user)
        return Response([{
            'id': scan.id,
            'name': scan.name,
            'provider': scan.provider,
            'interval': scan.interval,
            'symbols': scan.symbols,
            'filters': scan.filters,
            'weights': scan.weights,
            'updated_at': scan.updated_at,
        } for scan in scans])

    def post(self, request):
        data = request.data
        name = str(data.get('name', '')).strip()
        provider = str(data.get('provider', '')).lower()
        interval = str(data.get('interval', '15min'))
        symbols = data.get('symbols') or []
        filters = data.get('filters') or {}
        weights = data.get('weights') or {}
        if not name or len(name) > 80:
            return Response({'detail': 'Scan name is required and must be at most 80 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        if provider not in ('upstox', 'yahoo') or interval not in ALLOWED_INTERVALS:
            return Response({'detail': 'Choose a supported provider and timeframe.'}, status=status.HTTP_400_BAD_REQUEST)
        if isinstance(symbols, str):
            symbols = [value.strip().upper() for value in symbols.split(',') if value.strip()]
        if not isinstance(symbols, list) or len(symbols) > 50:
            return Response({'detail': 'symbols must be a list of at most 50 symbols.'}, status=status.HTTP_400_BAD_REQUEST)
        symbols = [str(value).strip().upper() for value in symbols if str(value).strip()]
        if any(len(value) > 24 for value in symbols):
            return Response({'detail': 'Each symbol must be at most 24 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(filters, dict) or not isinstance(weights, dict):
            return Response({'detail': 'filters and weights must be objects.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            min_score = float(filters.get('min_score', 0))
            min_volume = filters.get('min_relative_volume')
            min_volume = float(min_volume) if min_volume not in (None, '') else None
            normalized_weights = {
                'structure': float(weights.get('structure', 35)),
                'momentum': float(weights.get('momentum', 25)),
                'volume': float(weights.get('volume', 20)),
                'indicator_alignment': float(weights.get('indicator_alignment', 20)),
            }
            bias = str(filters.get('bias', 'any')).lower()
            if bias not in ('any', 'bullish', 'bearish', 'neutral') or not 0 <= min_score <= 100:
                raise ValueError
            if min_volume is not None and min_volume < 0:
                raise ValueError
            if any(value < 0 for value in normalized_weights.values()) or sum(normalized_weights.values()) <= 0:
                raise ValueError
        except (TypeError, ValueError):
            return Response({'detail': 'Invalid scan filters or non-negative score weights.'}, status=status.HTTP_400_BAD_REQUEST)
        normalized_filters = {
            'bias': bias,
            'min_score': min_score,
            'min_relative_volume': min_volume,
            'require_fresh_ob': bool(filters.get('require_fresh_ob', False)),
        }
        scan, created = SavedSMCScan.objects.update_or_create(
            user=request.user,
            name=name,
            defaults={
                'provider': provider,
                'interval': interval,
                'symbols': symbols,
                'filters': normalized_filters,
                'weights': normalized_weights,
            },
        )
        return Response({
            'id': scan.id,
            'name': scan.name,
            'provider': scan.provider,
            'interval': scan.interval,
            'symbols': scan.symbols,
            'filters': scan.filters,
            'weights': scan.weights,
            'created': created,
            'detail': 'Saved scanner configuration.',
        }, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class SavedSMCScanDeleteView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, scan_id):
        deleted, _ = SavedSMCScan.objects.filter(user=request.user, id=scan_id).delete()
        if not deleted:
            return Response({'detail': 'Saved scan not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)
