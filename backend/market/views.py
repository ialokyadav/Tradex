from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection
from django.core.cache import cache
from uuid import uuid4
from datetime import datetime
from rest_framework import status
from rest_framework.authentication import TokenAuthentication
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from smc.services import analyze_symbol
from .institutional import get_institutional_activity
from .pulse_derivatives import get_index_derivatives
from .models import JournalEntry, WatchlistItem
from .serializers import JournalEntrySerializer, WatchlistSerializer
from .services import MarketDataError, get_provider

User = get_user_model()

class HealthView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    def get(self, request):
        return Response({'status': 'ok', 'service': 'TradeX API'})

class ReadinessView(APIView):
    """Infrastructure readiness probe; does not call external market-data providers."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        components = {'database': False, 'cache': False}
        try:
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1')
                components['database'] = cursor.fetchone() == (1,)
        except Exception:
            components['database'] = False

        cache_key = f'tradex_readiness_{uuid4().hex}'
        try:
            components['cache'] = cache.add(cache_key, 'ok', timeout=5) and cache.get(cache_key) == 'ok'
        except Exception:
            components['cache'] = False
        finally:
            try:
                cache.delete(cache_key)
            except Exception:
                pass

        ready = all(components.values())
        return Response(
            {'status': 'READY' if ready else 'NOT_READY', 'service': 'TradeX API', 'components': components},
            status=status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE,
        )


class OverviewView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    def get(self, request):
        try:
            provider = get_provider(request.query_params.get('provider'))
        except MarketDataError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        try:
            return Response(provider.overview())
        except (MarketDataError, ValueError) as exc:
            return Response({'source': provider.name, 'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

class StockListView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    def get(self, request):
        try:
            data = get_provider(request.query_params.get('provider')).overview()
        except (MarketDataError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        stocks = data.get('stocks', [])
        side = request.query_params.get('side')
        search = request.query_params.get('q', '').strip().lower()
        if side in {'bullish', 'bearish', 'neutral'}:
            stocks = [s for s in stocks if s.get('side') == side]
        if search:
            stocks = [s for s in stocks if search in s.get('symbol', '').lower() or search in s.get('name', '').lower() or search in s.get('sector', '').lower()]
        return Response({'source': data.get('source'), 'count': len(stocks), 'results': sorted(stocks, key=lambda s: s.get('strength', 0), reverse=True)})

class CandleView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, symbol):
        interval = request.query_params.get('interval', '15min')
        try:
            outputsize = int(request.query_params.get('outputsize', '180'))
            if not 10 <= outputsize <= 500:
                raise ValueError('Candle page size must be between 10 and 500.')
            before = request.query_params.get('before') or None
            adjustment = request.query_params.get('adjustment', 'raw').strip().lower()
            if adjustment not in {'raw', 'adjusted'}:
                raise ValueError('adjustment must be raw or adjusted.')
            provider = get_provider(request.query_params.get('provider'))
            if adjustment == 'adjusted':
                adjusted_result = provider.adjusted_candles(symbol, interval, outputsize, before=before)
                candles = adjusted_result['candles']
                adjustment_policy = adjusted_result['adjustment']
            else:
                candles = provider.candles(symbol, interval, outputsize, before=before)
                adjustment_policy = {
                    'mode': 'RAW_PROVIDER_OHLC',
                    'applied_events': [],
                    'skipped_events': [],
                    'note': 'Provider OHLC is returned without additional corporate-action adjustment.',
                }
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except MarketDataError as exc:
            invalid_cursor = 'cursor' in str(exc).lower()
            return Response(
                {'detail': str(exc)},
                status=status.HTTP_400_BAD_REQUEST if invalid_cursor else status.HTTP_502_BAD_GATEWAY,
            )

        has_more = bool(candles)
        return Response({
            'symbol': symbol.upper(),
            'interval': interval,
            'source': provider.name,
            'candles': candles,
            'page_size': outputsize,
            'requested_before': before,
            'next_before': candles[0]['time'] if has_more else None,
            'has_more': has_more,
            'adjustment_policy': adjustment_policy,
        })

class CorporateActionsView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, symbol):
        from_date = request.query_params.get('from_date') or None
        to_date = request.query_params.get('to_date') or None
        try:
            start = datetime.strptime(from_date, '%Y-%m-%d').date() if from_date else None
            end = datetime.strptime(to_date, '%Y-%m-%d').date() if to_date else None
            if start and end and start > end:
                raise ValueError('from_date must be on or before to_date.')
            provider = get_provider(request.query_params.get('provider'))
            result = provider.corporate_actions(symbol)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except MarketDataError as exc:
            return Response({'detail': str(exc), 'source': request.query_params.get('provider')}, status=status.HTTP_502_BAD_GATEWAY)

        events = result.get('events', [])
        if start:
            events = [event for event in events if event.get('date') and event['date'] >= start.isoformat()]
        if end:
            events = [event for event in events if event.get('date') and event['date'] <= end.isoformat()]
        return Response({
            'symbol': symbol.upper(),
            'source': provider.name,
            'isin': result.get('isin'),
            'count': len(events),
            'events': events,
            'disclaimer': (
                'Corporate-action records are supplied by the selected provider and may be incomplete or revised. '
                'TradeX displays event data only; candle prices are not adjusted by this endpoint.'
            ),
        })


class OrderBlockView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    def get(self, request, symbol):
        try:
            analysis = analyze_symbol(
                symbol,
                request.query_params.get('provider'),
                request.query_params.get('interval', '15min'),
                request.query_params.get('outputsize', 180),
            )
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        return Response({
            'symbol': symbol.upper(),
            'source': analysis['provider'],
            'method': analysis['method'],
            'is_educational_heuristic': True,
            'disclaimer': analysis['disclaimer'],
            'zones': analysis['order_blocks'],
        })


class MarketStructureView(APIView):
    """Return price-action structure candidates for chart overlays."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, symbol):
        interval = request.query_params.get('interval', '15min')
        try:
            analysis = analyze_symbol(
                symbol,
                request.query_params.get('provider'),
                interval,
                request.query_params.get('outputsize', 180),
            )
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response(
                {'detail': str(exc)},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response({**analysis, 'source': analysis['provider']})


class MarketOrderFlowView(APIView):
    """Expose current displayed bid/ask depth as a non-attributed proxy."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, symbol):
        try:
            provider = get_provider(request.query_params.get('provider'))
            if not hasattr(provider, 'order_flow'):
                return Response(
                    {
                        'source': provider.name,
                        'supported': False,
                        'detail': 'Yahoo Finance does not provide exchange order-book depth. Select Upstox for bid/ask levels.',
                    },
                    status=status.HTTP_501_NOT_IMPLEMENTED,
                )
            return Response(provider.order_flow(symbol))
        except (MarketDataError, ValueError) as exc:
            return Response(
                {'detail': str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )


class MarketPulseDerivativesView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        symbol = request.query_params.get('symbol', 'NIFTY')
        expiry = request.query_params.get('expiry') or None
        try:
            provider = get_provider(request.query_params.get('provider'))
            return Response(get_index_derivatives(provider, symbol, expiry))
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except MarketDataError as exc:
            return Response({'detail': str(exc), 'source': request.query_params.get('provider')}, status=status.HTTP_503_SERVICE_UNAVAILABLE)


class InstitutionalActivityView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response(get_institutional_activity())

class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    def post(self, request):
        username = str(request.data.get('username', '')).strip().lower()
        email = str(request.data.get('email', username)).strip().lower()
        password = request.data.get('password', '')
        first_name = str(request.data.get('first_name', '')).strip()[:150]
        if not username or '@' not in email:
            return Response({'detail': 'Enter a valid email address.'}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(password, str) or len(password) < 8:
            return Response({'detail': 'Password must be at least 8 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_password(password, user=User(username=username, email=email))
        except ValidationError as exc:
            return Response({'detail': ' '.join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        if User.objects.filter(username=username).exists():
            return Response({'detail': 'An account with this email already exists.'}, status=status.HTTP_400_BAD_REQUEST)
        user = User.objects.create_user(username=username, email=email, password=password, first_name=first_name)
        token, _ = Token.objects.get_or_create(user=user)
        return Response({'token': token.key, 'username': user.username}, status=status.HTTP_201_CREATED)

class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    def post(self, request):
        username = str(request.data.get('username', '')).strip().lower()
        password = request.data.get('password', '')
        user = authenticate(request, username=username, password=password)
        if user is None:
            return Response({'detail': 'Invalid email or password.'}, status=status.HTTP_400_BAD_REQUEST)
        token, _ = Token.objects.get_or_create(user=user)
        return Response({'token': token.key, 'username': user.username})

class LogoutView(APIView):
    permission_classes = [IsAuthenticated]
    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

class WatchlistView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request):
        items = WatchlistItem.objects.filter(user=request.user)
        return Response(WatchlistSerializer(items, many=True).data)
    def post(self, request):
        symbol = str(request.data.get('symbol', '')).strip().upper()
        if not symbol or len(symbol) > 24:
            return Response({'detail': 'Enter a valid stock symbol.'}, status=status.HTTP_400_BAD_REQUEST)
        item, _ = WatchlistItem.objects.get_or_create(user=request.user, symbol=symbol)
        return Response(WatchlistSerializer(item).data, status=status.HTTP_201_CREATED)
    def delete(self, request):
        symbol = str(request.data.get('symbol') or request.query_params.get('symbol', '')).strip().upper()
        if not symbol:
            return Response({'detail': 'Symbol is required.'}, status=status.HTTP_400_BAD_REQUEST)
        deleted, _ = WatchlistItem.objects.filter(user=request.user, symbol=symbol).delete()
        return Response({'deleted': bool(deleted)})

class JournalView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request):
        entries = JournalEntry.objects.filter(user=request.user)
        return Response(JournalEntrySerializer(entries, many=True).data)
    def post(self, request):
        serializer = JournalEntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(user=request.user)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

class JournalDetailView(APIView):
    permission_classes = [IsAuthenticated]
    def delete(self, request, entry_id):
        deleted, _ = JournalEntry.objects.filter(user=request.user, pk=entry_id).delete()
        if not deleted:
            return Response({'detail': 'Trade entry not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)



class ProviderHealthView(APIView):
    """Probe the selected provider and report the timestamp it actually returned."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        from datetime import datetime, timezone as dt_timezone
        from time import monotonic

        started_at = monotonic()
        provider_name = request.query_params.get('provider')
        interval = request.query_params.get('interval', '15min')
        try:
            provider = get_provider(provider_name)
            candles = provider.candles('NIFTY 50', interval=interval, outputsize=2)
            if not candles:
                raise MarketDataError('Provider returned no NIFTY candles.')
            latest = candles[-1]
            timestamp = latest.get('time')
            age_seconds = None
            if timestamp:
                try:
                    parsed = datetime.fromisoformat(str(timestamp).replace('Z', '+00:00'))
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=dt_timezone.utc)
                    age_seconds = max(0, int((datetime.now(dt_timezone.utc) - parsed.astimezone(dt_timezone.utc)).total_seconds()))
                except (TypeError, ValueError):
                    age_seconds = None
            return Response({
                'status': 'CONNECTED',
                'provider': provider.name,
                'instrument': 'NIFTY 50',
                'interval': interval,
                'checked_at': datetime.now(dt_timezone.utc).isoformat(),
                'request_latency_ms': round((monotonic() - started_at) * 1000, 2),
                'last_candle_at': timestamp,
                'last_candle_age_seconds': age_seconds,
                'capabilities': {
                    'historical_candles': True,
                    'order_book_depth': hasattr(provider, 'order_flow'),
                    'nifty_option_chain': provider.name == 'upstox',
                    'order_execution': False,
                },
                'freshness_note': 'Connection success does not guarantee a real-time quote. Compare the returned candle timestamp with the exchange session and the selected provider entitlement.',
            })
        except (MarketDataError, ValueError) as exc:
            return Response({
                'status': 'UNAVAILABLE',
                'provider': (provider_name or 'configured').lower(),
                'checked_at': datetime.now(dt_timezone.utc).isoformat(),
                'request_latency_ms': round((monotonic() - started_at) * 1000, 2),
                'detail': str(exc),
                'capabilities': {
                    'historical_candles': False,
                    'order_book_depth': False,
                    'nifty_option_chain': False,
                    'order_execution': False,
                },
            }, status=status.HTTP_503_SERVICE_UNAVAILABLE)


