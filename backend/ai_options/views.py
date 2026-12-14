from decimal import Decimal, InvalidOperation

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from market.services import MarketDataError, get_provider
from .analytics import (
    STRATEGY_PRESETS,
    calculate_option_charges,
    option_analytics,
    strategy_payoff,
)
from .data import archive_option_chain, get_option_chain
from .expiry import expiry_analytics
from .greeks import black_scholes_greeks
from .ml import train
from .models import OptionChainSnapshot, SmartAlert, SmartAlertEvent
from .risk import calculate_position_risk
from .signals import build_recommendation


class OptionsChainView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        provider = request.query_params.get('provider', 'upstox')
        try:
            payload = get_option_chain(provider, request.query_params.get('expiry'))
            archive_option_chain(payload)
            return Response({**payload, 'analytics': option_analytics(payload)})
        except MarketDataError as exc:
            return Response(
                {'detail': str(exc), 'source': provider, 'status': 'UNAVAILABLE'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )


class OptionChainHistoryView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        provider = request.query_params.get('provider', 'upstox').lower()
        if provider != 'upstox':
            return Response({
                'source': provider,
                'status': 'UNAVAILABLE',
                'detail': 'NIFTY option-chain history is archived only from the supported Upstox option-chain feed.',
                'snapshots': [],
            }, status=status.HTTP_501_NOT_IMPLEMENTED)

        try:
            limit = int(request.query_params.get('limit', '100'))
        except (TypeError, ValueError):
            return Response({'detail': 'limit must be an integer.'}, status=status.HTTP_400_BAD_REQUEST)
        limit = min(max(limit, 1), 500)
        expiry = request.query_params.get('expiry')
        query = OptionChainSnapshot.objects.filter(provider=provider, underlying='NIFTY')
        if expiry:
            query = query.filter(expiry=expiry)
        snapshots = list(query.order_by('-captured_at')[:limit])
        snapshots.reverse()

        strike_value = request.query_params.get('strike')
        option_type = request.query_params.get('option_type', '').upper()
        if strike_value not in (None, ''):
            try:
                strike = float(strike_value)
            except ValueError:
                return Response({'detail': 'strike must be numeric.'}, status=status.HTTP_400_BAD_REQUEST)
            if option_type not in ('CE', 'PE'):
                return Response({'detail': 'option_type must be CE or PE when strike is supplied.'}, status=status.HTTP_400_BAD_REQUEST)
            points = []
            for snapshot in snapshots:
                row = next(
                    (item for item in snapshot.chain if abs(float(item.get('strike', 0)) - strike) < 0.001),
                    None,
                )
                leg = (row or {}).get('call' if option_type == 'CE' else 'put') or {}
                if row is None:
                    continue
                points.append({
                    'captured_at': snapshot.captured_at.isoformat(),
                    'expiry': snapshot.expiry,
                    'spot': float(snapshot.spot),
                    'strike': strike,
                    'option_type': option_type,
                    'premium': leg.get('ltp'),
                    'bid': leg.get('bid'),
                    'ask': leg.get('ask'),
                    'oi': leg.get('oi'),
                    'iv': leg.get('iv'),
                    'volume': leg.get('volume'),
                })
            return Response({
                'source': provider,
                'underlying': 'NIFTY',
                'kind': 'CONTRACT_HISTORY',
                'count': len(points),
                'points': points,
                'disclaimer': 'Only observations captured after option-chain archiving was enabled are available. Missing contracts are omitted, not interpolated.',
            })

        return Response({
            'source': provider,
            'underlying': 'NIFTY',
            'kind': 'CHAIN_SNAPSHOT_HISTORY',
            'count': len(snapshots),
            'snapshots': [{
                'id': item.id,
                'expiry': item.expiry,
                'spot': float(item.spot),
                'atm_iv': float(item.atm_iv) if item.atm_iv is not None else None,
                'captured_at': item.captured_at.isoformat(),
                'strike_count': len(item.chain or []),
            } for item in snapshots],
            'disclaimer': 'This is an archive of snapshots observed by this TradeX installation, not a complete exchange historical options database.',
        })


class GreeksView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        try:
            result = black_scholes_greeks(
                float(request.query_params['spot']),
                float(request.query_params['strike']),
                float(request.query_params['days']),
                float(request.query_params.get('rate', '.07')),
                float(request.query_params['iv']),
                request.query_params['type'],
            )
            return Response(result)
        except (KeyError, TypeError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class GreeksSurfaceView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        try:
            spot = float(request.query_params['spot'])
            strike = float(request.query_params['strike'])
            days = float(request.query_params['days'])
            rate = float(request.query_params.get('rate', '.07'))
            iv = float(request.query_params['iv'])
            kind = request.query_params['type'].upper()
            spot_range = min(max(float(request.query_params.get('spot_range_pct', '5')), 0), 20) / 100
            iv_range = min(max(float(request.query_params.get('iv_range_pct', '30')), 0), 80) / 100
            points = min(max(int(request.query_params.get('points', '5')), 3), 9)
            if points % 2 == 0:
                points = min(points + 1, 9)
            if spot <= 0 or strike <= 0 or days <= 0 or iv <= 0 or kind not in ('CE', 'PE'):
                raise ValueError('Positive spot, strike, days, IV and CE/PE are required.')
            spots = [
                spot * (1 - spot_range + 2 * spot_range * index / (points - 1))
                for index in range(points)
            ]
            volatilities = [
                iv * (1 - iv_range + 2 * iv_range * index / (points - 1))
                for index in range(points)
            ]
            matrix = []
            for volatility in volatilities:
                row = []
                for scenario_spot in spots:
                    greeks = black_scholes_greeks(
                        scenario_spot, strike, days, rate, volatility, kind
                    )
                    row.append({
                        'delta': greeks['delta'],
                        'gamma': greeks['gamma'],
                        'theta_per_day': greeks['theta_per_day'],
                        'vega_per_1pct_iv': greeks['vega_per_1pct_iv'],
                    })
                matrix.append({'iv': volatility, 'values': row})
            return Response({
                'model': 'Black-Scholes-Merton',
                'option_type': kind,
                'strike': strike,
                'days_to_expiry': days,
                'spot_scenarios': spots,
                'iv_scenarios': volatilities,
                'surface': matrix,
                'assumptions': 'European exercise, continuous rates, constant volatility; dividends ignored.',
                'disclaimer': 'Model sensitivity only; not broker-calculated margin or a price forecast.',
            })
        except (KeyError, TypeError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class StrategyPayoffView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        try:
            legs = request.data.get('legs') or []
            spots = request.data.get('expiry_spots') or []
            if not spots:
                return Response({'detail': 'expiry_spots is required.'}, status=status.HTTP_400_BAD_REQUEST)
            return Response({
                'scenarios': [
                    {'spot': float(spot), 'pnl': strategy_payoff(legs, float(spot))}
                    for spot in spots
                ],
            })
        except (KeyError, TypeError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class StrategyPresetView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response({
            'presets': STRATEGY_PRESETS,
            'strike_offset_note': 'Offsets are in strike steps from ATM. Populate each leg with actual broker-returned strike/premium/quantity before calculating.',
        })


class StrategyChargesView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        try:
            legs = request.data.get('legs') or []
            schedule = request.data.get('schedule') or {}
            result = calculate_option_charges(legs, schedule)
            spots = request.data.get('expiry_spots') or []
            if spots:
                result['net_scenarios'] = [
                    {
                        'spot': float(spot),
                        'gross_pnl': strategy_payoff(legs, float(spot)),
                        'net_pnl_estimate': round(strategy_payoff(legs, float(spot)) - result['total_estimated_charges'], 2),
                    }
                    for spot in spots
                ]
            return Response(result)
        except (KeyError, TypeError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class AIRecommendationView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        provider_name = request.query_params.get('provider', 'upstox')
        try:
            provider = get_provider(provider_name)
            candles = provider.candles('NIFTY 50', interval=request.query_params.get('interval', '15min'), outputsize=300)
            chain = get_option_chain(provider_name, request.query_params.get('expiry'))
            archive_option_chain(chain)
            return Response(build_recommendation(candles, chain, provider_name, request.query_params.get('interval', '15min')))
        except (MarketDataError, ValueError) as exc:
            return Response({
                'signal': 'NO TRADE',
                'status': 'DATA_UNAVAILABLE',
                'reason': str(exc),
                'option': None,
                'entry': None,
                'stop_loss': None,
                'targets': [],
                'execution': 'DISABLED_RECOMMENDATION_ONLY',
            }, status=status.HTTP_503_SERVICE_UNAVAILABLE)


class ModelTrainView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        provider_name = request.data.get('provider', 'upstox')
        try:
            provider = get_provider(provider_name)
            candles = provider.candles('NIFTY 50', interval=request.data.get('interval', '15min'), outputsize=500)
            return Response({
                'metrics': train(candles, provider_name, request.data.get('interval', '15min')),
                'source': provider_name,
                'instrument': 'NIFTY 50',
            })
        except (MarketDataError, ValueError, RuntimeError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class ExpiryAnalyticsView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        provider_name = request.query_params.get('provider', 'upstox')
        try:
            chain = get_option_chain(provider_name, request.query_params.get('expiry'))
            archive_option_chain(chain)
            candles = get_provider(provider_name).candles('NIFTY 50', interval='1day', outputsize=260)
            historical_iv = OptionChainSnapshot.objects.filter(
                provider=provider_name,
                underlying='NIFTY',
                expiry=chain['expiry'],
                atm_iv__isnull=False,
            ).values_list('atm_iv', flat=True)
            return Response(expiry_analytics(chain, candles, historical_iv))
        except (MarketDataError, ValueError) as exc:
            return Response({'detail': str(exc), 'status': 'UNAVAILABLE'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)


class RiskCalculatorView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        try:
            result = calculate_position_risk(
                float(request.data['capital']),
                float(request.data['risk_percent']),
                float(request.data['entry']),
                float(request.data['stop_loss']),
                int(request.data.get('lot_size', 1)),
                float(request.data.get('daily_pnl', 0)),
                request.data.get('max_daily_loss'),
                float(request.data.get('exposure', 0)),
                request.data.get('max_exposure'),
            )
            return Response(result)
        except (KeyError, TypeError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class SmartAlertListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = SmartAlert.objects.filter(user=request.user)
        return Response([{
            'id': alert.id,
            'symbol': alert.symbol,
            'alert_type': alert.alert_type,
            'operator': alert.operator,
            'threshold': str(alert.threshold),
            'provider': alert.provider,
            'option_type': alert.option_type,
            'strike': str(alert.strike) if alert.strike is not None else None,
            'is_active': alert.is_active,
            'last_value': str(alert.last_value) if alert.last_value is not None else None,
            'triggered_at': alert.triggered_at,
        } for alert in rows])

    def post(self, request):
        data = request.data
        alert_type = str(data.get('alert_type', '')).upper()
        operator = str(data.get('operator', 'ABOVE')).upper()
        provider = str(data.get('provider', 'upstox')).lower()
        if alert_type not in dict(SmartAlert.ALERT_TYPES) or operator not in dict(SmartAlert.OPERATORS) or provider not in ('upstox', 'yahoo'):
            return Response({'detail': 'Choose a supported alert type, operator and provider.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            threshold = Decimal(str(data.get('threshold')))
            strike = Decimal(str(data['strike'])) if data.get('strike') not in (None, '') else None
            if not threshold.is_finite() or (strike is not None and not strike.is_finite()):
                raise InvalidOperation
        except (InvalidOperation, KeyError):
            return Response({'detail': 'A finite numeric threshold and, for contract alerts, a numeric strike are required.'}, status=status.HTTP_400_BAD_REQUEST)
        option_type = str(data.get('option_type', '')).upper()
        if alert_type in (SmartAlert.OPTION_PREMIUM, SmartAlert.OI, SmartAlert.IV) and (strike is None or strike <= 0 or option_type not in ('CE', 'PE')):
            return Response({'detail': 'Option premium, OI and IV alerts require a positive strike and CE/PE.'}, status=status.HTTP_400_BAD_REQUEST)
        if alert_type in (SmartAlert.OPTION_PREMIUM, SmartAlert.PCR, SmartAlert.OI, SmartAlert.IV) and provider != 'upstox':
            return Response({'detail': 'Yahoo Finance does not provide the supported NIFTY option-chain alert feed.'}, status=status.HTTP_400_BAD_REQUEST)
        alert = SmartAlert.objects.create(
            user=request.user,
            symbol=str(data.get('symbol', 'NIFTY')).upper(),
            alert_type=alert_type,
            operator=operator,
            threshold=threshold,
            provider=provider,
            option_type=option_type,
            strike=strike,
            instrument_key=str(data.get('instrument_key', '')),
        )
        return Response({'id': alert.id, 'is_active': alert.is_active, 'detail': 'Alert saved.'}, status=status.HTTP_201_CREATED)


class SmartAlertCheckView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        results = []
        overview_cache = {}
        chain_cache = {}
        for alert in SmartAlert.objects.filter(user=request.user, is_active=True):
            try:
                provider = get_provider(alert.provider)
                if alert.alert_type == SmartAlert.PRICE:
                    if alert.provider not in overview_cache:
                        overview_cache[alert.provider] = provider.overview()
                    overview = overview_cache[alert.provider]
                    target = alert.symbol.upper()
                    candidates = overview.get('indices', []) + overview.get('stocks', [])
                    item = next((row for row in candidates if str(row.get('symbol', '')).upper() in (target, 'NIFTY 50' if target == 'NIFTY' else target)), None)
                    if not item:
                        raise MarketDataError('Selected underlying is not present in the provider overview response.')
                    value = float(item.get('value', item.get('price')))
                else:
                    if alert.provider not in chain_cache:
                        chain_cache[alert.provider] = get_option_chain(alert.provider)
                        archive_option_chain(chain_cache[alert.provider])
                    chain = chain_cache[alert.provider]
                    if alert.alert_type == SmartAlert.PCR:
                        value = option_analytics(chain).get('pcr')
                    else:
                        row = next((item for item in chain['chain'] if alert.strike is not None and float(item['strike']) == float(alert.strike)), None)
                        if not row:
                            raise MarketDataError('Selected strike is not present in the current option chain.')
                        leg = row['call' if alert.option_type == 'CE' else 'put']
                        field = {
                            SmartAlert.OPTION_PREMIUM: 'ltp',
                            SmartAlert.OI: 'oi',
                            SmartAlert.IV: 'iv',
                        }[alert.alert_type]
                        value = leg.get(field)
                if value is None:
                    raise MarketDataError('The selected data field is unavailable from the provider.')
                triggered = float(value) >= float(alert.threshold) if alert.operator == SmartAlert.ABOVE else float(value) <= float(alert.threshold)
                alert.last_value = Decimal(str(value))
                if triggered:
                    alert.is_active = False
                    alert.triggered_at = timezone.now()
                alert.save(update_fields=['last_value', 'is_active', 'triggered_at'])
                if triggered:
                    SmartAlertEvent.objects.create(
                        user=request.user,
                        alert=alert,
                        symbol=alert.symbol,
                        alert_type=alert.alert_type,
                        provider=alert.provider,
                        value=Decimal(str(value)),
                        threshold=alert.threshold,
                        payload={'operator': alert.operator, 'option_type': alert.option_type, 'strike': str(alert.strike) if alert.strike is not None else None},
                    )
                results.append({
                    'id': alert.id,
                    'triggered': triggered,
                    'value': value,
                    'threshold': float(alert.threshold),
                    'symbol': alert.symbol,
                    'alert_type': alert.alert_type,
                    'triggered_at': alert.triggered_at,
                })
            except (MarketDataError, ValueError, TypeError) as exc:
                results.append({'id': alert.id, 'triggered': False, 'status': 'UNAVAILABLE', 'detail': str(exc)})
        return Response({'checked': len(results), 'results': results})


class SmartAlertDeleteView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, alert_id):
        alert = get_object_or_404(SmartAlert, user=request.user, id=alert_id)
        alert.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)



class SmartAlertEventListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            limit = int(request.query_params.get('limit', '100'))
        except (TypeError, ValueError):
            return Response({'detail': 'limit must be an integer.'}, status=status.HTTP_400_BAD_REQUEST)
        limit = min(max(limit, 1), 250)
        events = SmartAlertEvent.objects.filter(user=request.user).select_related('alert')[:limit]
        return Response([{
            'id': event.id,
            'alert_id': event.alert_id,
            'symbol': event.symbol,
            'alert_type': event.alert_type,
            'provider': event.provider,
            'value': str(event.value),
            'threshold': str(event.threshold),
            'payload': event.payload,
            'triggered_at': event.triggered_at,
        } for event in events])
