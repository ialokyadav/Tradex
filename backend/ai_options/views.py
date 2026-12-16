from datetime import date, timedelta
import math
import re
from decimal import Decimal, InvalidOperation
import os
import warnings
from PIL import Image
from django.http import FileResponse
from django.utils.text import get_valid_filename
from rest_framework.parsers import FormParser, MultiPartParser

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from market.services import MarketDataError, get_provider
from .analytics import (
    STRATEGY_PRESETS,
    calculate_option_charges,
    calendar_diagonal_strategy_payoff,
    option_analytics,
    strategy_payoff,
    strategy_risk_profile,
)
from .data import archive_option_chain, enrich_option_chain_quotes, get_option_chain, get_option_contracts
from .expiry import expiry_analytics
from .greeks import black_scholes_greeks
from .ml import train
from .models import BrokerTradeFill, OptionChainSnapshot, OptionTrade, OptionTradeEvidence, PaperSignal, SmartAlert, SmartAlertEvent, UserRiskProfile, RiskPreset, StrategyRiskBudget
from .permissions import IsBrokerAccountUser
from .premium_ml import forecast_chain_premiums, train_premium_forecaster
from .risk import calculate_position_risk
from .signals import build_recommendation
from .paper import evaluate_paper_signal
from .portfolio import build_broker_derivatives_exposure, build_broker_equity_exposure, build_cross_asset_exposure, build_cross_asset_stress, build_cross_asset_volatility_time_stress, build_correlation_matrix, daily_returns, weighted_portfolio_metrics
from .portfolio_history import broker_equity_historical_var, record_broker_equity_snapshot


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
                'source': provider_name,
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
                'risk_profile': strategy_risk_profile(legs),
            })
        except (KeyError, TypeError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class CalendarDiagonalPayoffView(APIView):
    """Scenario analysis for calendar/diagonal spreads across multiple expiries."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        try:
            result = calendar_diagonal_strategy_payoff(
                legs=request.data.get('legs'),
                spot_scenarios=request.data.get('spot_scenarios'),
                target_date=request.data.get('target_date'),
                risk_free_rate_percent=request.data.get('risk_free_rate_percent', 7),
                charges=request.data.get('charges', 0),
            )
            return Response(result)
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class StrategyCompareView(APIView):
    """Compare multiple same-expiry option-only strategies across shared expiry spots."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        strategies = request.data.get('strategies')
        spots = request.data.get('expiry_spots')
        schedule = request.data.get('schedule')
        if not isinstance(strategies, list) or not 2 <= len(strategies) <= 8:
            return Response({'detail': 'Provide between two and eight strategies to compare.'}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(spots, list) or not 3 <= len(spots) <= 101:
            return Response({'detail': 'Provide between three and 101 expiry_spots.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            normalized_spots = [float(value) for value in spots]
            if any(not math.isfinite(value) or value <= 0 for value in normalized_spots):
                raise ValueError('Expiry spot scenarios must be finite positive numbers.')
            normalized_spots = sorted(set(normalized_spots))
            if len(normalized_spots) < 3:
                raise ValueError('Provide at least three distinct expiry spot scenarios.')

            results = []
            for index, strategy in enumerate(strategies):
                if not isinstance(strategy, dict):
                    raise ValueError('Each strategy must be an object with name and legs.')
                name = str(strategy.get('name') or f'Strategy {index + 1}')[:80]
                legs = strategy.get('legs')
                gross = [
                    {'spot': spot, 'pnl': strategy_payoff(legs, spot)}
                    for spot in normalized_spots
                ]
                risk = strategy_risk_profile(legs)
                charge_result = calculate_option_charges(legs, schedule) if isinstance(schedule, dict) else None
                results.append({
                    'name': name,
                    'leg_count': len(legs),
                    'gross_scenarios': gross,
                    'risk_profile': risk,
                    'charges': charge_result,
                    'net_scenarios': [
                        {
                            'spot': item['spot'],
                            'pnl': round(item['pnl'] - charge_result['total_estimated_charges'], 2) if charge_result else None,
                        }
                        for item in gross
                    ],
                    'same_expiry_only': True,
                })

            return Response({
                'expiry_spots': normalized_spots,
                'strategies': results,
                'method': 'Compares expiry intrinsic-value payoffs and exact piecewise-linear risk profiles using the submitted per-leg strikes, premiums and quantities.',
                'limitations': 'Option-only, single-expiry comparison. Calendar/diagonal spreads, stock legs, live margin, fills, bid/ask spread, brokerage schedules and assignment/early-exercise effects require separate modeling. Charge estimates appear only when a user-supplied schedule is included.',
            })
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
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
            chain = enrich_option_chain_quotes(chain)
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
            ).values_list('atm_iv', 'captured_at')
            return Response(expiry_analytics(chain, candles, historical_iv))
        except (MarketDataError, ValueError) as exc:
            return Response({'detail': str(exc), 'status': 'UNAVAILABLE'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)


def _risk_profile_payload(profile):
    return {
        'risk_percent': float(profile.risk_percent),
        'default_lot_size': profile.default_lot_size,
        'max_daily_loss': float(profile.max_daily_loss) if profile.max_daily_loss is not None else None,
        'max_weekly_loss': float(profile.max_weekly_loss) if profile.max_weekly_loss is not None else None,
        'max_trades_per_day': profile.max_trades_per_day,
        'cooldown_minutes': profile.cooldown_minutes,
        'max_exposure': float(profile.max_exposure) if profile.max_exposure is not None else None,
        'kill_switch_enabled': profile.kill_switch_enabled,
    }


def _user_risk_context(user, profile, now=None):
    now = now or timezone.now()
    today = timezone.localdate(now)
    week_start = today - timedelta(days=today.weekday())
    trades = OptionTrade.objects.filter(user=user)
    daily_trades = trades.filter(entry_at__date=today)
    daily_closed = trades.filter(exit_at__date=today, exit_premium__isnull=False)
    weekly_closed = trades.filter(exit_at__date__gte=week_start, exit_at__date__lte=today, exit_premium__isnull=False)

    def realized(rows):
        total = Decimal('0')
        for trade in rows:
            direction = Decimal('1') if trade.side == 'BUY' else Decimal('-1')
            total += (trade.exit_premium - trade.entry_premium) * trade.quantity * direction - trade.charges
        return total

    daily_pnl = realized(daily_closed)
    weekly_pnl = realized(weekly_closed)
    latest_trade = trades.order_by('-entry_at').first()
    cooldown_remaining = 0
    if profile.cooldown_minutes and latest_trade:
        cooldown_end = latest_trade.entry_at + timedelta(minutes=profile.cooldown_minutes)
        cooldown_remaining = max(0, int((cooldown_end - now).total_seconds()))

    reasons = []
    if profile.kill_switch_enabled:
        reasons.append('Manual kill switch is enabled; new risk is blocked.')
    if profile.max_daily_loss is not None and daily_pnl <= -profile.max_daily_loss:
        reasons.append('Configured maximum daily realized loss has been reached.')
    if profile.max_weekly_loss is not None and weekly_pnl <= -profile.max_weekly_loss:
        reasons.append('Configured maximum weekly realized loss has been reached.')
    if profile.max_trades_per_day is not None and daily_trades.count() >= profile.max_trades_per_day:
        reasons.append('Configured maximum number of journaled entries for today has been reached.')
    if cooldown_remaining > 0:
        reasons.append(f'Cooldown is active for another {cooldown_remaining} seconds.')

    return {
        'trading_blocked': bool(reasons),
        'block_reasons': reasons,
        'daily_realized_pnl': round(float(daily_pnl), 2),
        'weekly_realized_pnl': round(float(weekly_pnl), 2),
        'journal_entries_today': daily_trades.count(),
        'max_trades_per_day': profile.max_trades_per_day,
        'cooldown_remaining_seconds': cooldown_remaining,
        'latest_journal_entry_at': latest_trade.entry_at if latest_trade else None,
        'scope_note': 'Loss caps use closed manual options-journal records only; open/unrealized P&L and trades not entered in this journal are excluded. Trade-count/cooldown guards use manual journal entry timestamps.',
    }


class RiskSettingsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile, _ = UserRiskProfile.objects.get_or_create(user=request.user)
        return Response({
            'settings': _risk_profile_payload(profile),
            'context': _user_risk_context(request.user, profile),
        })

    def patch(self, request):
        profile, _ = UserRiskProfile.objects.get_or_create(user=request.user)
        decimal_fields = {'risk_percent', 'max_daily_loss', 'max_weekly_loss', 'max_exposure'}
        integer_fields = {'default_lot_size', 'max_trades_per_day', 'cooldown_minutes'}
        boolean_fields = {'kill_switch_enabled'}
        allowed = decimal_fields | integer_fields | boolean_fields
        unknown = set(request.data.keys()) - allowed
        if unknown:
            return Response({'detail': f'Unsupported risk setting(s): {", ".join(sorted(unknown))}.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            for field in decimal_fields.intersection(request.data.keys()):
                value = request.data[field]
                if value in (None, '') and field != 'risk_percent':
                    setattr(profile, field, None)
                    continue
                parsed = Decimal(str(value))
                if not parsed.is_finite():
                    raise ValueError(f'{field} must be finite.')
                if field == 'risk_percent':
                    if not Decimal('0') < parsed <= Decimal('100'):
                        raise ValueError('risk_percent must be in (0, 100].')
                elif parsed < 0:
                    raise ValueError(f'{field} cannot be negative.')
                setattr(profile, field, parsed)

            for field in integer_fields.intersection(request.data.keys()):
                value = request.data[field]
                if value in (None, '') and field == 'max_trades_per_day':
                    setattr(profile, field, None)
                    continue
                parsed = int(value)
                if isinstance(value, bool) or str(parsed) != str(value).strip() and not isinstance(value, int):
                    raise ValueError(f'{field} must be a whole number.')
                if field == 'default_lot_size' and not 1 <= parsed <= 10000000:
                    raise ValueError('default_lot_size must be between 1 and 10,000,000.')
                if field == 'max_trades_per_day' and not 1 <= parsed <= 1000:
                    raise ValueError('max_trades_per_day must be between 1 and 1000.')
                if field == 'cooldown_minutes' and not 0 <= parsed <= 1440:
                    raise ValueError('cooldown_minutes must be between 0 and 1440.')
                setattr(profile, field, parsed)

            for field in boolean_fields.intersection(request.data.keys()):
                value = request.data[field]
                if not isinstance(value, bool):
                    raise ValueError(f'{field} must be true or false.')
                setattr(profile, field, value)
        except (ValueError, InvalidOperation, TypeError, OverflowError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        profile.save()
        return Response({
            'settings': _risk_profile_payload(profile),
            'context': _user_risk_context(request.user, profile),
        })



def _strategy_budget_payload(item):
    return {
        'id': item.id,
        'strategy_id': item.strategy_id,
        'risk_percent': float(item.risk_percent),
        'max_daily_loss': float(item.max_daily_loss) if item.max_daily_loss is not None else None,
        'max_open_trades': item.max_open_trades,
        'enabled': item.enabled,
        'updated_at': item.updated_at,
    }


class StrategyRiskBudgetListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = StrategyRiskBudget.objects.filter(user=request.user)
        return Response({'count': rows.count(), 'results': [_strategy_budget_payload(item) for item in rows]})

    def post(self, request):
        strategy_id = str(request.data.get('strategy_id', '')).strip()
        allowed_ids = {item['id'] for item in STRATEGY_PRESETS}
        if strategy_id not in allowed_ids:
            return Response({'detail': 'Choose a supported strategy preset.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            risk_percent = Decimal(str(request.data.get('risk_percent', '1')))
            max_daily_loss_raw = request.data.get('max_daily_loss')
            max_daily_loss = Decimal(str(max_daily_loss_raw)) if max_daily_loss_raw not in (None, '') else None
            max_open_raw = request.data.get('max_open_trades')
            max_open_trades = int(max_open_raw) if max_open_raw not in (None, '') else None
            enabled = request.data.get('enabled', True)
            if not risk_percent.is_finite() or not Decimal('0') < risk_percent <= Decimal('100'):
                raise ValueError('risk_percent must be in (0, 100].')
            if max_daily_loss is not None and (not max_daily_loss.is_finite() or max_daily_loss < 0):
                raise ValueError('max_daily_loss must be a finite non-negative amount.')
            if max_open_trades is not None and (isinstance(max_open_raw, bool) or not 1 <= max_open_trades <= 1000 or str(max_open_trades) != str(max_open_raw).strip()):
                raise ValueError('max_open_trades must be a whole number between 1 and 1000.')
            if not isinstance(enabled, bool):
                raise ValueError('enabled must be true or false.')
            item = StrategyRiskBudget.objects.create(
                user=request.user, strategy_id=strategy_id, risk_percent=risk_percent,
                max_daily_loss=max_daily_loss, max_open_trades=max_open_trades, enabled=enabled,
            )
        except IntegrityError:
            return Response({'detail': 'A risk budget already exists for this strategy.'}, status=status.HTTP_409_CONFLICT)
        except (ValueError, TypeError, InvalidOperation, OverflowError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(_strategy_budget_payload(item), status=status.HTTP_201_CREATED)


class StrategyRiskBudgetDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, budget_id):
        item = get_object_or_404(StrategyRiskBudget, id=budget_id, user=request.user)
        try:
            if 'risk_percent' in request.data:
                value = Decimal(str(request.data['risk_percent']))
                if not value.is_finite() or not Decimal('0') < value <= Decimal('100'):
                    raise ValueError('risk_percent must be in (0, 100].')
                item.risk_percent = value
            if 'max_daily_loss' in request.data:
                raw = request.data['max_daily_loss']
                value = Decimal(str(raw)) if raw not in (None, '') else None
                if value is not None and (not value.is_finite() or value < 0):
                    raise ValueError('max_daily_loss must be a finite non-negative amount.')
                item.max_daily_loss = value
            if 'max_open_trades' in request.data:
                raw = request.data['max_open_trades']
                value = int(raw) if raw not in (None, '') else None
                if value is not None and (isinstance(raw, bool) or not 1 <= value <= 1000 or str(value) != str(raw).strip()):
                    raise ValueError('max_open_trades must be a whole number between 1 and 1000.')
                item.max_open_trades = value
            if 'enabled' in request.data:
                if not isinstance(request.data['enabled'], bool):
                    raise ValueError('enabled must be true or false.')
                item.enabled = request.data['enabled']
            item.save()
        except (ValueError, TypeError, InvalidOperation, OverflowError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(_strategy_budget_payload(item))

    def delete(self, request, budget_id):
        item = get_object_or_404(StrategyRiskBudget, id=budget_id, user=request.user)
        item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class RiskCalculatorView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        profile, _ = UserRiskProfile.objects.get_or_create(user=request.user)
        context = _user_risk_context(request.user, profile)
        try:
            daily_pnl = context['daily_realized_pnl']
            lot_size = request.data.get('lot_size', profile.default_lot_size)
            requested_risk_percent = float(request.data.get('risk_percent', profile.risk_percent))
            effective_risk_percent = min(requested_risk_percent, float(profile.risk_percent))
            strategy_id = str(request.data.get('strategy_id', '')).strip()
            strategy_budget = None
            strategy_context = None
            if strategy_id:
                allowed_ids = {item['id'] for item in STRATEGY_PRESETS}
                if strategy_id not in allowed_ids:
                    raise ValueError('Choose a supported strategy preset.')
                strategy_budget = StrategyRiskBudget.objects.filter(user=request.user, strategy_id=strategy_id, enabled=True).first()
                if strategy_budget:
                    effective_risk_percent = min(effective_risk_percent, float(strategy_budget.risk_percent))
                    today = timezone.localdate()
                    strategy_trades = OptionTrade.objects.filter(user=request.user).filter(
                        Q(strategy_id=strategy_id) | Q(strategy_id='', setup__iexact=strategy_id)
                    )
                    closed_today = strategy_trades.filter(exit_at__date=today, exit_premium__isnull=False)
                    strategy_daily_pnl = sum(
                        ((trade.exit_premium - trade.entry_premium) * trade.quantity * (Decimal('1') if trade.side == 'BUY' else Decimal('-1')) - trade.charges)
                        for trade in closed_today
                    )
                    open_strategy_trades = strategy_trades.filter(exit_premium__isnull=True).count()
                    strategy_reasons = []
                    if strategy_budget.max_daily_loss is not None and strategy_daily_pnl <= -strategy_budget.max_daily_loss:
                        strategy_reasons.append('The configured daily loss budget for this strategy has been reached.')
                    if strategy_budget.max_open_trades is not None and open_strategy_trades >= strategy_budget.max_open_trades:
                        strategy_reasons.append('The configured maximum open-trade count for this strategy has been reached.')
                    strategy_context = {
                        'strategy_id': strategy_id,
                        'daily_realized_pnl': round(float(strategy_daily_pnl), 2),
                        'open_trades': open_strategy_trades,
                        'blocked': bool(strategy_reasons),
                        'block_reasons': strategy_reasons,
                    }
            result = calculate_position_risk(
                float(request.data['capital']),
                effective_risk_percent,
                float(request.data['entry']),
                float(request.data['stop_loss']),
                int(lot_size),
                daily_pnl,
                float(profile.max_daily_loss) if profile.max_daily_loss is not None else None,
                float(request.data.get('exposure', 0)),
                float(profile.max_exposure) if profile.max_exposure is not None else None,
                str(request.data.get('side', 'BUY')).upper(),
            )
            if requested_risk_percent > float(profile.risk_percent):
                result['warnings'].append(
                    f'Requested risk of {requested_risk_percent:g}% was capped at your saved per-trade policy of {float(profile.risk_percent):g}%.'
                )
            result['requested_risk_percent'] = requested_risk_percent
            result['effective_risk_percent'] = effective_risk_percent
            if context['trading_blocked'] or (strategy_context and strategy_context['blocked']):
                result['quantity_units'] = 0
                result['lots'] = 0
                result['max_loss_at_stop'] = 0
                result['status'] = 'BLOCKED'
                strategy_reasons = strategy_context['block_reasons'] if strategy_context else []
                result['warnings'] = list(dict.fromkeys(result['warnings'] + context['block_reasons'] + strategy_reasons))
            result['guard_context'] = context
            result['strategy_budget'] = _strategy_budget_payload(strategy_budget) if strategy_budget else None
            result['strategy_context'] = strategy_context
            result['policy'] = _risk_profile_payload(profile)
            return Response(result)
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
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
            'interval': alert.interval,
            'smc_event': alert.smc_event,
            'smc_bias': alert.smc_bias,
            'option_type': alert.option_type,
            'strike': str(alert.strike) if alert.strike is not None else None,
            'is_active': alert.is_active,
            'email_on_trigger': alert.email_on_trigger,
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
        smc_event = str(data.get('smc_event', '')).upper()
        smc_bias = str(data.get('smc_bias', 'ANY')).upper()
        interval = str(data.get('interval', '15min'))
        if alert_type == SmartAlert.SMC_EVENT:
            from smc.services import ALLOWED_INTERVALS
            if smc_event not in dict(SmartAlert.SMC_EVENTS):
                return Response({'detail': 'Choose a supported SMC event.'}, status=status.HTTP_400_BAD_REQUEST)
            if smc_bias not in dict(SmartAlert.SMC_BIASES) or interval not in ALLOWED_INTERVALS:
                return Response({'detail': 'Choose a supported SMC direction and timeframe.'}, status=status.HTTP_400_BAD_REQUEST)
            threshold = Decimal('0')
        else:
            smc_event = ''
            smc_bias = 'ANY'
            interval = '15min'
        try:
            threshold = Decimal(str(data.get('threshold', 0 if alert_type == SmartAlert.SMC_EVENT else None)))
            strike = Decimal(str(data['strike'])) if data.get('strike') not in (None, '') else None
            if not threshold.is_finite() or (strike is not None and not strike.is_finite()):
                raise InvalidOperation
        except (InvalidOperation, KeyError):
            return Response({'detail': 'A finite numeric threshold and, for contract alerts, a numeric strike are required.'}, status=status.HTTP_400_BAD_REQUEST)
        email_on_trigger = data.get('email_on_trigger', False)
        if not isinstance(email_on_trigger, bool):
            return Response({'detail': 'email_on_trigger must be true or false.'}, status=status.HTTP_400_BAD_REQUEST)
        if email_on_trigger and not str(getattr(request.user, 'email', '') or '').strip():
            return Response({'detail': 'Add an email address to your account before enabling email alerts.'}, status=status.HTTP_400_BAD_REQUEST)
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
            email_on_trigger=email_on_trigger,
            interval=interval,
            smc_event=smc_event,
            smc_bias=smc_bias,
        )
        return Response({'id': alert.id, 'is_active': alert.is_active, 'detail': 'Alert saved.'}, status=status.HTTP_201_CREATED)


class SmartAlertCheckView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        results = []
        overview_cache = {}
        chain_cache = {}
        smc_cache = {}

        for alert in SmartAlert.objects.filter(user=request.user, is_active=True):
            try:
                provider = get_provider(alert.provider)
                smc_event_payload = None

                if alert.alert_type == SmartAlert.PRICE:
                    if alert.provider not in overview_cache:
                        overview_cache[alert.provider] = provider.overview()
                    overview = overview_cache[alert.provider]
                    target = alert.symbol.upper()
                    candidates = overview.get('indices', []) + overview.get('stocks', [])
                    item = next((
                        row for row in candidates
                        if str(row.get('symbol', '')).upper()
                        in (target, 'NIFTY 50' if target == 'NIFTY' else target)
                    ), None)
                    if not item:
                        raise MarketDataError('Selected underlying is not present in the provider overview response.')
                    value = float(item.get('value', item.get('price')))
                    triggered = (
                        value >= float(alert.threshold)
                        if alert.operator == SmartAlert.ABOVE
                        else value <= float(alert.threshold)
                    )

                elif alert.alert_type == SmartAlert.SMC_EVENT:
                    from smc.services import ALLOWED_INTERVALS, analyze_symbol

                    interval = alert.interval if alert.interval in ALLOWED_INTERVALS else '15min'
                    cache_key = (alert.provider, alert.symbol.upper(), interval)
                    if cache_key not in smc_cache:
                        smc_cache[cache_key] = analyze_symbol(
                            alert.symbol,
                            alert.provider,
                            interval,
                            240,
                        )
                    analysis = smc_cache[cache_key]

                    if alert.smc_event in ('BOS', 'CHOCH'):
                        candidates = [
                            event for event in analysis.get('structure_breaks', [])
                            if event.get('type') == alert.smc_event
                        ]
                    elif alert.smc_event == 'FVG':
                        candidates = analysis.get('fair_value_gaps', [])
                    elif alert.smc_event == 'LIQUIDITY_SWEEP':
                        candidates = analysis.get('liquidity_sweeps', [])
                    elif alert.smc_event == 'FRESH_ORDER_BLOCK':
                        candidates = [
                            zone for zone in analysis.get('order_blocks', [])
                            if zone.get('status') == 'fresh'
                        ]
                    else:
                        candidates = []

                    matching = []
                    for candidate in candidates:
                        event_time = parse_datetime(str(candidate.get('time', '')))
                        if event_time is None:
                            continue
                        if timezone.is_naive(event_time):
                            event_time = timezone.make_aware(event_time, timezone.get_current_timezone())
                        if event_time < alert.created_at:
                            continue

                        direction = str(candidate.get('side', '')).lower()
                        if alert.smc_event == 'LIQUIDITY_SWEEP':
                            direction = 'bearish' if 'buy-side' in direction else 'bullish'
                        if alert.smc_bias != 'ANY' and direction != alert.smc_bias.lower():
                            continue
                        matching.append((event_time, candidate, direction))

                    if not matching:
                        results.append({
                            'id': alert.id,
                            'triggered': False,
                            'status': 'NO_NEW_EVENT',
                            'symbol': alert.symbol,
                            'alert_type': alert.alert_type,
                            'smc_event': alert.smc_event,
                            'detail': 'No matching provider-timestamped SMC event has occurred since this alert was created.',
                        })
                        continue

                    _, smc_event_payload, direction = max(matching, key=lambda item: item[0])
                    if 'level' in smc_event_payload:
                        value = float(smc_event_payload['level'])
                    elif 'low' in smc_event_payload and 'high' in smc_event_payload:
                        value = (float(smc_event_payload['low']) + float(smc_event_payload['high'])) / 2
                    else:
                        raise MarketDataError('The matched SMC event has no usable price level.')
                    triggered = True

                else:
                    if alert.provider not in chain_cache:
                        chain_cache[alert.provider] = get_option_chain(alert.provider)
                        archive_option_chain(chain_cache[alert.provider])
                    chain = chain_cache[alert.provider]
                    if alert.alert_type == SmartAlert.PCR:
                        value = option_analytics(chain).get('pcr')
                    else:
                        row = next((
                            item for item in chain['chain']
                            if alert.strike is not None and float(item['strike']) == float(alert.strike)
                        ), None)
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
                    value = float(value)
                    triggered = (
                        value >= float(alert.threshold)
                        if alert.operator == SmartAlert.ABOVE
                        else value <= float(alert.threshold)
                    )

                # Market data is fetched before taking the row lock. Re-check the
                # one-shot state under lock so overlapping browser/worker checks
                # cannot both trigger and notify for the same alert.
                with transaction.atomic():
                    current_alert = (
                        SmartAlert.objects.select_for_update()
                        .filter(user=request.user, pk=alert.pk, is_active=True)
                        .first()
                    )
                    if current_alert is None:
                        results.append({
                            'id': alert.id,
                            'triggered': False,
                            'status': 'ALREADY_PROCESSED',
                            'detail': 'This one-shot alert was already processed by another check.',
                        })
                        continue

                    current_alert.last_value = Decimal(str(value))
                    if triggered:
                        current_alert.is_active = False
                        current_alert.triggered_at = timezone.now()
                    current_alert.save(update_fields=['last_value', 'is_active', 'triggered_at'])

                    if triggered:
                        event_payload = {
                            'operator': current_alert.operator,
                            'option_type': current_alert.option_type,
                            'strike': str(current_alert.strike) if current_alert.strike is not None else None,
                        }
                        if smc_event_payload is not None:
                            event_payload.update({
                                'smc_event': current_alert.smc_event,
                                'smc_bias': current_alert.smc_bias,
                                'interval': current_alert.interval,
                                'event': smc_event_payload,
                            })
                        # The conditional unique constraint is the final
                        # cross-process guard; get_or_create handles a winner
                        # that committed between the initial read and this lock.
                        SmartAlertEvent.objects.get_or_create(
                            alert=current_alert,
                            defaults={
                                'user': request.user,
                                'symbol': current_alert.symbol,
                                'alert_type': current_alert.alert_type,
                                'provider': current_alert.provider,
                                'value': Decimal(str(value)),
                                'threshold': current_alert.threshold,
                                'payload': event_payload,
                                'email_status': 'PENDING' if current_alert.email_on_trigger else 'NOT_REQUESTED',
                            },
                        )

                results.append({
                    'id': alert.id,
                    'triggered': triggered,
                    'value': value,
                    'threshold': float(alert.threshold),
                    'symbol': alert.symbol,
                    'alert_type': alert.alert_type,
                    'smc_event': alert.smc_event or None,
                    'event': smc_event_payload,
                    'triggered_at': alert.triggered_at,
                })
            except (MarketDataError, ValueError, TypeError, KeyError) as exc:
                results.append({
                    'id': alert.id,
                    'triggered': False,
                    'status': 'UNAVAILABLE',
                    'detail': str(exc),
                })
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
            'email_status': event.email_status,
            'email_attempts': event.email_attempts,
            'email_sent_at': event.email_sent_at,
            'email_last_error': event.email_last_error,
        } for event in events])


def _broker_fill_reconciliation(trade):
    fills = getattr(trade, 'broker_fills_cache', None)
    if fills is None:
        fills = list(trade.broker_fills.all())
    entry_fills = [item for item in fills if item.journal_role == BrokerTradeFill.ENTRY]
    exit_fills = [item for item in fills if item.journal_role == BrokerTradeFill.EXIT]
    entry_quantity = sum(item.quantity for item in entry_fills)
    exit_quantity = sum(item.quantity for item in exit_fills)
    entry_value = sum((Decimal(item.quantity) * item.price for item in entry_fills), Decimal('0'))
    exit_value = sum((Decimal(item.quantity) * item.price for item in exit_fills), Decimal('0'))
    entry_average = entry_value / entry_quantity if entry_quantity else None
    exit_average = exit_value / exit_quantity if exit_quantity else None
    matched_quantity = min(entry_quantity, exit_quantity)
    direction = Decimal('1') if trade.side == 'BUY' else Decimal('-1')
    gross_pnl = None
    manual_charges_allocated = None
    net_after_manual_charges = None
    if matched_quantity and entry_average is not None and exit_average is not None:
        gross_pnl = (exit_average - entry_average) * matched_quantity * direction
        manual_charges_allocated = (
            trade.charges * Decimal(matched_quantity) / Decimal(trade.quantity)
            if trade.quantity else Decimal('0')
        )
        net_after_manual_charges = gross_pnl - manual_charges_allocated
    if not fills:
        status_value = 'UNLINKED'
    elif entry_quantity == trade.quantity and exit_quantity == trade.quantity:
        status_value = 'FULLY_RECONCILED'
    elif entry_quantity or exit_quantity:
        status_value = 'PARTIALLY_RECONCILED'
    else:
        status_value = 'UNLINKED'
    return {
        'status': status_value,
        'entry_fill_count': len(entry_fills),
        'exit_fill_count': len(exit_fills),
        'entry_quantity': entry_quantity,
        'exit_quantity': exit_quantity,
        'matched_closed_quantity': matched_quantity,
        'remaining_open_quantity': max(entry_quantity - exit_quantity, 0),
        'entry_average_price': round(float(entry_average), 4) if entry_average is not None else None,
        'exit_average_price': round(float(exit_average), 4) if exit_average is not None else None,
        'gross_realized_pnl': round(float(gross_pnl), 2) if gross_pnl is not None else None,
        'manual_charges_allocated': round(float(manual_charges_allocated), 2) if manual_charges_allocated is not None else None,
        'net_after_manual_charges': round(float(net_after_manual_charges), 2) if net_after_manual_charges is not None else None,
        'charges_source': 'USER_ENTERED_JOURNAL_CHARGES',
        'limitation': 'Upstox historical trade fills do not provide the complete broker charge ledger here. Net P&L subtracts only the journal charges entered by the user; gross fill P&L is the broker-fill-derived figure.',
        'fills': [{
            'id': item.id,
            'broker_trade_id': item.broker_trade_id,
            'trade_date': item.trade_date.isoformat(),
            'transaction_type': item.transaction_type,
            'quantity': item.quantity,
            'price': str(item.price),
            'role': item.journal_role,
        } for item in fills],
    }


def _serialize_option_trade(trade):
    closed = trade.exit_premium is not None
    gross = None
    net = None
    if closed:
        direction = 1 if trade.side == 'BUY' else -1
        gross = (trade.exit_premium - trade.entry_premium) * trade.quantity * direction
        net = gross - trade.charges
    return {
        'id': trade.id,
        'underlying': trade.underlying,
        'expiry': trade.expiry,
        'strike': str(trade.strike),
        'option_type': trade.option_type,
        'side': trade.side,
        'quantity': trade.quantity,
        'entry_premium': str(trade.entry_premium),
        'exit_premium': str(trade.exit_premium) if closed else None,
        'charges': str(trade.charges),
        'setup': trade.setup,
        'strategy_id': trade.strategy_id,
        'entry_notes': trade.entry_notes,
        'exit_notes': trade.exit_notes,
        'tags': trade.tags,
        'review_status': trade.review_status,
        'review_notes': trade.review_notes,
        'paper_signal_id': trade.paper_signal_id,
        'paper_signal_outcome': trade.paper_signal.outcome if trade.paper_signal_id else None,
        'paper_signal_premium_status': trade.paper_signal.premium_status if trade.paper_signal_id else None,
        'evidence': [_option_trade_evidence_payload(item) for item in trade.evidence.all()],
        'entry_at': trade.entry_at,
        'exit_at': trade.exit_at,
        'status': 'CLOSED' if closed else 'OPEN',
        'gross_pnl': round(float(gross), 2) if gross is not None else None,
        'net_pnl': round(float(net), 2) if net is not None else None,
        'broker_fill_reconciliation': _broker_fill_reconciliation(trade),
    }


def _option_journal_performance(trades):
    closed = sorted(
        [trade for trade in trades if trade.exit_premium is not None],
        key=lambda trade: trade.exit_at or trade.entry_at,
    )
    net_results = []
    for trade in closed:
        direction = 1 if trade.side == 'BUY' else -1
        gross = (trade.exit_premium - trade.entry_premium) * trade.quantity * direction
        net_results.append(float(gross - trade.charges))
    wins = [value for value in net_results if value > 0]
    losses = [value for value in net_results if value < 0]
    total = sum(net_results)
    equity = 0.0
    peak = 0.0
    max_drawdown = 0.0
    for value in net_results:
        equity += value
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
    return {
        'closed_trades': len(closed),
        'open_trades': sum(1 for trade in trades if trade.exit_premium is None),
        'wins': len(wins),
        'losses': len(losses),
        'win_rate_percent': round(len(wins) / len(closed) * 100, 2) if closed else None,
        'net_realized_pnl': round(total, 2),
        'average_win': round(sum(wins) / len(wins), 2) if wins else None,
        'average_loss': round(sum(losses) / len(losses), 2) if losses else None,
        'expectancy_per_closed_trade': round(total / len(closed), 2) if closed else None,
        'profit_factor': round(sum(wins) / abs(sum(losses)), 3) if losses else (None if not wins else 'NO_LOSSES_IN_SAMPLE'),
        'maximum_drawdown': round(max_drawdown, 2),
        'method': 'Closed manual journal records only. Net P&L subtracts user-entered total charges; open trades are excluded.',
    }


def _option_journal_signal_attribution(trades):
    linked = [trade for trade in trades if trade.paper_signal_id]
    underlying_outcomes = {}
    premium_statuses = {}
    associated_net_pnl = {}
    broker_fill_gross_pnl = {}
    for trade in linked:
        signal = trade.paper_signal
        outcome = signal.outcome
        premium_status = signal.premium_status
        underlying_outcomes[outcome] = underlying_outcomes.get(outcome, 0) + 1
        premium_statuses[premium_status] = premium_statuses.get(premium_status, 0) + 1
        if trade.exit_premium is not None:
            direction = 1 if trade.side == 'BUY' else -1
            net = (trade.exit_premium - trade.entry_premium) * trade.quantity * direction - trade.charges
            associated_net_pnl[outcome] = associated_net_pnl.get(outcome, Decimal('0')) + net
        fill_pnl = _broker_fill_reconciliation(trade).get('gross_realized_pnl')
        if fill_pnl is not None:
            broker_fill_gross_pnl[outcome] = broker_fill_gross_pnl.get(outcome, 0.0) + float(fill_pnl)
    return {
        'linked_trade_count': len(linked),
        'underlying_signal_outcomes': underlying_outcomes,
        'signal_premium_statuses': premium_statuses,
        'closed_trade_net_pnl_by_signal_outcome': {
            key: round(float(value), 2) for key, value in associated_net_pnl.items()
        },
        'broker_fill_gross_realized_pnl_by_signal_outcome': {
            key: round(value, 2) for key, value in broker_fill_gross_pnl.items()
        },
        'method': (
            'Associational grouping only. Paper-signal underlying outcomes and option premium marks are not proof '
            'that a journal trade was filled because of the signal; manual journal P&L uses user-entered prices/charges, '
            'while broker-fill P&L is gross and excludes unprovided broker charges.'
        ),
    }


class OptionTradeJournalView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        trades = list(OptionTrade.objects.filter(user=request.user).select_related('paper_signal').prefetch_related('broker_fills'))
        return Response({
            'trades': [_serialize_option_trade(trade) for trade in trades],
            'performance': _option_journal_performance(trades),
            'paper_signal_attribution': _option_journal_signal_attribution(trades),
            'disclaimer': 'Manual journal analytics, not broker-synced positions or verified fills. Enter actual quantities, fills and charges.',
        })

    def post(self, request):
        data = request.data
        try:
            expiry = date.fromisoformat(str(data.get('expiry', '')))
            strike = Decimal(str(data.get('strike')))
            entry = Decimal(str(data.get('entry_premium')))
            charges = Decimal(str(data.get('charges', '0')))
            quantity = int(data.get('quantity'))
            if not all(value.is_finite() for value in (strike, entry, charges)):
                raise InvalidOperation
        except (ValueError, TypeError, InvalidOperation):
            return Response({'detail': 'Provide a valid expiry date, strike, entry premium, quantity and charges.'}, status=status.HTTP_400_BAD_REQUEST)
        option_type = str(data.get('option_type', '')).upper()
        side = str(data.get('side', '')).upper()
        underlying = str(data.get('underlying', 'NIFTY')).upper()
        strategy_id = str(data.get('strategy_id', '')).strip()
        tags = data.get('tags', [])
        if not isinstance(tags, list) or len(tags) > 12 or any(
            not isinstance(tag, str) or not tag.strip() or len(tag.strip()) > 32
            for tag in tags
        ):
            return Response({'detail': 'Tags must be a list of at most 12 non-empty strings, each at most 32 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        tags = list(dict.fromkeys(tag.strip().lower() for tag in tags))
        paper_signal = None
        paper_signal_id = data.get('paper_signal_id')
        if paper_signal_id not in (None, ''):
            try:
                paper_signal = PaperSignal.objects.get(user=request.user, id=int(paper_signal_id))
            except (PaperSignal.DoesNotExist, TypeError, ValueError):
                return Response({'detail': 'The selected paper signal does not exist for this account.'}, status=status.HTTP_400_BAD_REQUEST)
        allowed_strategy_ids = {item['id'] for item in STRATEGY_PRESETS}
        if strategy_id and strategy_id not in allowed_strategy_ids:
            return Response({'detail': 'Choose a supported strategy preset or leave strategy_id blank.'}, status=status.HTTP_400_BAD_REQUEST)
        if expiry < date.today() or strike <= 0 or entry <= 0 or charges < 0 or quantity <= 0:
            return Response({'detail': 'Expiry must not be past; strike, premium and quantity must be positive; charges cannot be negative.'}, status=status.HTTP_400_BAD_REQUEST)
        if option_type not in ('CE', 'PE') or side not in ('BUY', 'SELL') or not re.fullmatch(r'[A-Z0-9&._ -]{1,24}', underlying):
            return Response({'detail': 'Provide a valid equity/index underlying and CE/PE BUY/SELL option details.'}, status=status.HTTP_400_BAD_REQUEST)
        if paper_signal and str(paper_signal.underlying or '').upper() != underlying:
            return Response({'detail': 'The linked paper signal must use the same underlying as this journal trade.'}, status=status.HTTP_400_BAD_REQUEST)
        trade = OptionTrade.objects.create(
            user=request.user,
            underlying=underlying,
            expiry=expiry.isoformat(),
            strike=strike,
            option_type=option_type,
            side=side,
            quantity=quantity,
            entry_premium=entry,
            charges=charges,
            setup=str(data.get('setup', ''))[:80],
            strategy_id=strategy_id,
            entry_notes=str(data.get('entry_notes', ''))[:5000],
            tags=tags,
            paper_signal=paper_signal,
        )
        return Response(_serialize_option_trade(trade), status=status.HTTP_201_CREATED)


class OptionTradeCloseView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, trade_id):
        trade = get_object_or_404(OptionTrade, user=request.user, id=trade_id)
        if trade.exit_premium is not None:
            return Response({'detail': 'This journal trade is already closed.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            exit_premium = Decimal(str(request.data.get('exit_premium')))
            charges = Decimal(str(request.data.get('charges', trade.charges)))
            if not exit_premium.is_finite() or not charges.is_finite():
                raise InvalidOperation
        except (InvalidOperation, TypeError):
            return Response({'detail': 'Exit premium and charges must be finite numbers.'}, status=status.HTTP_400_BAD_REQUEST)
        if exit_premium <= 0 or charges < 0:
            return Response({'detail': 'Exit premium must be positive and charges cannot be negative.'}, status=status.HTTP_400_BAD_REQUEST)
        trade.exit_premium = exit_premium
        trade.charges = charges
        trade.exit_notes = str(request.data.get('exit_notes', ''))[:5000]
        trade.exit_at = timezone.now()
        trade.save(update_fields=['exit_premium', 'charges', 'exit_notes', 'exit_at'])
        return Response(_serialize_option_trade(trade))


class OptionMarginEstimateView(APIView):
    """Read-only multi-asset margin estimate from Upstox; never places orders."""
    permission_classes = [IsAuthenticated, IsBrokerAccountUser]

    def post(self, request):
        provider_name = str(request.data.get('provider', 'upstox')).lower()
        if provider_name != 'upstox':
            return Response(
                {'detail': 'Official broker margin estimates are available only through Upstox; Yahoo Finance has no margin API.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        today = timezone.localdate()
        expiry_raw = str(request.data.get('expiry') or '').strip()
        expiry_filter = None
        if expiry_raw:
            try:
                expiry_filter = date.fromisoformat(expiry_raw)
            except ValueError:
                return Response({'detail': 'Optional expiry filter must use YYYY-MM-DD.'}, status=status.HTTP_400_BAD_REQUEST)
            if expiry_filter < today:
                return Response({'detail': 'Expiry filter must not be in the past.'}, status=status.HTTP_400_BAD_REQUEST)

        raw_instruments = request.data.get('instruments')
        if not isinstance(raw_instruments, list) or not 1 <= len(raw_instruments) <= 20:
            return Response({'detail': 'Provide between 1 and 20 supported F&O legs.'}, status=status.HTTP_400_BAD_REQUEST)
        product = str(request.data.get('product', 'I')).upper()
        if product not in ('I', 'D'):
            return Response({'detail': 'Choose product I (intraday) or D (delivery/carry-forward).'}, status=status.HTTP_400_BAD_REQUEST)

        requested_keys = []
        seen = set()
        for index, item in enumerate(raw_instruments):
            if not isinstance(item, dict):
                return Response({'detail': f'Instrument at index {index} must be an object.'}, status=status.HTTP_400_BAD_REQUEST)
            key = str(item.get('instrument_key') or '').strip()
            if not key or key in seen:
                return Response({'detail': 'Each instrument_key must be present and unique.'}, status=status.HTTP_400_BAD_REQUEST)
            seen.add(key)
            requested_keys.append(key)

        try:
            provider = get_provider('upstox')
            contract_map = provider.option_contracts_for_keys(requested_keys)
        except (MarketDataError, ValueError) as exc:
            return Response({'status': 'UNAVAILABLE', 'source': 'upstox', 'detail': str(exc)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)

        normalized = []
        expiries = set()
        supported_segments = ('NSE_FO', 'BSE_FO', 'NCD_FO', 'BCD_FO', 'MCX_FO')
        for index, item in enumerate(raw_instruments):
            instrument_key = requested_keys[index]
            contract = contract_map.get(instrument_key)
            if not isinstance(contract, dict):
                return Response({'detail': f'Instrument {instrument_key} is not present in the current Upstox supported F&O master.'},
                                status=status.HTTP_400_BAD_REQUEST)
            segment = str(contract.get('segment') or '').upper()
            kind = str(contract.get('instrument_type') or '').upper()
            underlying_type = str(contract.get('underlying_type') or '').upper()
            supported = (
                segment in ('NSE_FO', 'BSE_FO') and underlying_type in ('EQUITY', 'INDEX') and kind in ('CE', 'PE', 'FUT')
            ) or (
                segment == 'MCX_FO' and underlying_type == 'COM' and kind == 'FUT'
            ) or (
                segment in ('NCD_FO', 'BCD_FO') and underlying_type == 'CUR' and kind == 'FUT'
            )
            if segment not in supported_segments or not supported:
                return Response({'detail': f'Instrument {instrument_key} is outside the supported margin scope (equity/index F&O and currency/commodity futures).'},
                                status=status.HTTP_400_BAD_REQUEST)
            try:
                contract_expiry = date.fromisoformat(str(contract.get('expiry') or ''))
                lot_size = Decimal(str(contract.get('lot_size')))
                freeze_raw = contract.get('freeze_quantity')
                freeze_quantity = Decimal(str(freeze_raw)) if freeze_raw not in (None, '') else None
                if not lot_size.is_finite() or lot_size <= 0:
                    raise InvalidOperation
                if freeze_quantity is None or not freeze_quantity.is_finite() or freeze_quantity <= 0:
                    raise InvalidOperation
            except (TypeError, ValueError, InvalidOperation, OverflowError):
                return Response({'detail': f'Instrument {instrument_key} has invalid expiry or lot/freeze metadata in the Upstox master.'},
                                status=status.HTTP_400_BAD_REQUEST)
            if contract_expiry < today:
                return Response({'detail': f'Instrument {instrument_key} has expired.'}, status=status.HTTP_400_BAD_REQUEST)
            if expiry_filter and contract_expiry != expiry_filter:
                return Response({'detail': f'Instrument {instrument_key} does not match the requested expiry filter.'},
                                status=status.HTTP_400_BAD_REQUEST)
            expiries.add(contract_expiry.isoformat())

            transaction_type = str(item.get('transaction_type', '')).upper()
            if transaction_type not in ('BUY', 'SELL'):
                return Response({'detail': f'Instrument {instrument_key}: transaction_type must be BUY or SELL.'},
                                status=status.HTTP_400_BAD_REQUEST)
            try:
                raw_quantity = Decimal(str(item.get('quantity')))
                if not raw_quantity.is_finite() or raw_quantity != raw_quantity.to_integral_value():
                    raise InvalidOperation
                quantity = int(raw_quantity)
            except (TypeError, ValueError, InvalidOperation, OverflowError):
                return Response({'detail': f'Instrument {instrument_key}: quantity must be a positive whole-number lot multiple.'},
                                status=status.HTTP_400_BAD_REQUEST)
            if quantity <= 0 or quantity > 2_147_483_647 or Decimal(quantity) % lot_size != 0:
                return Response({'detail': f'Instrument {instrument_key}: quantity must be a positive multiple of lot size {lot_size}.'},
                                status=status.HTTP_400_BAD_REQUEST)
            if quantity > freeze_quantity:
                return Response({'detail': f'Instrument {instrument_key}: quantity exceeds freeze quantity {freeze_quantity}.'},
                                status=status.HTTP_400_BAD_REQUEST)
            leg = {
                'instrument_key': instrument_key,
                'quantity': quantity,
                'transaction_type': transaction_type,
                'product': product,
            }
            if item.get('price') not in (None, ''):
                try:
                    price = Decimal(str(item['price']))
                    if not price.is_finite() or price <= 0:
                        raise InvalidOperation
                except (InvalidOperation, TypeError, ValueError):
                    return Response({'detail': f'Instrument {instrument_key}: price must be a positive finite number.'},
                                    status=status.HTTP_400_BAD_REQUEST)
                leg['price'] = float(price)
            normalized.append(leg)

        try:
            margin = provider.margin_estimate(normalized)
        except MarketDataError as exc:
            return Response({'status': 'UNAVAILABLE', 'source': 'upstox', 'detail': str(exc)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({
            'source': 'upstox',
            'status': 'BROKER_ESTIMATE',
            'expiry': next(iter(expiries)) if len(expiries) == 1 else None,
            'expiries': sorted(expiries),
            'product': product,
            'instrument_count': len(normalized),
            'instruments': normalized,
            'contract_details': [
                {
                    'instrument_key': key,
                    'trading_symbol': contract_map[key].get('trading_symbol'),
                    'segment': contract_map[key].get('segment'),
                    'instrument_type': contract_map[key].get('instrument_type'),
                    'underlying_type': contract_map[key].get('underlying_type'),
                    'expiry': contract_map[key].get('expiry'),
                    'lot_size': contract_map[key].get('lot_size'),
                    'price_quote_unit': contract_map[key].get('price_quote_unit'),
                    'qty_multiplier': contract_map[key].get('qty_multiplier'),
                }
                for key in requested_keys
            ],
            'margin': margin,
            'disclaimer': (
                'Read-only estimate returned by the official Upstox margin API for this hypothetical multi-asset basket. '
                'It is not a reservation, guarantee, available margin balance or order; margin can change with market conditions, positions and broker rules.'
            ),
        })


class BrokerPortfolioMarginEstimateView(APIView):
    """Read-only official Upstox margin estimate for current supported open F&O positions."""
    permission_classes = [IsAuthenticated, IsBrokerAccountUser]

    def get(self, request):
        provider_name = str(request.query_params.get('provider', 'upstox')).lower()
        if provider_name != 'upstox':
            return Response({
                'status': 'UNAVAILABLE',
                'source': provider_name,
                'detail': 'Broker portfolio margin is available only through Upstox. Yahoo Finance has no account margin API.',
            }, status=status.HTTP_400_BAD_REQUEST)
        try:
            provider = get_provider('upstox')
            snapshot = provider.portfolio_snapshot()
            raw_positions = snapshot.get('positions') or []
            if not isinstance(raw_positions, list):
                raise MarketDataError('Upstox returned an invalid positions section.')
            candidates = []
            skipped = []
            for row in raw_positions:
                if not isinstance(row, dict):
                    skipped.append({'instrument': 'Unknown', 'reason': 'Malformed broker position row.'})
                    continue
                key = str(row.get('instrument_token') or row.get('instrument_key') or '').strip()
                symbol = str(row.get('trading_symbol') or row.get('tradingsymbol') or key or 'Unknown')
                try:
                    quantity = Decimal(str(row.get('quantity') or 0))
                    if not quantity.is_finite() or quantity != quantity.to_integral_value():
                        raise InvalidOperation
                    quantity = int(quantity)
                except (InvalidOperation, TypeError, ValueError, OverflowError):
                    skipped.append({'instrument': symbol, 'reason': 'Broker net quantity is not a finite whole number.'})
                    continue
                if quantity == 0:
                    continue
                if not key:
                    skipped.append({'instrument': symbol, 'reason': 'Broker instrument key is missing.'})
                    continue
                product = str(row.get('product') or '').upper()
                if product not in ('I', 'D'):
                    skipped.append({'instrument': symbol, 'reason': 'Broker product is not a supported Upstox intraday (I) or delivery (D) value.'})
                    continue
                candidates.append({
                    'instrument_key': key,
                    'trading_symbol': symbol,
                    'quantity': quantity,
                    'product': product,
                })
            if not candidates:
                return Response({
                    'source': 'upstox',
                    'status': 'NO_ELIGIBLE_POSITIONS',
                    'captured_at': snapshot.get('captured_at'),
                    'instrument_count': 0,
                    'instruments': [],
                    'skipped_positions': skipped,
                    'detail': 'No supported non-zero open F&O positions were available for an official margin estimate.',
                })
            contract_map = provider.option_contracts_for_keys(sorted({item['instrument_key'] for item in candidates}))
            grouped = {}
            for item in candidates:
                contract = contract_map.get(item['instrument_key'])
                if not isinstance(contract, dict):
                    skipped.append({'instrument': item['trading_symbol'], 'reason': 'Contract is missing from the current Upstox F&O instrument master.'})
                    continue
                segment = str(contract.get('segment') or '').upper()
                kind = str(contract.get('instrument_type') or '').upper()
                underlying_type = str(contract.get('underlying_type') or '').upper()
                if segment not in ('NSE_FO', 'BSE_FO', 'NCD_FO', 'BCD_FO', 'MCX_FO'):
                    skipped.append({'instrument': item['trading_symbol'], 'reason': 'Contract segment is not supported for portfolio margin.'})
                    continue
                supported = (
                    kind == 'FUT' and underlying_type in ('EQUITY', 'INDEX', 'COM', 'CUR')
                ) or (
                    kind in ('CE', 'PE') and segment in ('NSE_FO', 'BSE_FO') and underlying_type in ('EQUITY', 'INDEX')
                )
                if not supported:
                    skipped.append({'instrument': item['trading_symbol'], 'reason': 'Only equity/index options and equity/index/currency/commodity futures are supported; currency/commodity options and interest-rate derivatives are excluded.'})
                    continue
                try:
                    lot_size = int(contract.get('lot_size'))
                    if lot_size <= 0 or abs(item['quantity']) % lot_size:
                        raise ValueError
                except (TypeError, ValueError, OverflowError):
                    skipped.append({'instrument': item['trading_symbol'], 'reason': 'Broker net quantity is not a valid multiple of the current contract lot size.'})
                    continue
                group_key = (item['instrument_key'], item['product'])
                group = grouped.setdefault(group_key, {
                    'instrument_key': item['instrument_key'],
                    'quantity': 0,
                    'transaction_type': 'BUY',
                    'product': item['product'],
                    'trading_symbol': item['trading_symbol'],
                })
                group['quantity'] += item['quantity']
            normalized = []
            for item in grouped.values():
                if item['quantity'] == 0:
                    continue
                item['transaction_type'] = 'BUY' if item['quantity'] > 0 else 'SELL'
                item['quantity'] = abs(item['quantity'])
                normalized.append({key: item[key] for key in ('instrument_key', 'quantity', 'transaction_type', 'product')})
            normalized.sort(key=lambda item: (item['instrument_key'], item['product']))
            if not normalized:
                return Response({
                    'source': 'upstox',
                    'status': 'NO_ELIGIBLE_POSITIONS',
                    'captured_at': snapshot.get('captured_at'),
                    'instrument_count': 0,
                    'instruments': [],
                    'skipped_positions': skipped,
                    'detail': 'No positions passed current instrument-master and lot-size validation.',
                })
            if len(normalized) > 20:
                omitted = normalized[20:]
                for item in omitted:
                    skipped.append({'instrument': item['instrument_key'], 'reason': 'Excluded because this TradeX margin request is capped at 20 legs.'})
                normalized = normalized[:20]
            margin = provider.margin_estimate(normalized)
            if not isinstance(margin, dict):
                raise MarketDataError('Upstox returned an invalid portfolio margin estimate.')
            for field in ('required_margin', 'final_margin'):
                try:
                    value = float(margin.get(field))
                    if not math.isfinite(value) or value < 0:
                        raise ValueError
                except (TypeError, ValueError, OverflowError):
                    raise MarketDataError('Upstox portfolio margin response is missing a valid ' + field + '.')
            return Response({
                'source': 'upstox',
                'status': 'BROKER_ESTIMATE' if not skipped else 'PARTIAL_BROKER_ESTIMATE',
                'captured_at': snapshot.get('captured_at'),
                'instrument_count': len(normalized),
                'instruments': normalized,
                'margin': margin,
                'skipped_positions': skipped,
                'disclaimer': 'Read-only official Upstox estimate for current supported open F&O positions. This is not a reservation, guarantee, available-funds check, liquidation estimate or order. Unsupported or omitted positions are listed separately; margin can change with market conditions and broker rules.',
            })
        except MarketDataError as exc:
            return Response({'status': 'UNAVAILABLE', 'source': 'upstox', 'detail': str(exc)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)






MAX_OPTION_TRADE_EVIDENCE_BYTES = 5 * 1024 * 1024
MAX_OPTION_TRADE_IMAGE_DIMENSION = 8000
MAX_OPTION_TRADE_IMAGE_PIXELS = 32_000_000


def _option_trade_evidence_payload(item):
    return {
        'id': item.id,
        'original_name': item.original_name,
        'content_type': item.content_type,
        'size_bytes': item.size_bytes,
        'caption': item.caption,
        'uploaded_at': item.uploaded_at,
    }


def _validate_option_trade_evidence(uploaded_file):
    if uploaded_file.size <= 0 or uploaded_file.size > MAX_OPTION_TRADE_EVIDENCE_BYTES:
        raise ValueError('Screenshot must be larger than 0 bytes and at most 5 MB.')

    header = uploaded_file.read(12)
    uploaded_file.seek(0)
    if header.startswith(b'\x89PNG\r\n\x1a\n'):
        allowed_format, content_type, extension = 'PNG', 'image/png', '.png'
    elif header.startswith(b'\xff\xd8\xff'):
        allowed_format, content_type, extension = 'JPEG', 'image/jpeg', '.jpg'
    elif len(header) >= 12 and header[:4] == b'RIFF' and header[8:12] == b'WEBP':
        allowed_format, content_type, extension = 'WEBP', 'image/webp', '.webp'
    else:
        raise ValueError('Only PNG, JPEG and WebP screenshots are supported.')

    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(uploaded_file) as image:
                if image.format != allowed_format:
                    raise ValueError('Screenshot content does not match a supported image format.')
                width, height = image.size
                if (width <= 0 or height <= 0 or width > MAX_OPTION_TRADE_IMAGE_DIMENSION
                        or height > MAX_OPTION_TRADE_IMAGE_DIMENSION
                        or width * height > MAX_OPTION_TRADE_IMAGE_PIXELS):
                    raise ValueError('Screenshot dimensions exceed the 8,000 px / 32 MP safety limit.')
                image.verify()
    except (Image.UnidentifiedImageError, Image.DecompressionBombError,
            Image.DecompressionBombWarning, OSError) as exc:
        raise ValueError('Uploaded file is not a valid supported image.') from exc
    finally:
        uploaded_file.seek(0)

    safe_name = get_valid_filename(os.path.basename(str(uploaded_file.name or 'screenshot')))
    return content_type, extension, (safe_name or 'screenshot')[:255]


class OptionTradeEvidenceListUploadView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request, trade_id):
        trade = OptionTrade.objects.filter(user=request.user, id=trade_id).first()
        if trade is None:
            return Response({'detail': 'Options journal trade not found.'}, status=status.HTTP_404_NOT_FOUND)
        rows = trade.evidence.all()
        return Response({
            'count': rows.count(),
            'results': [_option_trade_evidence_payload(item) for item in rows],
            'max_file_size_bytes': MAX_OPTION_TRADE_EVIDENCE_BYTES,
            'supported_formats': ['image/png', 'image/jpeg', 'image/webp'],
        })

    def post(self, request, trade_id):
        trade = OptionTrade.objects.filter(user=request.user, id=trade_id).first()
        if trade is None:
            return Response({'detail': 'Options journal trade not found.'}, status=status.HTTP_404_NOT_FOUND)
        uploaded_file = request.FILES.get('file')
        if uploaded_file is None:
            return Response({'detail': 'Attach one screenshot image using the file field.'}, status=status.HTTP_400_BAD_REQUEST)
        caption = str(request.data.get('caption', '')).strip()
        if len(caption) > 240:
            return Response({'detail': 'Screenshot caption is limited to 240 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        if trade.evidence.count() >= 5:
            return Response({'detail': 'A trade can contain at most five screenshot attachments.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            content_type, extension, safe_name = _validate_option_trade_evidence(uploaded_file)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        upload_name = os.path.splitext(safe_name)[0] + extension
        item = OptionTradeEvidence.objects.create(
            trade=trade,
            file=uploaded_file,
            original_name=upload_name,
            content_type=content_type,
            size_bytes=uploaded_file.size,
            caption=caption,
        )
        return Response(_option_trade_evidence_payload(item), status=status.HTTP_201_CREATED)


class OptionTradeEvidenceDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, evidence_id):
        item = OptionTradeEvidence.objects.filter(
            id=evidence_id, trade__user=request.user,
        ).first()
        if item is None:
            return Response({'detail': 'Trade evidence not found.'}, status=status.HTTP_404_NOT_FOUND)
        response = FileResponse(
            item.file.open('rb'), as_attachment=False,
            filename=item.original_name, content_type=item.content_type,
        )
        response['Cache-Control'] = 'private, no-store'
        response['X-Content-Type-Options'] = 'nosniff'
        response['Content-Security-Policy'] = "default-src 'none'; sandbox"
        return response

    def delete(self, request, evidence_id):
        item = OptionTradeEvidence.objects.filter(
            id=evidence_id, trade__user=request.user,
        ).first()
        if item is None:
            return Response({'detail': 'Trade evidence not found.'}, status=status.HTTP_404_NOT_FOUND)
        item.file.delete(save=False)
        item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class OptionTradeReviewView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, trade_id):
        trade = get_object_or_404(OptionTrade, user=request.user, id=trade_id)
        update_fields = []
        if 'tags' in request.data:
            tags = request.data.get('tags')
            if not isinstance(tags, list) or len(tags) > 12 or any(
                not isinstance(tag, str) or not tag.strip() or len(tag.strip()) > 32
                for tag in tags
            ):
                return Response({'detail': 'Tags must be a list of at most 12 non-empty strings, each at most 32 characters.'}, status=status.HTTP_400_BAD_REQUEST)
            trade.tags = list(dict.fromkeys(tag.strip().lower() for tag in tags))
            update_fields.append('tags')
        if 'review_status' in request.data:
            review_status = str(request.data.get('review_status', '')).upper()
            if review_status not in ('PENDING', 'REVIEWED'):
                return Response({'detail': 'review_status must be PENDING or REVIEWED.'}, status=status.HTTP_400_BAD_REQUEST)
            trade.review_status = review_status
            update_fields.append('review_status')
        if 'review_notes' in request.data:
            trade.review_notes = str(request.data.get('review_notes', ''))[:5000]
            update_fields.append('review_notes')
        if not update_fields:
            return Response({'detail': 'Provide tags, review_status or review_notes to update.'}, status=status.HTTP_400_BAD_REQUEST)
        trade.save(update_fields=update_fields)
        return Response(_serialize_option_trade(trade))


class OptionTradeDeleteView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, trade_id):
        trade = get_object_or_404(OptionTrade, user=request.user, id=trade_id)
        trade.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class BrokerHistoricalTradesView(APIView):
    """Authenticated read-only Upstox executed-trade history with bounded pagination."""
    permission_classes = [IsAuthenticated, IsBrokerAccountUser]

    def get(self, request):
        provider_name = str(request.query_params.get('provider', 'upstox')).lower()
        if provider_name != 'upstox':
            return Response({
                'source': provider_name,
                'status': 'UNAVAILABLE',
                'detail': 'Broker executed-trade history is available only from Upstox. Yahoo Finance has no personal broker fills API.',
            }, status=status.HTTP_400_BAD_REQUEST)
        try:
            start_date = date.fromisoformat(str(request.query_params.get('start_date', '')))
            end_date = date.fromisoformat(str(request.query_params.get('end_date', '')))
        except ValueError:
            return Response({'detail': 'Provide start_date and end_date in YYYY-MM-DD format.'}, status=status.HTTP_400_BAD_REQUEST)
        today = date.today()
        current_fy_start = date(today.year if today.month >= 4 else today.year - 1, 4, 1)
        earliest_allowed = date(current_fy_start.year - 2, 4, 1)
        if start_date > end_date or end_date > today or start_date < earliest_allowed:
            return Response({
                'detail': f'Date range must be ordered, not future-dated, and within the last three financial years (from {earliest_allowed.isoformat()}).',
            }, status=status.HTTP_400_BAD_REQUEST)
        segment = str(request.query_params.get('segment', '')).upper().strip()
        if segment and segment not in ('EQ', 'FO', 'COM', 'CD', 'MF'):
            return Response({'detail': 'segment must be EQ, FO, COM, CD or MF.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            page_number = int(request.query_params.get('page_number', '1'))
            page_size = int(request.query_params.get('page_size', '100'))
        except (TypeError, ValueError):
            return Response({'detail': 'page_number and page_size must be integers.'}, status=status.HTTP_400_BAD_REQUEST)
        if page_number < 1 or page_number > 10000 or page_size < 1 or page_size > 500:
            return Response({'detail': 'page_number must be 1–10000 and page_size must be 1–500.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            result = get_provider('upstox').historical_trades(
                start_date=start_date.isoformat(),
                end_date=end_date.isoformat(),
                segment=segment or None,
                page_number=page_number,
                page_size=page_size,
            )
            raw_trades = result.get('trades') or []
            if not isinstance(raw_trades, list):
                raise MarketDataError('Upstox historical-trades data is not a list.')
            trades = []
            skipped = []
            for index, item in enumerate(raw_trades):
                if not isinstance(item, dict):
                    skipped.append({'row': index, 'reason': 'Malformed trade row.'})
                    continue
                try:
                    trade_date = date.fromisoformat(str(item.get('trade_date') or ''))
                    quantity_decimal = Decimal(str(item.get('quantity')))
                    price_decimal = Decimal(str(item.get('price')))
                    if not quantity_decimal.is_finite() or quantity_decimal != quantity_decimal.to_integral_value() or quantity_decimal <= 0:
                        raise InvalidOperation
                    if not price_decimal.is_finite() or price_decimal <= 0:
                        raise InvalidOperation
                    quantity = int(quantity_decimal)
                    price = float(price_decimal)
                    if not math.isfinite(price):
                        raise InvalidOperation
                    transaction_type = str(item.get('transaction_type') or '').upper()
                    if transaction_type not in ('BUY', 'SELL'):
                        raise InvalidOperation
                    amount = None
                    if item.get('amount') not in (None, ''):
                        amount_decimal = Decimal(str(item['amount']))
                        if not amount_decimal.is_finite():
                            raise InvalidOperation
                        amount = float(amount_decimal)
                        if not math.isfinite(amount):
                            raise InvalidOperation
                    strike = None
                    if item.get('strike_price') not in (None, ''):
                        strike_decimal = Decimal(str(item['strike_price']))
                        if not strike_decimal.is_finite():
                            raise InvalidOperation
                        strike = float(strike_decimal)
                        if not math.isfinite(strike):
                            raise InvalidOperation
                    expiry = str(item.get('expiry') or '').strip() or None
                    if expiry:
                        expiry = date.fromisoformat(expiry).isoformat()
                except (InvalidOperation, TypeError, ValueError, OverflowError):
                    skipped.append({'row': index, 'trade_id': str(item.get('trade_id') or ''), 'reason': 'Trade date, quantity, price, side or optional numeric fields failed validation.'})
                    continue
                trades.append({
                    'trade_id': str(item.get('trade_id') or ''),
                    'trade_date': trade_date.isoformat(),
                    'exchange': str(item.get('exchange') or ''),
                    'segment': str(item.get('segment') or segment),
                    'transaction_type': transaction_type,
                    'quantity': quantity,
                    'price': price,
                    'amount': amount,
                    'scrip_name': str(item.get('scrip_name') or ''),
                    'symbol': str(item.get('symbol') or ''),
                    'option_type': str(item.get('option_type') or ''),
                    'strike_price': strike,
                    'expiry': expiry,
                    'isin': str(item.get('isin') or ''),
                    'instrument_token': str(item.get('instrument_token') or ''),
                })
            metadata = result.get('metadata') or {}
            page = metadata.get('page') if isinstance(metadata, dict) else {}
            if not isinstance(page, dict):
                page = {}
            def page_integer(value, fallback):
                try:
                    parsed = int(value)
                    return parsed if parsed >= 0 else fallback
                except (TypeError, ValueError, OverflowError):
                    return fallback

            pagination = {
                'page_number': page_integer(page.get('page_number'), page_number),
                'page_size': page_integer(page.get('page_size'), page_size),
                'total_records': page_integer(page.get('total_records'), None),
                'total_pages': page_integer(page.get('total_pages'), None),
            }
            return Response({
                'source': 'upstox',
                'status': 'PARTIAL' if skipped else 'AVAILABLE',
                'query': {
                    'start_date': start_date.isoformat(),
                    'end_date': end_date.isoformat(),
                    'segment': segment or 'ALL',
                },
                'pagination': pagination,
                'trade_count': len(trades),
                'trades': trades,
                'skipped_rows': skipped,
                'disclaimer': 'These are broker-reported executed trade fills. Partial executions may appear as separate trades. This endpoint does not calculate realised P&L, charges or tax lots and does not place or modify orders.',
            })
        except MarketDataError as exc:
            return Response({'source': 'upstox', 'status': 'UNAVAILABLE', 'detail': str(exc)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)


class BrokerHistoricalTradesImportView(APIView):
    """Import one validated Upstox executed-fills page into the private local database."""
    permission_classes = [IsAuthenticated, IsBrokerAccountUser]

    def post(self, request):
        history_response = BrokerHistoricalTradesView().get(request)
        if history_response.status_code != status.HTTP_200_OK:
            return history_response
        created = 0
        updated = 0
        skipped = list(history_response.data.get('skipped_rows') or [])
        with transaction.atomic():
            for index, item in enumerate(history_response.data.get('trades') or []):
                broker_trade_id = str(item.get('trade_id') or '').strip()
                if not broker_trade_id:
                    skipped.append({'row': index, 'reason': 'Broker trade ID is missing; row cannot be imported idempotently.'})
                    continue
                defaults = {
                    'trade_date': date.fromisoformat(item['trade_date']),
                    'exchange': item.get('exchange') or '',
                    'segment': item.get('segment') or '',
                    'transaction_type': item['transaction_type'],
                    'quantity': item['quantity'],
                    'price': Decimal(str(item['price'])),
                    'amount': Decimal(str(item['amount'])) if item.get('amount') is not None else None,
                    'scrip_name': item.get('scrip_name') or '',
                    'symbol': item.get('symbol') or '',
                    'option_type': item.get('option_type') or '',
                    'strike_price': Decimal(str(item['strike_price'])) if item.get('strike_price') is not None else None,
                    'expiry': item.get('expiry') or '',
                    'isin': item.get('isin') or '',
                    'instrument_token': item.get('instrument_token') or '',
                }
                _, was_created = BrokerTradeFill.objects.update_or_create(
                    user=request.user,
                    broker_trade_id=broker_trade_id,
                    defaults=defaults,
                )
                if was_created:
                    created += 1
                else:
                    updated += 1
        return Response({
            'source': 'upstox',
            'status': 'PARTIAL' if skipped else 'IMPORTED',
            'created': created,
            'updated': updated,
            'skipped_rows': skipped,
            'query': history_response.data.get('query'),
            'pagination': history_response.data.get('pagination'),
            'detail': 'Broker fills are stored privately and deduplicated by account owner plus broker trade ID. Importing fills does not change journal trades or submit broker orders.',
        }, status=status.HTTP_200_OK)


class BrokerTradeFillListView(APIView):
    permission_classes = [IsAuthenticated, IsBrokerAccountUser]

    def get(self, request):
        try:
            limit = int(request.query_params.get('limit', '200'))
        except (TypeError, ValueError):
            return Response({'detail': 'limit must be an integer.'}, status=status.HTTP_400_BAD_REQUEST)
        if limit < 1 or limit > 500:
            return Response({'detail': 'limit must be between 1 and 500.'}, status=status.HTTP_400_BAD_REQUEST)
        fills = BrokerTradeFill.objects.filter(user=request.user).select_related('journal_trade')[:limit]
        return Response({
            'source': 'upstox',
            'count': len(fills),
            'fills': [{
                'id': item.id,
                'broker_trade_id': item.broker_trade_id,
                'trade_date': item.trade_date.isoformat(),
                'exchange': item.exchange,
                'segment': item.segment,
                'transaction_type': item.transaction_type,
                'quantity': item.quantity,
                'price': str(item.price),
                'amount': str(item.amount) if item.amount is not None else None,
                'scrip_name': item.scrip_name,
                'symbol': item.symbol,
                'option_type': item.option_type,
                'strike_price': str(item.strike_price) if item.strike_price is not None else None,
                'expiry': item.expiry,
                'instrument_token': item.instrument_token,
                'journal_trade_id': item.journal_trade_id,
                'journal_role': item.journal_role or None,
            } for item in fills],
            'disclaimer': 'Private local copy of broker-reported executions. Only Upstox fills are imported; no Yahoo/demo fills are synthesized.',
        })


class BrokerTradeFillLinkView(APIView):
    """Explicitly link selected broker option fills to one owner-scoped journal trade."""
    permission_classes = [IsAuthenticated, IsBrokerAccountUser]

    def post(self, request):
        raw_ids = request.data.get('fill_ids')
        role = str(request.data.get('role') or '').upper()
        if not isinstance(raw_ids, list) or not 1 <= len(raw_ids) <= 100:
            return Response({'detail': 'Provide between 1 and 100 local broker fill IDs.'}, status=status.HTTP_400_BAD_REQUEST)
        if role not in (BrokerTradeFill.ENTRY, BrokerTradeFill.EXIT):
            return Response({'detail': 'role must be ENTRY or EXIT.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            journal_trade_id = int(request.data.get('journal_trade_id'))
            fill_ids = [int(value) for value in raw_ids]
        except (TypeError, ValueError):
            return Response({'detail': 'journal_trade_id and fill_ids must be integers.'}, status=status.HTTP_400_BAD_REQUEST)
        if len(set(fill_ids)) != len(fill_ids):
            return Response({'detail': 'fill_ids must not contain duplicates.'}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            trade = OptionTrade.objects.select_for_update().filter(user=request.user, id=journal_trade_id).first()
            if trade is None:
                return Response({'detail': 'Journal trade not found for this account.'}, status=status.HTTP_404_NOT_FOUND)
            fills = list(
                BrokerTradeFill.objects.select_for_update().filter(user=request.user, id__in=fill_ids)
            )
            if len(fills) != len(fill_ids):
                return Response({'detail': 'One or more broker fills were not found for this account.'}, status=status.HTTP_404_NOT_FOUND)

            expected_side = trade.side if role == BrokerTradeFill.ENTRY else ('SELL' if trade.side == 'BUY' else 'BUY')
            for fill in fills:
                symbol = str(fill.symbol or fill.scrip_name or '').strip().upper()
                if not symbol.startswith(trade.underlying.upper()):
                    return Response({'detail': f'Fill {fill.broker_trade_id} does not match journal underlying {trade.underlying}.'}, status=status.HTTP_400_BAD_REQUEST)
                if fill.option_type.upper() != trade.option_type or fill.strike_price is None or fill.strike_price != trade.strike or fill.expiry != trade.expiry:
                    return Response({'detail': f'Fill {fill.broker_trade_id} does not match the journal option type, strike and expiry.'}, status=status.HTTP_400_BAD_REQUEST)
                if fill.transaction_type != expected_side:
                    return Response({'detail': f'Fill {fill.broker_trade_id} has side {fill.transaction_type}; {role} requires {expected_side} for this journal trade.'}, status=status.HTTP_400_BAD_REQUEST)
                if fill.journal_trade_id not in (None, trade.id):
                    return Response({'detail': f'Fill {fill.broker_trade_id} is already linked to another journal trade.'}, status=status.HTTP_409_CONFLICT)
                if fill.journal_trade_id == trade.id and fill.journal_role not in ('', role):
                    return Response({'detail': f'Fill {fill.broker_trade_id} is already linked as {fill.journal_role}.'}, status=status.HTTP_409_CONFLICT)

            existing_role_fills = list(BrokerTradeFill.objects.filter(
                user=request.user, journal_trade=trade, journal_role=role,
            ))
            existing_ids = {item.id for item in existing_role_fills}
            role_quantity = sum(item.quantity for item in existing_role_fills)
            role_quantity += sum(item.quantity for item in fills if item.id not in existing_ids)
            if role_quantity > trade.quantity:
                return Response({'detail': f'Linked {role.lower()} fills total {role_quantity}, exceeding journal quantity {trade.quantity}.'}, status=status.HTTP_400_BAD_REQUEST)

            if role == BrokerTradeFill.EXIT:
                entry_quantity = sum(item.quantity for item in BrokerTradeFill.objects.filter(
                    user=request.user, journal_trade=trade, journal_role=BrokerTradeFill.ENTRY,
                ))
                if role_quantity > entry_quantity:
                    return Response({'detail': 'Exit fills cannot exceed the quantity already linked as entry fills.'}, status=status.HTTP_400_BAD_REQUEST)

            for fill in fills:
                if fill.journal_trade_id is None:
                    fill.journal_trade = trade
                    fill.journal_role = role
                    fill.save(update_fields=['journal_trade', 'journal_role'])

            trade.refresh_from_db()
            trade.broker_fills_cache = list(trade.broker_fills.all())
            return Response({
                'trade': _serialize_option_trade(trade),
                'linked_fill_count': len(fills),
                'role': role,
                'detail': 'Selected broker fills were linked to this journal trade. Journal entry/exit prices are not overwritten; broker-fill P&L is reported separately.',
            })


class BrokerTradeChargesView(APIView):
    """Read-only aggregate official Upstox charges for one segment within one financial year."""
    permission_classes = [IsAuthenticated, IsBrokerAccountUser]

    def get(self, request):
        provider_name = str(request.query_params.get('provider', 'upstox')).lower()
        if provider_name != 'upstox':
            return Response({
                'source': provider_name,
                'status': 'UNAVAILABLE',
                'detail': 'Official broker trade charges are available only through Upstox.',
            }, status=status.HTTP_400_BAD_REQUEST)
        try:
            start_date = date.fromisoformat(str(request.query_params.get('start_date') or ''))
            end_date = date.fromisoformat(str(request.query_params.get('end_date') or ''))
        except ValueError:
            return Response({'detail': 'Provide start_date and end_date in YYYY-MM-DD format.'}, status=status.HTTP_400_BAD_REQUEST)
        segment = str(request.query_params.get('segment') or 'FO').upper().strip()
        if segment not in ('EQ', 'FO', 'COM', 'CD'):
            return Response({'detail': 'segment must be EQ, FO, COM or CD for the official charges API.'}, status=status.HTTP_400_BAD_REQUEST)
        if start_date > end_date or end_date > timezone.localdate():
            return Response({'detail': 'Charge report dates must be ordered and cannot be future-dated.'}, status=status.HTTP_400_BAD_REQUEST)
        start_fy = start_date.year if start_date.month >= 4 else start_date.year - 1
        end_fy = end_date.year if end_date.month >= 4 else end_date.year - 1
        if start_fy != end_fy:
            return Response({'detail': 'Upstox trade-charge reports require the full date range to fall within one Indian financial year.'}, status=status.HTTP_400_BAD_REQUEST)
        financial_year = f'{start_fy % 100:02d}{(start_fy + 1) % 100:02d}'

        def amount(parent, key, required=False):
            if not isinstance(parent, dict):
                raise MarketDataError('Upstox trade-charge breakdown contains an invalid ' + key + ' section.')
            raw = parent.get(key)
            if raw in (None, ''):
                if required:
                    raise MarketDataError('Upstox trade-charge breakdown is missing ' + key + '.')
                return None
            try:
                value = Decimal(str(raw))
                if not value.is_finite() or value < 0:
                    raise InvalidOperation
                return round(float(value), 4)
            except (InvalidOperation, TypeError, ValueError, OverflowError) as exc:
                raise MarketDataError('Upstox trade-charge field ' + key + ' is invalid.') from exc

        try:
            breakdown = get_provider('upstox').historical_trade_charges(
                from_date=start_date.strftime('%d-%m-%Y'),
                to_date=end_date.strftime('%d-%m-%Y'),
                segment=segment,
                financial_year=financial_year,
            )
            taxes = breakdown.get('taxes') or {}
            charges = breakdown.get('charges') or {}
            normalized = {
                'total': amount(breakdown, 'total', required=True),
                'brokerage': amount(breakdown, 'brokerage'),
                'taxes': {
                    'gst': amount(taxes, 'gst'),
                    'stt': amount(taxes, 'stt'),
                    'stamp_duty': amount(taxes, 'stamp_duty'),
                },
                'charges': {
                    'transaction': amount(charges, 'transaction'),
                    'clearing': amount(charges, 'clearing'),
                    'ipft': amount(charges, 'ipft'),
                    'others': amount(charges, 'others'),
                    'sebi_turnover': amount(charges, 'sebi_turnover'),
                    'demat_transaction': amount(charges, 'demat_transaction'),
                },
            }
            return Response({
                'source': 'upstox',
                'status': 'AVAILABLE',
                'segment': segment,
                'start_date': start_date.isoformat(),
                'end_date': end_date.isoformat(),
                'financial_year': financial_year,
                'charges_breakdown': normalized,
                'allocation': 'AGGREGATE_SEGMENT_PERIOD_ONLY',
                'disclaimer': 'These are official broker charges aggregated for the selected segment and date range, not per-trade allocations. Trade-level net P&L cannot be derived by assigning this total to an individual journal trade. Use the report as an account-level reconciliation total.',
            })
        except MarketDataError as exc:
            return Response({'source': 'upstox', 'status': 'UNAVAILABLE', 'detail': str(exc)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)


class BrokerPortfolioFundsView(APIView):
    """Authenticated read-only account funds and margin breakdown from Upstox V3."""
    permission_classes = [IsAuthenticated, IsBrokerAccountUser]

    def get(self, request):
        provider_name = str(request.query_params.get('provider', 'upstox')).lower()
        if provider_name != 'upstox':
            return Response({
                'source': provider_name,
                'status': 'UNAVAILABLE',
                'detail': 'Account funds and margin are available only from the linked Upstox account. Yahoo Finance has no broker-funds API.',
            }, status=status.HTTP_400_BAD_REQUEST)

        def object_value(parent, key):
            if not isinstance(parent, dict):
                raise MarketDataError('Upstox V3 funds response contains an invalid parent section for ' + key + '.')
            value = parent.get(key)
            if value is None:
                return {}
            if not isinstance(value, dict):
                raise MarketDataError('Upstox V3 funds response contains an invalid ' + key + ' section.')
            return value

        def number_value(parent, key):
            if key not in parent or parent[key] is None:
                return None
            try:
                value = Decimal(str(parent[key]))
                if not value.is_finite():
                    raise InvalidOperation
                converted = float(value)
                if not math.isfinite(converted):
                    raise InvalidOperation
                return converted
            except (InvalidOperation, TypeError, ValueError, OverflowError):
                raise MarketDataError('Upstox V3 funds response contains an invalid numeric field: ' + key + '.')

        def delivery_margin(parent):
            return {
                'total': number_value(parent, 'total'),
                'equity': number_value(parent, 'equity'),
                'fo_settlement': number_value(parent, 'fo_settlement'),
            }

        def margin_used(parent, include_loss=False):
            result = {
                'total': number_value(parent, 'total'),
                'mtf': number_value(parent, 'mtf'),
                'span_exposure': number_value(parent, 'span_exposure'),
                'cash_margin_var_elm': number_value(parent, 'cash_margin_var_elm'),
                'premium_present': number_value(parent, 'premium_present'),
                'delivery_margin': delivery_margin(object_value(parent, 'delivery_margin')),
            }
            if include_loss:
                loss = object_value(parent, 'loss')
                result['loss'] = {
                    'total': number_value(loss, 'total'),
                    'realised': number_value(loss, 'realised'),
                    'unrealised': number_value(loss, 'unrealised'),
                }
            return result

        try:
            data = get_provider('upstox').funds_and_margin_v3()
            available = object_value(data, 'available_to_trade')
            cash = object_value(available, 'cash_available_to_trade')
            pledge = object_value(available, 'pledge_available_to_trade')
            if not cash or not pledge:
                raise MarketDataError('Upstox V3 funds response is missing cash or pledged available-to-trade details.')
            cash_balance = object_value(cash, 'cash')
            cash_used = margin_used(object_value(cash, 'margin_used'), include_loss=True)
            pledge_source = object_value(pledge, 'margin_from_pledge')
            pledge_used = margin_used(object_value(pledge, 'margin_used'))
            unavailable = object_value(data, 'unavailable_to_trade')
            cash_unavailable = object_value(unavailable, 'cash_unavailable_to_trade')
            unsettled = object_value(cash_unavailable, 'unsettled_profit')
            pledge_unavailable = object_value(unavailable, 'pledge_unavailable_to_trade')
            funds = {
                'available_to_trade': {
                    'total': number_value(available, 'total'),
                    'cash_available_to_trade': {
                        'total': number_value(cash, 'total'),
                        'cash': {
                            'opening_balance': number_value(cash_balance, 'opening_balance'),
                            'added_today': number_value(cash_balance, 'added_today'),
                            'withdrawn_today': number_value(cash_balance, 'withdrawn_today'),
                            'amount_from_stock_sale': number_value(cash_balance, 'amount_from_stock_sale'),
                            'unpaid_charges': number_value(cash_balance, 'unpaid_charges'),
                        },
                        'margin_used': cash_used,
                    },
                    'pledge_available_to_trade': {
                        'total': number_value(pledge, 'total'),
                        'margin_from_pledge': {
                            'total': number_value(pledge_source, 'total'),
                            'equity': number_value(pledge_source, 'equity'),
                            'mutual_funds': number_value(pledge_source, 'mutual_funds'),
                        },
                        'margin_used': pledge_used,
                    },
                },
                'unavailable_to_trade': {
                    'cash_unavailable_to_trade': {
                        'unsettled_profit': {
                            'todays_profit': number_value(unsettled, 'todays_profit'),
                            'previous_days': number_value(unsettled, 'previous_days'),
                        },
                    },
                    'pledge_unavailable_to_trade': {
                        'equity': number_value(pledge_unavailable, 'equity'),
                        'mutual_funds': number_value(pledge_unavailable, 'mutual_funds'),
                    },
                },
            }
            if funds['available_to_trade']['total'] is None:
                raise MarketDataError('Upstox V3 funds response did not include total available-to-trade funds.')
            return Response({
                'source': 'upstox',
                'status': 'AVAILABLE',
                'captured_at': timezone.now().isoformat(),
                'funds': funds,
                'disclaimer': 'Read-only account funds snapshot from the official Upstox V3 API. Available-to-trade values and margin usage are broker-reported; this is not a prediction of future margin, a liquidation estimate or an order.',
            })
        except MarketDataError as exc:
            return Response({'source': 'upstox', 'status': 'UNAVAILABLE', 'detail': str(exc)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)


class BrokerPortfolioSnapshotView(APIView):
    """Authenticated, read-only Upstox positions and holdings snapshot."""
    permission_classes = [IsAuthenticated, IsBrokerAccountUser]

    def get(self, request):
        provider_name = str(request.query_params.get('provider', 'upstox')).lower()
        if provider_name != 'upstox':
            return Response(
                {'detail': 'Broker portfolio sync is supported only through Upstox. Yahoo Finance has no account portfolio API.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            snapshot = get_provider('upstox').portfolio_snapshot()
        except MarketDataError as exc:
            return Response({'status': 'UNAVAILABLE', 'source': 'upstox', 'detail': str(exc)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(snapshot)


class BrokerPortfolioHoldingsRiskView(APIView):
    """Read-only concentration analysis for actual Upstox NSE/BSE cash holdings."""
    permission_classes = [IsAuthenticated, IsBrokerAccountUser]

    def get(self, request):
        provider_name = str(request.query_params.get('provider', 'upstox')).lower()
        if provider_name != 'upstox':
            return Response({
                'status': 'UNAVAILABLE',
                'detail': 'Broker holdings risk is available only from the Upstox account snapshot; Yahoo has no account holdings API.',
            }, status=status.HTTP_400_BAD_REQUEST)
        try:
            snapshot = get_provider('upstox').portfolio_snapshot()
            result = build_broker_equity_exposure(snapshot)
            return Response(result)
        except MarketDataError as exc:
            return Response({
                'status': 'UNAVAILABLE',
                'source': 'upstox',
                'detail': str(exc),
            }, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except ValueError as exc:
            return Response({'status': 'UNAVAILABLE', 'detail': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


class BrokerPortfolioAggregateRiskView(APIView):
    """Read-only combined cash-equity, ETF and supported F&O exposure snapshot."""
    permission_classes = [IsAuthenticated, IsBrokerAccountUser]

    def get(self, request):
        provider_name = str(request.query_params.get('provider', 'upstox')).lower()
        if provider_name != 'upstox':
            return Response({
                'status': 'UNAVAILABLE',
                'detail': 'Broker-synced cross-asset risk requires Upstox account holdings and positions; Yahoo has no broker portfolio API.',
            }, status=status.HTTP_400_BAD_REQUEST)
        try:
            provider = get_provider('upstox')
            snapshot = provider.portfolio_snapshot()
            equity = build_broker_equity_exposure(snapshot)
            derivatives = build_broker_derivatives_exposure(
                snapshot,
                provider,
                max_quote_age_seconds=os.getenv('TRADEX_OPTIONS_MAX_QUOTE_AGE_SECONDS', '60'),
            )
            combined = build_cross_asset_exposure(equity, derivatives)
            stress = build_cross_asset_stress(equity, derivatives)
            volatility_time_stress = build_cross_asset_volatility_time_stress(derivatives)
            history_derivatives = derivatives
            has_stale_derivative_marks = any(
                'stale' in str(item.get('reason') or '').lower()
                for item in derivatives.get('skipped_positions') or []
            )
            if has_stale_derivative_marks:
                try:
                    history_derivatives = build_broker_derivatives_exposure(
                        snapshot, provider, max_quote_age_seconds=18 * 60 * 60
                    )
                except (MarketDataError, ValueError, TypeError):
                    history_derivatives = derivatives
            snapshot_record = (
                record_broker_equity_snapshot(equity, captured_at=snapshot.get('captured_at'), derivatives_result=history_derivatives)
                if equity.get('positions') or history_derivatives.get('positions')
                else {'status': 'NOT_RECORDED_NO_ELIGIBLE_POSITIONS'}
            )
            historical_holdings_var = broker_equity_historical_var()
            return Response({
                'status': 'AVAILABLE' if combined['status'] == 'AVAILABLE' else 'PARTIAL',
                'source': 'upstox',
                'captured_at': snapshot.get('captured_at'),
                'equity': equity,
                'derivatives': derivatives,
                'combined': combined,
                'stress': stress,
                'volatility_time_stress': volatility_time_stress,
                'snapshot_record': snapshot_record,
                'historical_holdings_var': historical_holdings_var,
                'disclaimer': 'Read-only analysis of the current Upstox broker snapshot. No orders are placed, modified or cancelled.',
            })
        except MarketDataError as exc:
            return Response({'status': 'UNAVAILABLE', 'source': 'upstox', 'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except (KeyError, TypeError, ValueError) as exc:
            return Response({'status': 'UNAVAILABLE', 'source': 'upstox', 'detail': f'Unable to validate broker cross-asset risk inputs: {exc}'}, status=status.HTTP_502_BAD_GATEWAY)


class BrokerPortfolioGreeksView(APIView):
    """Build model-based Greeks from actual, read-only Upstox NIFTY option positions."""
    permission_classes = [IsAuthenticated, IsBrokerAccountUser]

    def get(self, request):
        try:
            snapshot = get_provider('upstox').portfolio_snapshot()
            raw_positions = snapshot.get('positions') or []
            active = []
            skipped = []
            for row in raw_positions:
                if not isinstance(row, dict):
                    skipped.append({'instrument': 'Unknown', 'reason': 'Malformed broker position row.'})
                    continue
                instrument_key = str(row.get('instrument_token') or row.get('instrument_key') or '')
                try:
                    signed_quantity = float(row.get('quantity') or 0)
                except (TypeError, ValueError, OverflowError):
                    skipped.append({'instrument': instrument_key or 'Unknown', 'reason': 'Broker quantity is invalid.'})
                    continue
                if not math.isfinite(signed_quantity) or not signed_quantity.is_integer():
                    skipped.append({'instrument': instrument_key or 'Unknown', 'reason': 'Broker quantity is not a finite whole number.'})
                    continue
                if signed_quantity == 0:
                    continue
                active.append({
                    'instrument_key': instrument_key,
                    'signed_quantity': int(signed_quantity),
                    'trading_symbol': row.get('trading_symbol') or row.get('tradingsymbol') or instrument_key,
                })

            if not active:
                return Response({
                    'status': 'AVAILABLE',
                    'source': 'upstox',
                    'captured_at': snapshot.get('captured_at'),
                    'positions': [],
                    'portfolio_greeks': {'delta': 0, 'gamma': 0, 'theta_per_day': 0, 'vega_per_1pct_iv': 0},
                    'skipped_positions': skipped,
                    'detail': 'No non-zero open broker positions were returned.',
                    'disclaimer': 'Read-only broker snapshot. No orders are placed, changed or cancelled.',
                })

            contract_payload = get_option_contracts('upstox')
            contract_map = {
                str(item.get('instrument_key')): item
                for item in contract_payload.get('contracts', [])
                if isinstance(item, dict) and item.get('instrument_key')
            }
            matched = []
            for position in active:
                contract = contract_map.get(position['instrument_key'])
                if not contract or str(contract.get('underlying_symbol') or '').upper() not in ('NIFTY', 'NIFTY 50'):
                    skipped.append({
                        'instrument': position['trading_symbol'],
                        'reason': 'Not a current NIFTY CE/PE contract in the broker contract master.',
                    })
                    continue
                if str(contract.get('instrument_type') or '').upper() not in ('CE', 'PE'):
                    skipped.append({'instrument': position['trading_symbol'], 'reason': 'Only NIFTY CE/PE positions are included.'})
                    continue
                matched.append((position, contract))

            if not matched:
                return Response({
                    'status': 'NO_ELIGIBLE_NIFTY_OPTIONS',
                    'source': 'upstox',
                    'captured_at': snapshot.get('captured_at'),
                    'positions': [],
                    'portfolio_greeks': {'delta': 0, 'gamma': 0, 'theta_per_day': 0, 'vega_per_1pct_iv': 0},
                    'skipped_positions': skipped,
                    'detail': 'No open NIFTY CE/PE positions could be matched to the current Upstox contract master.',
                    'disclaimer': 'Only current broker-returned positions are inspected. This endpoint is read-only.',
                })

            from datetime import datetime
            from zoneinfo import ZoneInfo
            market_tz = ZoneInfo('Asia/Kolkata')
            now = datetime.now(market_tz)
            by_expiry = {}
            for position, contract in matched:
                by_expiry.setdefault(str(contract['expiry']), []).append((position, contract))

            totals = {'delta': 0.0, 'gamma': 0.0, 'theta_per_day': 0.0, 'vega_per_1pct_iv': 0.0}
            output = []
            for expiry, expiry_positions in by_expiry.items():
                chain = get_option_chain('upstox', expiry)
                quoted_chain = enrich_option_chain_quotes(chain)
                quote_map = {}
                for row in quoted_chain.get('chain') or []:
                    for kind, field in (('CE', 'call'), ('PE', 'put')):
                        leg = row.get(field) or {}
                        if leg.get('instrument_key'):
                            quote_map[str(leg['instrument_key'])] = (row, leg, kind)

                expiry_close = datetime.combine(
                    date.fromisoformat(expiry),
                    datetime.strptime('15:30', '%H:%M').time(),
                    tzinfo=market_tz,
                )
                days = (expiry_close - now).total_seconds() / 86400
                if days <= 0:
                    for position, contract in expiry_positions:
                        skipped.append({'instrument': position['trading_symbol'], 'reason': 'Contract expiry has passed; Greeks are not estimated.'})
                    continue

                for position, contract in expiry_positions:
                    matched_quote = quote_map.get(position['instrument_key'])
                    if not matched_quote:
                        skipped.append({'instrument': position['trading_symbol'], 'reason': 'No matching option-chain quote was returned.'})
                        continue
                    chain_row, leg, kind = matched_quote
                    if leg.get('quote_status') != 'FRESH':
                        skipped.append({'instrument': position['trading_symbol'], 'reason': 'Quote is missing, stale or has no verifiable exchange timestamp.'})
                        continue
                    try:
                        spot = float(quoted_chain['spot'])
                        strike = float(contract['strike_price'])
                        raw_iv = float(leg.get('iv'))
                        iv = raw_iv / 100 if raw_iv > 1 else raw_iv
                        ltp = float(leg.get('ltp'))
                        quantity = abs(int(position['signed_quantity']))
                        if not all(math.isfinite(value) for value in (spot, strike, iv, ltp)) or min(spot, strike, iv, ltp) <= 0:
                            raise ValueError('Invalid spot, strike, IV or premium.')
                        if quantity <= 0:
                            raise ValueError('Zero net position.')
                        greeks = black_scholes_greeks(spot, strike, days, 0.07, iv, kind)
                    except (KeyError, TypeError, ValueError, OverflowError) as exc:
                        skipped.append({'instrument': position['trading_symbol'], 'reason': f'Unable to calculate Greeks: {exc}'})
                        continue

                    side = 'BUY' if position['signed_quantity'] > 0 else 'SELL'
                    sign = 1 if side == 'BUY' else -1
                    # Upstox position quantity is in underlying units, not number of lots.
                    scale = sign * quantity
                    exposure = {key: greeks[key] * scale for key in totals}
                    for key, value in exposure.items():
                        totals[key] += value
                    output.append({
                        'instrument_key': position['instrument_key'],
                        'trading_symbol': position['trading_symbol'],
                        'expiry': expiry,
                        'type': kind,
                        'side': side,
                        'quantity_units': quantity,
                        'lot_size': contract.get('lot_size'),
                        'spot': spot,
                        'strike': strike,
                        'days_to_expiry': round(days, 4),
                        'iv_decimal': round(iv, 6),
                        'last_price': ltp,
                        'quote_timestamp': leg.get('quote_timestamp'),
                        'greeks': {key: round(value, 6) for key, value in exposure.items()},
                    })

            return Response({
                'status': 'AVAILABLE' if output and not skipped else ('PARTIAL' if output else 'NO_FRESH_ELIGIBLE_QUOTES'),
                'source': 'upstox',
                'captured_at': snapshot.get('captured_at'),
                'quote_source': 'UPSTOX_V3_FULL_MARKET_QUOTES',
                'positions': output,
                'portfolio_greeks': {key: round(value, 6) for key, value in totals.items()},
                'skipped_positions': skipped,
                'coverage': {'broker_open_positions': len(active), 'eligible_nifty_contracts': len(matched), 'greeks_calculated': len(output), 'skipped': len(skipped)},
                'assumptions': 'Actual broker net quantities are signed BUY/SELL exposures in underlying units. Greeks are recalculated with Black–Scholes–Merton using Upstox chain IV, 7% risk-free rate, European exercise and no dividends.',
                'disclaimer': 'Read-only model-based sensitivity aggregation from the current Upstox snapshot and timestamp-validated quotes. It is not broker margin, liquidation value, realized P&L, or a forecast. Stale or unverifiable quotes are excluded; no missing values are synthesized. No broker orders are placed.',
            })
        except MarketDataError as exc:
            return Response({'status': 'UNAVAILABLE', 'source': 'upstox', 'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except (KeyError, TypeError, ValueError) as exc:
            return Response({'status': 'UNAVAILABLE', 'source': 'upstox', 'detail': f'Unable to validate broker portfolio risk inputs: {exc}'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)


class PortfolioCorrelationView(APIView):
    """Measure historical diversification context from provider-returned daily candles."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        raw_symbols = request.data.get('symbols')
        provider_name = str(request.data.get('provider', 'upstox')).lower()
        try:
            outputsize = int(request.data.get('outputsize', 120))
        except (TypeError, ValueError):
            return Response({'detail': 'outputsize must be a whole number.'}, status=status.HTTP_400_BAD_REQUEST)

        if not isinstance(raw_symbols, list) or not 2 <= len(raw_symbols) <= 12:
            return Response({'detail': 'Provide between two and twelve symbols for correlation analysis.'}, status=status.HTTP_400_BAD_REQUEST)
        if provider_name not in ('upstox', 'yahoo'):
            return Response({'detail': 'Choose Upstox or Yahoo Finance.'}, status=status.HTTP_400_BAD_REQUEST)
        if not 21 <= outputsize <= 500:
            return Response({'detail': 'outputsize must be between 21 and 500 daily candles.'}, status=status.HTTP_400_BAD_REQUEST)

        symbols = []
        for value in raw_symbols:
            symbol = str(value or '').strip().upper()
            if not symbol or not re.fullmatch(r'[A-Z0-9&._ -]{1,32}', symbol):
                return Response({'detail': f'Invalid market symbol: {value!r}.'}, status=status.HTTP_400_BAD_REQUEST)
            symbol = ' '.join(symbol.split())
            if symbol not in symbols:
                symbols.append(symbol)
        if len(symbols) < 2:
            return Response({'detail': 'Provide at least two distinct symbols.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            provider = get_provider(provider_name)
        except (MarketDataError, ValueError) as exc:
            return Response({'status': 'DATA_UNAVAILABLE', 'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        return_series = {}
        coverage = []
        for symbol in symbols:
            try:
                candles = provider.candles(symbol, interval='1day', outputsize=outputsize)
                series = daily_returns(candles)
                return_series[symbol] = series
                coverage.append({
                    'symbol': symbol,
                    'status': 'AVAILABLE' if series else 'NO_RETURN_DATA',
                    'candles_returned': len(candles),
                    'daily_returns': len(series),
                    'first_return_date': min(series) if series else None,
                    'last_return_date': max(series) if series else None,
                })
            except (MarketDataError, ValueError, TypeError) as exc:
                return_series[symbol] = {}
                coverage.append({
                    'symbol': symbol,
                    'status': 'UNAVAILABLE',
                    'candles_returned': 0,
                    'daily_returns': 0,
                    'first_return_date': None,
                    'last_return_date': None,
                    'detail': str(exc),
                })

        available_symbols = [symbol for symbol in symbols if return_series[symbol]]
        if not available_symbols:
            return Response({
                'status': 'DATA_UNAVAILABLE',
                'provider': provider_name,
                'coverage': coverage,
                'detail': 'The selected provider returned no daily return series for the requested symbols.',
            }, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        matrix_result = build_correlation_matrix(return_series, min_observations=20)
        insufficient_pairs = sum(1 for pair in matrix_result['pairs'] if pair['correlation'] is None)
        weighted_risk = None
        if 'weights' in request.data:
            try:
                weighted_risk = weighted_portfolio_metrics(
                    return_series,
                    request.data.get('weights'),
                    min_observations=20,
                )
            except ValueError as exc:
                return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response({
            'status': 'PARTIAL' if any(item['status'] != 'AVAILABLE' for item in coverage) or insufficient_pairs else 'AVAILABLE',
            'provider': provider_name,
            'interval': '1day',
            'coverage': coverage,
            **matrix_result,
            'insufficient_pairs': insufficient_pairs,
            'weighted_portfolio': weighted_risk,
            'scope_note': (
                'Correlation is historical diversification context, not a forecast or a guarantee that assets will remain correlated. '
                'Only provider-returned daily closes are used; pairs need at least 20 aligned daily returns. '
                'Optional weighted risk uses signed user-entered weights and only complete dates shared by every weighted symbol. '
                'The endpoint does not read broker holdings or infer portfolio weights.'
            ),
        })


class PortfolioGreeksView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        positions = request.data.get('positions') or []
        if not isinstance(positions, list) or not positions or len(positions) > 50:
            return Response({'detail': 'Provide between one and fifty manual option positions.'}, status=status.HTTP_400_BAD_REQUEST)
        totals = {'delta': 0.0, 'gamma': 0.0, 'theta_per_day': 0.0, 'vega_per_1pct_iv': 0.0}
        output = []
        try:
            for position in positions:
                side = str(position.get('side', 'BUY')).upper()
                quantity = int(position.get('quantity', 1))
                multiplier = int(position.get('contract_multiplier', 1))
                if side not in ('BUY', 'SELL') or quantity <= 0 or multiplier <= 0:
                    raise ValueError('Each position requires BUY/SELL and positive quantity and contract multiplier.')
                sign = 1 if side == 'BUY' else -1
                greeks = black_scholes_greeks(
                    float(position['spot']),
                    float(position['strike']),
                    float(position['days']),
                    float(position.get('rate', '.07')),
                    float(position['iv']),
                    str(position['type']).upper(),
                )
                scale = sign * quantity * multiplier
                exposure = {
                    key: greeks[key] * scale
                    for key in totals
                }
                for key, value in exposure.items():
                    totals[key] += value
                output.append({
                    'type': str(position['type']).upper(),
                    'side': side,
                    'quantity': quantity,
                    'contract_multiplier': multiplier,
                    'greeks_per_position': exposure,
                })
        except (KeyError, TypeError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({
            'positions': output,
            'portfolio_greeks': {key: round(value, 6) for key, value in totals.items()},
            'assumptions': 'Manual positions scaled by quantity × user-entered contract multiplier. Black–Scholes–Merton; European exercise, constant volatility, dividends ignored.',
            'disclaimer': 'This is a model-based sensitivity aggregation, not broker margin, liquidation value or a verified portfolio sync.',
        })


class OptionContractMasterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        provider_name = request.query_params.get('provider', 'upstox')
        expiry = request.query_params.get('expiry')
        scope = str(request.query_params.get('scope') or '').lower()
        try:
            if expiry:
                date.fromisoformat(expiry)
            if scope == 'margin':
                if str(provider_name).lower() != 'upstox':
                    return Response({'detail': 'The supported multi-asset margin contract master is available only through Upstox.'}, status=status.HTTP_400_BAD_REQUEST)
                contracts = get_provider('upstox').option_contract_master()
                today = timezone.localdate()
                supported = []
                for item in contracts:
                    segment = str(item.get('segment') or '').upper()
                    kind = str(item.get('instrument_type') or '').upper()
                    underlying_type = str(item.get('underlying_type') or '').upper()
                    eligible = (
                        segment in ('NSE_FO', 'BSE_FO') and underlying_type in ('EQUITY', 'INDEX') and kind in ('CE', 'PE', 'FUT')
                    ) or (
                        segment == 'MCX_FO' and underlying_type == 'COM' and kind == 'FUT'
                    ) or (
                        segment in ('NCD_FO', 'BCD_FO') and underlying_type == 'CUR' and kind == 'FUT'
                    )
                    if not eligible:
                        continue
                    try:
                        if date.fromisoformat(str(item.get('expiry') or '')) < today:
                            continue
                        lot_size = Decimal(str(item.get('lot_size')))
                        freeze_quantity = Decimal(str(item.get('freeze_quantity')))
                        if not lot_size.is_finite() or lot_size <= 0 or not freeze_quantity.is_finite() or freeze_quantity <= 0:
                            continue
                    except (TypeError, ValueError, InvalidOperation, OverflowError):
                        continue
                    if expiry and item.get('expiry') != expiry:
                        continue
                    supported.append(item)
                return Response({
                    'source': 'upstox',
                    'status': 'AVAILABLE',
                    'scope': 'EQUITY_INDEX_OPTIONS_FUTURES_AND_CURRENCY_COMMODITY_FUTURES',
                    'contract_count': len(supported),
                    'contracts': supported,
                })
            return Response(get_option_contracts(provider_name, expiry))
        except (MarketDataError, ValueError) as exc:
            return Response({
                'detail': str(exc),
                'source': provider,
                'status': 'UNAVAILABLE',
                'contracts': [],
            }, status=status.HTTP_503_SERVICE_UNAVAILABLE)


class PremiumModelTrainView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        provider = str(request.data.get('provider', 'upstox')).lower()
        expiry = request.data.get('expiry')
        if provider not in ('upstox', 'yahoo'):
            return Response({'detail': 'provider must be upstox or yahoo.'}, status=status.HTTP_400_BAD_REQUEST)
        if expiry:
            try:
                date.fromisoformat(expiry)
            except (TypeError, ValueError):
                return Response({'detail': 'expiry must use YYYY-MM-DD.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            result = train_premium_forecaster(provider, expiry)
            return Response(result)
        except (RuntimeError, ValueError) as exc:
            return Response({'status': 'TRAINING_UNAVAILABLE', 'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class PremiumForecastView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        provider = str(request.query_params.get('provider', 'upstox')).lower()
        try:
            chain = get_option_chain(provider, request.query_params.get('expiry'))
            archive_option_chain(chain)
            result = forecast_chain_premiums(chain, provider)
            return Response(result, status=status.HTTP_200_OK)
        except MarketDataError as exc:
            return Response({
                'status': 'DATA_UNAVAILABLE',
                'detail': str(exc),
                'forecasts': [],
            }, status=status.HTTP_503_SERVICE_UNAVAILABLE)



class PortfolioStressView(APIView):
    """Reprice manually entered option positions under explicit spot/IV/time shocks."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        positions = request.data.get('positions') or []
        if not isinstance(positions, list) or not positions or len(positions) > 50:
            return Response({'detail': 'Provide between one and fifty manual option positions.'}, status=status.HTTP_400_BAD_REQUEST)

        spot_shocks = request.data.get('spot_shocks', [-0.05, -0.02, 0, 0.02, 0.05])
        iv_shocks = request.data.get('iv_shocks', [-0.10, -0.05, 0, 0.05, 0.10])
        time_decays = request.data.get('time_decay_days', [0, 1, 3, 7])
        if not all(isinstance(values, list) and 1 <= len(values) <= 5 for values in (spot_shocks, iv_shocks, time_decays)):
            return Response({'detail': 'Provide one to five values for each scenario axis.'}, status=status.HTTP_400_BAD_REQUEST)

        def finite(value, label):
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f'{label} must be a finite numeric value.') from exc
            if not math.isfinite(number):
                raise ValueError(f'{label} must be finite.')
            return number

        normalized = []
        try:
            for index, position in enumerate(positions, start=1):
                if not isinstance(position, dict):
                    raise ValueError(f'Position {index} must be an object.')
                side = str(position.get('side', 'BUY')).upper()
                kind = str(position.get('type', '')).upper()
                quantity_raw = finite(position.get('quantity', 1), f'position {index} quantity')
                multiplier_raw = finite(position.get('contract_multiplier', 1), f'position {index} contract multiplier')
                if not quantity_raw.is_integer() or not multiplier_raw.is_integer():
                    raise ValueError('Quantity and contract multiplier must be whole numbers.')
                quantity, multiplier = int(quantity_raw), int(multiplier_raw)
                spot = finite(position.get('spot'), f'position {index} spot')
                strike = finite(position.get('strike'), f'position {index} strike')
                days = finite(position.get('days'), f'position {index} days')
                volatility = finite(position.get('iv'), f'position {index} IV')
                rate = finite(position.get('rate', 0.07), f'position {index} rate')
                mark = finite(position.get('mark_premium'), f'position {index} current mark premium')
                if side not in ('BUY', 'SELL') or kind not in ('CE', 'PE'):
                    raise ValueError(f'Position {index} requires CE/PE and BUY/SELL.')
                if quantity <= 0 or multiplier <= 0 or spot <= 0 or strike <= 0 or days <= 0 or volatility <= 0 or mark <= 0:
                    raise ValueError(f'Position {index} requires positive quantity, multiplier, spot, strike, days, IV and current mark premium.')
                if days > 36500 or volatility > 5 or not -1 <= rate <= 1:
                    raise ValueError(f'Position {index} is outside supported BSM model ranges.')
                normalized.append({
                    'side': side, 'type': kind, 'quantity': quantity, 'multiplier': multiplier,
                    'spot': spot, 'strike': strike, 'days': days, 'iv': volatility,
                    'rate': rate, 'mark': mark,
                })

            normalized_spot_shocks = [finite(value, 'spot shock') for value in spot_shocks]
            normalized_iv_shocks = [finite(value, 'IV shock') for value in iv_shocks]
            normalized_time_decays = [finite(value, 'time decay days') for value in time_decays]
            if any(value < -0.5 or value > 0.5 for value in normalized_spot_shocks):
                raise ValueError('Spot shocks must be between -0.50 and +0.50 (percentage as decimal).')
            if any(value < -1 or value > 1 for value in normalized_iv_shocks):
                raise ValueError('IV shocks must be between -1.0 and +1.0 (absolute volatility decimal).')
            if any(value < 0 or value > 36500 for value in normalized_time_decays):
                raise ValueError('Time decay days must be between 0 and 36500.')
        except (TypeError, ValueError, OverflowError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        scenarios = []
        for spot_shock in normalized_spot_shocks:
            for iv_shock in normalized_iv_shocks:
                for days_elapsed in normalized_time_decays:
                    portfolio_pnl = 0.0
                    position_rows = []
                    for position in normalized:
                        scenario_spot = position['spot'] * (1 + spot_shock)
                        scenario_iv = max(0.01, position['iv'] + iv_shock)
                        remaining_days = max(0.0, position['days'] - days_elapsed)
                        if remaining_days <= 0:
                            scenario_price = (
                                max(0.0, scenario_spot - position['strike'])
                                if position['type'] == 'CE'
                                else max(0.0, position['strike'] - scenario_spot)
                            )
                        else:
                            model = black_scholes_greeks(
                                scenario_spot,
                                position['strike'],
                                remaining_days,
                                position['rate'],
                                scenario_iv,
                                position['type'],
                            )
                            scenario_price = model['theoretical_price']
                        direction = 1 if position['side'] == 'BUY' else -1
                        pnl = (scenario_price - position['mark']) * position['quantity'] * position['multiplier'] * direction
                        portfolio_pnl += pnl
                        position_rows.append({
                            'type': position['type'],
                            'side': position['side'],
                            'quantity': position['quantity'],
                            'contract_multiplier': position['multiplier'],
                            'scenario_theoretical_premium': round(scenario_price, 4),
                            'mark_to_scenario_pnl': round(pnl, 2),
                        })
                    scenarios.append({
                        'spot_shock_percent': round(spot_shock * 100, 2),
                        'iv_shock_points': round(iv_shock * 100, 2),
                        'time_decay_days': round(days_elapsed, 2),
                        'portfolio_pnl': round(portfolio_pnl, 2),
                        'positions': position_rows,
                    })

        worst = min(scenarios, key=lambda item: item['portfolio_pnl'])
        best = max(scenarios, key=lambda item: item['portfolio_pnl'])
        return Response({
            'scenario_count': len(scenarios),
            'scenarios': scenarios,
            'worst_tested_scenario': worst,
            'best_tested_scenario': best,
            'method': 'Each leg is repriced with Black–Scholes–Merton under the specified spot, absolute IV and time-decay shocks. P&L is measured against the user-entered current mark premium and scaled by quantity × contract multiplier.',
            'assumptions': 'European exercise, continuous risk-free rate, constant dividend-free model and constant shocked IV for each scenario. At/after expiry, intrinsic value is used.',
            'disclaimer': 'Manual scenario analysis only. This is not a maximum-loss guarantee, broker margin, liquidation estimate, market quote or broker-synced portfolio. Actual fills, volatility skew, spreads, liquidity, early exercise and charges can differ.',
        })


def _paper_signal_payload(signal):
    return {
        'id': signal.id,
        'provider': signal.provider,
        'interval': signal.interval,
        'signal': signal.signal,
        'underlying': signal.underlying,
        'reference_spot': float(signal.reference_spot),
        'latest_spot': float(signal.latest_spot) if signal.latest_spot is not None else None,
        'underlying_change_percent': float(signal.change_percent) if signal.change_percent is not None else None,
        'expiry': signal.expiry,
        'strike': float(signal.strike) if signal.strike is not None else None,
        'instrument_key': signal.instrument_key,
        'entry_premium': float(signal.entry_premium) if signal.entry_premium is not None else None,
        'stop_loss': float(signal.stop_loss) if signal.stop_loss is not None else None,
        'targets': signal.targets,
        'horizon_bars': signal.horizon_bars,
        'observed_bars': signal.observed_bars,
        'outcome': signal.outcome,
        'outcome_basis': 'UNDERLYING_DIRECTION_ONLY',
        'latest_option_bid': float(signal.latest_option_bid) if signal.latest_option_bid is not None else None,
        'premium_return_percent': float(signal.premium_return_percent) if signal.premium_return_percent is not None else None,
        'premium_horizon_observations': signal.premium_horizon_observations,
        'premium_observations': signal.premium_observations,
        'premium_status': signal.premium_status,
        'premium_quote_timestamp': signal.premium_quote_timestamp or None,
        'premium_last_checked_at': signal.premium_last_checked_at,
        'premium_resolved_at': signal.premium_resolved_at,
        'premium_last_error': signal.premium_last_error or None,
        'premium_basis': 'CAPTURED_ENTRY_ASK_VS_LATER_FRESH_EXCHANGE_BID',
        'recommendation': signal.recommendation,
        'created_at': signal.created_at,
        'updated_at': signal.updated_at,
        'resolved_at': signal.resolved_at,
    }


class PaperSignalListCreateView(APIView):
    """Save an authenticated AI recommendation for paper-only outcome tracking."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = PaperSignal.objects.filter(user=request.user)
        outcome = request.query_params.get('outcome', '').upper()
        if outcome:
            if outcome not in dict(PaperSignal.OUTCOMES):
                return Response({'detail': 'Unknown paper-signal outcome.'}, status=status.HTTP_400_BAD_REQUEST)
            rows = rows.filter(outcome=outcome)
        rows = rows[:100]
        counts = {
            key: PaperSignal.objects.filter(user=request.user, outcome=key).count()
            for key, _ in PaperSignal.OUTCOMES
        }
        premium_counts = {
            key: PaperSignal.objects.filter(user=request.user, premium_status=key).count()
            for key in ('PENDING', 'POSITIVE', 'NEGATIVE', 'FLAT', 'UNAVAILABLE')
        }
        return Response({
            'count': len(rows),
            'results': [_paper_signal_payload(item) for item in rows],
            'outcome_counts': counts,
            'premium_counts': premium_counts,
            'scope_note': 'Underlying direction and option-premium mark changes are tracked separately. Premium change compares the captured entry ask with later fresh V3 exchange bid snapshots; it is not a fill, net P&L or realized return.',
        })

    def post(self, request):
        provider_name = str(request.data.get('provider', 'upstox')).lower()
        interval = str(request.data.get('interval', '15min'))
        allowed_intervals = {'1min', '5min', '15min', '30min', '1h', '4h', '1day'}
        try:
            horizon = int(request.data.get('horizon_bars', 8))
        except (TypeError, ValueError):
            return Response({'detail': 'horizon_bars must be an integer.'}, status=status.HTTP_400_BAD_REQUEST)
        if provider_name not in ('upstox', 'yahoo') or interval not in allowed_intervals:
            return Response({'detail': 'Choose a supported provider and candle interval.'}, status=status.HTTP_400_BAD_REQUEST)
        if not 1 <= horizon <= 50:
            return Response({'detail': 'horizon_bars must be between 1 and 50.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            provider = get_provider(provider_name)
            candles = provider.candles('NIFTY 50', interval=interval, outputsize=max(60, horizon + 2))
            if not candles:
                raise MarketDataError('No NIFTY candles are available to record a paper signal.')
            chain = get_option_chain(provider_name, request.data.get('expiry'))
            chain = enrich_option_chain_quotes(chain)
            archive_option_chain(chain)
            recommendation = build_recommendation(candles, chain, provider_name, interval)
        except (MarketDataError, ValueError, RuntimeError) as exc:
            return Response({'detail': str(exc), 'status': 'UNAVAILABLE'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        signal = recommendation.get('signal')
        option = recommendation.get('option') or {}
        if signal not in ('CE', 'PE') or not option.get('instrument_key'):
            return Response({
                'detail': recommendation.get('reason') or 'The AI abstained; no directional paper signal was recorded.',
                'recommendation': recommendation,
                'recorded': False,
            }, status=status.HTTP_409_CONFLICT)

        baseline_time = str(candles[-1].get('time', ''))
        if not baseline_time:
            return Response({'detail': 'Latest provider candle has no timestamp; a paper signal cannot be anchored safely.'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        def decimal_or_none(value):
            return Decimal(str(value)) if value is not None else None

        item = PaperSignal.objects.create(
            user=request.user,
            provider=provider_name,
            interval=interval,
            signal=signal,
            reference_spot=Decimal(str(chain['spot'])),
            expiry=str(option.get('expiry') or chain.get('expiry') or ''),
            strike=decimal_or_none(option.get('strike')),
            instrument_key=str(option.get('instrument_key') or ''),
            entry_premium=decimal_or_none(recommendation.get('entry')),
            stop_loss=decimal_or_none(recommendation.get('stop_loss')),
            targets=recommendation.get('targets') or [],
            horizon_bars=horizon,
            baseline_candle_time=baseline_time,
            last_candle_time=baseline_time,
            premium_horizon_observations=horizon,
            premium_status='PENDING' if option.get('instrument_key') and recommendation.get('entry') else 'UNAVAILABLE',
            recommendation=recommendation,
        )
        return Response({
            'recorded': True,
            'result': _paper_signal_payload(item),
            'detail': 'Paper signal saved. Underlying outcome uses new NIFTY candles; premium outcome uses distinct fresh exchange bid snapshots after the saved entry ask.',
        }, status=status.HTTP_201_CREATED)


class PaperSignalEvaluateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        pending = PaperSignal.objects.filter(user=request.user).filter(Q(outcome='PENDING') | Q(premium_status='PENDING')).order_by('created_at')[:100]
        results = []
        for signal in pending:
            try:
                results.append(evaluate_paper_signal(signal))
            except (MarketDataError, ValueError, TypeError) as exc:
                results.append({'id': signal.id, 'status': 'UNAVAILABLE', 'detail': str(exc)})
        return Response({
            'results': results,
            'count': len(results),
            'detail': 'Only new completed underlying candles and distinct post-signal fresh option quote snapshots are counted. Premium marks are not fills or realized net P&L.',
        })


RISK_PRESET_DECIMAL_FIELDS = {'risk_percent', 'max_daily_loss', 'max_weekly_loss', 'max_exposure'}
RISK_PRESET_INTEGER_FIELDS = {'default_lot_size', 'max_trades_per_day', 'cooldown_minutes'}
RISK_PRESET_BOOLEAN_FIELDS = {'kill_switch_enabled'}
RISK_PRESET_FIELDS = RISK_PRESET_DECIMAL_FIELDS | RISK_PRESET_INTEGER_FIELDS | RISK_PRESET_BOOLEAN_FIELDS


def _validated_risk_preset_settings(raw):
    if not isinstance(raw, dict) or not raw:
        raise ValueError('settings must be a non-empty object.')
    unknown = set(raw) - RISK_PRESET_FIELDS
    if unknown:
        raise ValueError(f'Unsupported risk setting(s): {", ".join(sorted(unknown))}.')
    cleaned = {}
    for field, value in raw.items():
        if field in RISK_PRESET_DECIMAL_FIELDS:
            if value in (None, '') and field != 'risk_percent':
                cleaned[field] = None
                continue
            number = Decimal(str(value))
            if not number.is_finite():
                raise ValueError(f'{field} must be finite.')
            if field == 'risk_percent' and not Decimal('0') < number <= Decimal('100'):
                raise ValueError('risk_percent must be in (0, 100].')
            if field != 'risk_percent' and number < 0:
                raise ValueError(f'{field} cannot be negative.')
            cleaned[field] = str(number)
        elif field in RISK_PRESET_INTEGER_FIELDS:
            if value in (None, '') and field == 'max_trades_per_day':
                cleaned[field] = None
                continue
            if isinstance(value, bool) or str(int(value)) != str(value).strip() and not isinstance(value, int):
                raise ValueError(f'{field} must be a whole number.')
            number = int(value)
            limits = {
                'default_lot_size': (1, 10000000),
                'max_trades_per_day': (1, 1000),
                'cooldown_minutes': (0, 1440),
            }
            low, high = limits[field]
            if not low <= number <= high:
                raise ValueError(f'{field} must be between {low} and {high}.')
            cleaned[field] = number
        else:
            if not isinstance(value, bool):
                raise ValueError(f'{field} must be true or false.')
            cleaned[field] = value
    return cleaned


def _risk_preset_payload(preset):
    return {
        'id': preset.id,
        'name': preset.name,
        'settings': preset.settings,
        'created_at': preset.created_at,
        'updated_at': preset.updated_at,
    }


class RiskPresetListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = RiskPreset.objects.filter(user=request.user)
        return Response({'count': rows.count(), 'results': [_risk_preset_payload(item) for item in rows]})

    def post(self, request):
        name = str(request.data.get('name', '')).strip()
        if not name or len(name) > 48:
            return Response({'detail': 'Preset name is required and must be at most 48 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            settings_payload = _validated_risk_preset_settings(request.data.get('settings'))
            preset = RiskPreset.objects.create(user=request.user, name=name, settings=settings_payload)
        except (ValueError, TypeError, InvalidOperation, OverflowError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except IntegrityError:
            return Response({'detail': 'A preset with this name already exists.'}, status=status.HTTP_409_CONFLICT)
        return Response(_risk_preset_payload(preset), status=status.HTTP_201_CREATED)


class RiskPresetDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, preset_id):
        preset = get_object_or_404(RiskPreset, id=preset_id, user=request.user)
        name = str(request.data.get('name', preset.name)).strip()
        if not name or len(name) > 48:
            return Response({'detail': 'Preset name must be between 1 and 48 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            settings_payload = _validated_risk_preset_settings(request.data['settings']) if 'settings' in request.data else preset.settings
            preset.name = name
            preset.settings = settings_payload
            preset.save(update_fields=['name', 'settings', 'updated_at'])
        except (ValueError, TypeError, InvalidOperation, OverflowError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except IntegrityError:
            return Response({'detail': 'A preset with this name already exists.'}, status=status.HTTP_409_CONFLICT)
        return Response(_risk_preset_payload(preset))

    def delete(self, request, preset_id):
        preset = get_object_or_404(RiskPreset, id=preset_id, user=request.user)
        preset.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class RiskPresetApplyView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, preset_id):
        preset = get_object_or_404(RiskPreset, id=preset_id, user=request.user)
        profile, _ = UserRiskProfile.objects.get_or_create(user=request.user)
        for field, value in preset.settings.items():
            if field in RISK_PRESET_FIELDS:
                if field in RISK_PRESET_DECIMAL_FIELDS:
                    setattr(profile, field, Decimal(value) if value is not None else None)
                else:
                    setattr(profile, field, value)
        profile.save()
        return Response({
            'applied': True,
            'preset': _risk_preset_payload(preset),
            'settings': _risk_profile_payload(profile),
            'context': _user_risk_context(request.user, profile),
            'detail': 'Preset applied to your active risk policy. Existing trades and broker positions are unchanged.',
        })