class MarketBreadthView(APIView):
    """Compute breadth only from the real, successfully returned tracked-stock universe."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        try:
            data = get_provider(request.query_params.get('provider')).overview()
        except (MarketDataError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        stocks = data.get('stocks', [])
        advancers = sum(1 for item in stocks if float(item.get('change') or 0) > 0.01)
        decliners = sum(1 for item in stocks if float(item.get('change') or 0) < -0.01)
        unchanged = len(stocks) - advancers - decliners
        return Response({
            'source': data.get('source'),
            'updated_at': data.get('updated_at'),
            'universe_size': len(stocks),
            'advancers': advancers,
            'decliners': decliners,
            'unchanged': unchanged,
            'net_advances': advancers - decliners,
            'advance_decline_ratio': round(advancers / decliners, 3) if decliners else None,
            'advance_share_percent': round(advancers / len(stocks) * 100, 2) if stocks else None,
            'scope_note': 'Breadth covers only the stocks successfully returned in TradeX tracked universe; it is not full-NSE market breadth.',
        })


class SectorHeatmapView(APIView):
    """Return comparable sector averages and constituent breadth from provider quotes."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        from statistics import median

        try:
            data = get_provider(request.query_params.get('provider')).overview()
        except (MarketDataError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        grouped = {}
        for stock in data.get('stocks', []):
            grouped.setdefault(stock.get('sector') or 'Unclassified', []).append(stock)
        sectors = []
        for name, members in grouped.items():
            changes = [float(item.get('change') or 0) for item in members]
            sectors.append({
                'sector': name,
                'constituent_count': len(members),
                'average_change_percent': round(sum(changes) / len(changes), 2),
                'median_change_percent': round(median(changes), 2),
                'advancers': sum(1 for value in changes if value > 0.01),
                'decliners': sum(1 for value in changes if value < -0.01),
                'leaders': [
                    {'symbol': item.get('symbol'), 'change': item.get('change')}
                    for item in sorted(members, key=lambda row: float(row.get('change') or 0), reverse=True)[:3]
                ],
                'laggards': [
                    {'symbol': item.get('symbol'), 'change': item.get('change')}
                    for item in sorted(members, key=lambda row: float(row.get('change') or 0))[:3]
                ],
            })
        sectors.sort(key=lambda item: item['average_change_percent'], reverse=True)
        return Response({
            'source': data.get('source'),
            'updated_at': data.get('updated_at'),
            'sectors': sectors,
            'scope_note': 'Sector returns are equally weighted averages of tracked stocks with available provider quotes, not official index returns.',
        })


class MarketInternalsView(APIView):
    """Compute 20-session highs/lows, relative strength and volume breadth."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from django.core.cache import cache
        from django.utils import timezone

        from .internals import summarize_market_internals

        try:
            provider = get_provider(request.query_params.get('provider'))
            overview = provider.overview()
        except (MarketDataError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        available = [
            str(item.get('symbol', '')).strip().upper()
            for item in overview.get('stocks', [])
            if item.get('symbol')
        ]
        requested = request.query_params.get('symbols')
        if requested:
            symbols = list(dict.fromkeys(
                value.strip().upper()
                for value in requested.split(',')
                if value.strip()
            ))
            unknown = [symbol for symbol in symbols if symbol not in available]
            if unknown:
                return Response({
                    'detail': 'Only symbols in the selected provider tracked universe are supported by this endpoint.',
                    'unsupported_symbols': unknown,
                    'available_symbols': available,
                }, status=status.HTTP_400_BAD_REQUEST)
        else:
            symbols = available

        if not symbols:
            return Response({
                'source': provider.name,
                'eligible_symbols': 0,
                'results': [],
                'errors': [],
                'detail': 'The selected provider returned no tracked stock symbols.',
            })

        if len(symbols) > 25:
            return Response({'detail': 'Request at most 25 symbols per market-internals call.'}, status=status.HTTP_400_BAD_REQUEST)

        cache_key = f"tradex_market_internals_v1_{provider.name}_{','.join(sorted(symbols))}"
        cached = cache.get(cache_key)
        if cached is not None:
            return Response({**cached, 'cache_hit': True})

        candles_by_symbol = {}
        errors = []

        def fetch_daily(symbol):
            return symbol, provider.candles(symbol, interval='1day', outputsize=260)

        with ThreadPoolExecutor(max_workers=6) as executor:
            futures = {executor.submit(fetch_daily, symbol): symbol for symbol in symbols}
            for future in as_completed(futures):
                symbol = futures[future]
                try:
                    returned_symbol, candles = future.result()
                    candles_by_symbol[returned_symbol] = candles
                except (MarketDataError, ValueError, TypeError) as exc:
                    errors.append({'symbol': symbol, 'detail': str(exc)})
                except Exception:
                    errors.append({'symbol': symbol, 'detail': 'Provider candle request failed unexpectedly.'})

        try:
            benchmark = provider.candles('NIFTY 50', interval='1day', outputsize=260)
        except (MarketDataError, ValueError, TypeError) as exc:
            benchmark = []
            errors.append({'symbol': 'NIFTY 50', 'detail': str(exc)})

        payload = summarize_market_internals(candles_by_symbol, benchmark)
        payload['source'] = provider.name
        payload['captured_at'] = timezone.now().isoformat()
        payload['requested_symbols'] = symbols
        payload['coverage'] = {
            'requested': len(symbols),
            'received': len(candles_by_symbol),
            'eligible': payload['eligible_symbols'],
            'failed': len([item for item in errors if item['symbol'] != 'NIFTY 50']),
            'benchmark_available': bool(benchmark),
        }
        payload['errors'] = sorted(errors + payload['errors'], key=lambda item: item['symbol'])
        payload['cache_hit'] = False
        cache.set(cache_key, payload, timeout=180)
        return Response(payload)


class MarketCalendarView(APIView):
    """Return only official exchange-calendar years bundled with TradeX."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        from .calendar import market_calendar
        from datetime import date

        raw_year = request.query_params.get('year')
        try:
            year = int(raw_year) if raw_year else date.today().year
        except (TypeError, ValueError):
            return Response({'detail': 'year must be a four-digit calendar year.'}, status=status.HTTP_400_BAD_REQUEST)
        if year < 2000 or year > 2100:
            return Response({'detail': 'year must be between 2000 and 2100.'}, status=status.HTTP_400_BAD_REQUEST)
        payload = market_calendar(year)
        if payload['status'] != 'AVAILABLE':
            return Response(payload, status=status.HTTP_404_NOT_FOUND)
        return Response(payload)


class MarketSessionStatusView(APIView):
    """Estimate NSE session phase from the published calendar and Asia/Kolkata time."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        from .calendar import nse_session_status
        return Response(nse_session_status())


class MarketStreamStatusView(APIView):
    """Expose upstream streaming-worker heartbeat and the server-side subscription allowlist."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        from django.conf import settings
        from django.core.cache import cache
        from .streaming import STREAM_STATUS_CACHE_KEY

        payload = cache.get(STREAM_STATUS_CACHE_KEY) or {}
        from datetime import datetime, timezone

        def age_seconds(value):
            if not value:
                return None
            try:
                parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return max(0, int((datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)).total_seconds()))
            except (TypeError, ValueError):
                return None

        tick_age = age_seconds(payload.get('last_tick_at'))
        heartbeat_age = age_seconds(payload.get('last_heartbeat_at'))
        connection_age = age_seconds(payload.get('connected_at'))
        freshness_ages = [value for value in (tick_age, heartbeat_age, connection_age) if value is not None]
        worker_age = min(freshness_ages) if freshness_ages else None
        worker_status = payload.get('status', 'NOT_RUNNING')
        if worker_status in ('CONNECTED', 'DEGRADED') and (worker_age is None or worker_age > 60):
            worker_status = 'STALE'
        return Response({
            'provider': 'upstox',
            'status': worker_status,
            'mode': payload.get('mode'),
            'instrument_keys': list(getattr(settings, 'TRADEX_STREAM_INSTRUMENT_KEYS', [])),
            'last_tick_at': payload.get('last_tick_at'),
            'last_message_at': payload.get('last_message_at'),
            'last_heartbeat_at': payload.get('last_heartbeat_at'),
            'last_tick_age_seconds': tick_age,
            'last_heartbeat_age_seconds': heartbeat_age,
            'worker_age_seconds': worker_age,
            'stale_after_seconds': 60,
            'tick_count': payload.get('tick_count', 0),
            'message_count': payload.get('message_count', 0),
            'decode_error_count': payload.get('decode_error_count', 0),
            'publish_error_count': payload.get('publish_error_count', 0),
            'empty_packet_count': payload.get('empty_packet_count', 0),
            'connection_count': payload.get('connection_count', 0),
            'reconnect_count': payload.get('reconnect_count', 0),
            'reconnect_attempt': payload.get('reconnect_attempt', 0),
            'next_retry_seconds': payload.get('next_retry_seconds'),
            'last_connection_duration_seconds': payload.get('last_connection_duration_seconds'),
            'last_error': payload.get('last_error'),
            'worker_detail': payload,
            'execution': 'DISABLED_READ_ONLY_FEED',
            'note': 'Status uses the worker heartbeat/tick timestamps. A connected socket may have no new ticks outside active trading; stale heartbeats are reported separately.',
        })
