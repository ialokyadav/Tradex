"""Upstox Market Data Feed V3 worker.

The optional SDK supplies the official Protobuf schema. This module publishes
normalized ticks to Django Channels groups; it never synthesizes market values.
"""
import json
import logging
import os
import re
import requests
import time
import uuid
from datetime import datetime, timezone
from hashlib import sha256
from urllib.parse import urlparse

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)
STREAM_STATUS_CACHE_KEY = 'tradex_upstox_market_stream_status'

RECONNECT_BASE_SECONDS = 1
RECONNECT_MAX_SECONDS = 30
STABLE_CONNECTION_SECONDS = 30


def reconnect_delay(attempt):
    """Bounded exponential backoff for successive failed or unstable connections."""
    try:
        number = max(1, int(attempt))
    except (TypeError, ValueError, OverflowError):
        number = 1
    return min(RECONNECT_MAX_SECONDS, RECONNECT_BASE_SECONDS * (2 ** min(number - 1, 10)))


def connection_was_stable(opened_at, closed_at, threshold=STABLE_CONNECTION_SECONDS):
    """Only reset retry history after a connection remained open for the stability window."""
    if opened_at is None or closed_at is None:
        return False
    try:
        duration = float(closed_at) - float(opened_at)
    except (TypeError, ValueError, OverflowError):
        return False
    return duration >= threshold


def market_tick_group_name(instrument_key):
    digest = sha256(str(instrument_key).encode('utf-8')).hexdigest()[:32]
    return 'tradex_market_tick_' + digest


def upstox_websocket_headers(access_token):
    token = str(access_token or '').strip()
    if not token:
        raise ValueError('An Upstox access token is required.')
    return [
        f'Authorization: Bearer {token}',
        'Accept: */*',
    ]


def authorize_upstox_market_feed(access_token, timeout=10):
    """Obtain the one-time V3 WebSocket URI without logging or returning credentials."""
    token = str(access_token or '').strip()
    if not token:
        raise ValueError('An Upstox access token is required.')
    try:
        response = requests.get(
            'https://api.upstox.com/v3/feed/market-data-feed/authorize',
            headers={
                'Authorization': f'Bearer {token}',
                'Accept': 'application/json',
            },
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException:
        raise RuntimeError('Upstox V3 market-feed authorization request failed.') from None
    except ValueError:
        raise RuntimeError('Upstox V3 market-feed authorization returned invalid JSON.') from None

    authorized_uri = ((payload or {}).get('data') or {}).get('authorized_redirect_uri')
    parsed = urlparse(str(authorized_uri or ''))
    if parsed.scheme != 'wss' or not parsed.hostname or not parsed.hostname.lower().endswith('.upstox.com'):
        raise RuntimeError('Upstox V3 authorization did not return a trusted secure WebSocket URI.')
    return authorized_uri


def subscription_message(instrument_keys, mode='full'):
    if mode not in ('ltpc', 'full'):
        raise ValueError('Upstox V3 stream mode must be ltpc or full.')
    return json.dumps({
        'guid': str(uuid.uuid4()),
        'method': 'sub',
        'data': {'mode': mode, 'instrumentKeys': list(instrument_keys)},
    }).encode('utf-8')


def _oneof(message, group_name):
    try:
        return message.WhichOneof(group_name)
    except (AttributeError, ValueError):
        return None


def _optional_number(message, field_name):
    if message is None or not hasattr(message, field_name):
        return None
    try:
        value = getattr(message, field_name)
        return float(value)
    except (TypeError, ValueError):
        return None


def _timestamp_iso(epoch_ms):
    if epoch_ms in (None, 0):
        return None
    try:
        return datetime.fromtimestamp(float(epoch_ms) / 1000, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def decode_upstox_feed(raw_message):
    """Decode one V3 binary Protobuf packet into zero or more normalized ticks."""
    try:
        from upstox_client.feeder.proto import MarketDataFeedV3_pb2
    except ImportError as exc:
        raise RuntimeError(
            'Upstox V3 Protobuf support is not installed. Run pip install -r requirements-streaming.txt.'
        ) from exc

    response = MarketDataFeedV3_pb2.FeedResponse()
    response.ParseFromString(raw_message)
    packet_time = getattr(response, 'currentTs', None)
    packet_time_iso = _timestamp_iso(packet_time)
    ticks = []

    for instrument_key, feed in response.feeds.items():
        selected = _oneof(feed, 'FeedUnion')
        ltpc = None
        full = None
        depth_quotes = []
        greeks = None
        total_volume = None
        open_interest = None
        implied_volatility = None
        ohlc = []

        if selected == 'ltpc':
            ltpc = feed.ltpc
        elif selected == 'fullFeed':
            full_union = _oneof(feed.fullFeed, 'FullFeedUnion')
            if full_union == 'marketFF':
                full = feed.fullFeed.marketFF
                ltpc = full.ltpc
                greeks = full.optionGreeks
                total_volume = getattr(full, 'vtt', None)
                open_interest = getattr(full, 'oi', None)
                implied_volatility = getattr(full, 'iv', None)
                depth_quotes = list(full.marketLevel.bidAskQuote)
                ohlc = list(full.marketOHLC.ohlc)
            elif full_union == 'indexFF':
                full = feed.fullFeed.indexFF
                ltpc = full.ltpc
                ohlc = list(full.marketOHLC.ohlc)
        elif selected == 'firstLevelWithGreeks':
            first = feed.firstLevelWithGreeks
            ltpc = first.ltpc
            greeks = first.optionGreeks
            total_volume = getattr(first, 'vtt', None)
            open_interest = getattr(first, 'oi', None)
            implied_volatility = getattr(first, 'iv', None)
            depth_quotes = [first.firstDepth]

        if ltpc is None:
            continue

        ltt = getattr(ltpc, 'ltt', None)
        payload = {
            'type': 'tick',
            'provider': 'upstox',
            'instrument_key': instrument_key,
            'ltp': _optional_number(ltpc, 'ltp'),
            'close_price': _optional_number(ltpc, 'cp'),
            'last_trade_quantity': getattr(ltpc, 'ltq', None),
            'last_trade_time_ms': ltt,
            'exchange_timestamp': _timestamp_iso(ltt) or packet_time_iso,
            'packet_timestamp': packet_time_iso,
            'received_at': datetime.now(timezone.utc).isoformat(),
            'mode': 'full' if full is not None else 'ltpc',
        }

        if total_volume is not None:
            payload['total_traded_volume'] = total_volume
        if open_interest is not None:
            payload['open_interest'] = open_interest
        if implied_volatility is not None:
            payload['implied_volatility'] = implied_volatility
        if greeks is not None:
            payload['greeks'] = {
                'delta': _optional_number(greeks, 'delta'),
                'gamma': _optional_number(greeks, 'gamma'),
                'theta': _optional_number(greeks, 'theta'),
                'vega': _optional_number(greeks, 'vega'),
            }
        if depth_quotes:
            payload['market_depth'] = [
                {
                    'bid_quantity': getattr(quote, 'bidQ', None),
                    'bid_price': _optional_number(quote, 'bidP'),
                    'ask_quantity': getattr(quote, 'askQ', None),
                    'ask_price': _optional_number(quote, 'askP'),
                }
                for quote in depth_quotes
            ]
        if ohlc:
            payload['ohlc'] = [
                {
                    'interval': item.interval,
                    'open': _optional_number(item, 'open'),
                    'high': _optional_number(item, 'high'),
                    'low': _optional_number(item, 'low'),
                    'close': _optional_number(item, 'close'),
                    'volume': getattr(item, 'vol', None),
                    'timestamp_ms': getattr(item, 'ts', None),
                }
                for item in ohlc
            ]
        ticks.append(payload)

    return ticks


def _set_stream_status(**updates):
    existing = cache.get(STREAM_STATUS_CACHE_KEY) or {}
    existing.update(updates)
    cache.set(STREAM_STATUS_CACHE_KEY, existing, timeout=180)
    return existing


def _broadcast_tick(channel_layer, payload):
    from asgiref.sync import async_to_sync

    async_to_sync(channel_layer.group_send)(
        market_tick_group_name(payload['instrument_key']),
        {'type': 'market.tick', 'payload': payload},
    )


def run_upstox_market_stream(instrument_keys=None, mode='full'):
    """Run a reconnecting upstream V3 socket and fan out ticks through Redis Channels."""
    import websocket
    from channels.layers import get_channel_layer

    from django.core.exceptions import ImproperlyConfigured

    redis_url = getattr(settings, 'REDIS_URL', '') or os.getenv('REDIS_URL', '')
    if not redis_url:
        raise ImproperlyConfigured(
            'REDIS_URL is required for cross-process market streaming. Configure Redis and CHANNEL_LAYERS first.'
        )
    token = os.getenv('UPSTOX_ACCESS_TOKEN', '').strip()
    if not token:
        raise ImproperlyConfigured('UPSTOX_ACCESS_TOKEN is required to start the Upstox streaming worker.')

    allowed = list(getattr(settings, 'TRADEX_STREAM_INSTRUMENT_KEYS', []))
    keys = list(dict.fromkeys(instrument_keys or allowed))
    if not keys:
        raise ImproperlyConfigured('Set TRADEX_STREAM_INSTRUMENT_KEYS in .env or pass --instruments.')
    if set(keys) - set(allowed):
        raise ImproperlyConfigured('Requested stream instruments must also be listed in TRADEX_STREAM_INSTRUMENT_KEYS.')
    limit = 1500 if mode == 'full' else 5000
    if len(keys) > limit:
        raise ImproperlyConfigured(f'Upstox V3 {mode} mode supports at most {limit} instruments in this worker configuration.')
    if mode not in ('ltpc', 'full'):
        raise ValueError('mode must be ltpc or full.')

    channel_layer = get_channel_layer()
    if channel_layer is None:
        raise ImproperlyConfigured('Django Channels layer is not configured.')

    reconnect_attempt = 0
    tick_count = 0
    last_status_write = 0.0
    _set_stream_status(
        status='CONNECTING',
        provider='upstox',
        mode=mode,
        instruments=keys,
        connected_at=None,
        last_tick_at=None,
        tick_count=0,
        reconnect_attempt=0,
        last_error=None,
    )

    while True:
        opened_at = None

        def on_open(ws):
            nonlocal opened_at, reconnect_attempt
            opened_at = time.monotonic()
            request = subscription_message(keys, mode)
            ws.send(request, opcode=websocket.ABNF.OPCODE_BINARY)
            _set_stream_status(
                status='CONNECTED',
                connected_at=datetime.now(timezone.utc).isoformat(),
                reconnect_attempt=reconnect_attempt,
                last_error=None,
            )

        def on_message(ws, message):
            nonlocal tick_count, last_status_write
            if not isinstance(message, (bytes, bytearray)):
                _set_stream_status(last_error='Upstox returned a non-binary V3 feed packet.')
                return
            try:
                ticks = decode_upstox_feed(message)
                for tick in ticks:
                    _broadcast_tick(channel_layer, tick)
                    tick_count += 1
                now = time.monotonic()
                if now - last_status_write >= 3:
                    _set_stream_status(
                        status='CONNECTED',
                        last_tick_at=datetime.now(timezone.utc).isoformat(),
                        tick_count=tick_count,
                        reconnect_attempt=reconnect_attempt,
                        last_error=None,
                    )
                    last_status_write = now
            except Exception as exc:
                logger.exception('Failed to decode or publish Upstox V3 feed packet.')
                _set_stream_status(last_error=f'Feed decode/publish error: {type(exc).__name__}')

        def on_ping(ws, message):
            _set_stream_status(
                status='CONNECTED',
                last_heartbeat_at=datetime.now(timezone.utc).isoformat(),
                reconnect_attempt=reconnect_attempt,
            )

        def on_pong(ws, message):
            _set_stream_status(
                status='CONNECTED',
                last_heartbeat_at=datetime.now(timezone.utc).isoformat(),
                reconnect_attempt=reconnect_attempt,
            )

        def on_error(ws, error):
            logger.warning('Upstox market stream error: %s', type(error).__name__)
            _set_stream_status(status='RECONNECTING', last_error='WebSocket connection error; see local service logs.')

        def on_close(ws, close_status_code, close_msg):
            nonlocal reconnect_attempt
            closed_monotonic = time.monotonic()
            if connection_was_stable(opened_at, closed_monotonic):
                reconnect_attempt = 0
            _set_stream_status(
                status='RECONNECTING',
                closed_at=datetime.now(timezone.utc).isoformat(),
                close_code=close_status_code,
                reconnect_attempt=reconnect_attempt,
                last_error='WebSocket connection closed.' if close_msg else None,
            )

        try:
            authorized_uri = authorize_upstox_market_feed(token)
            app = websocket.WebSocketApp(
                authorized_uri,
                on_open=on_open,
                on_message=on_message,
                on_ping=on_ping,
                on_pong=on_pong,
                on_error=on_error,
                on_close=on_close,
            )
            app.run_forever(ping_interval=20, ping_timeout=10)
        except KeyboardInterrupt:
            _set_stream_status(status='STOPPED', stopped_at=datetime.now(timezone.utc).isoformat())
            raise
        except Exception as exc:
            logger.warning('Upstox market stream reconnecting after %s.', type(exc).__name__)
            _set_stream_status(status='RECONNECTING', last_error=f'{type(exc).__name__}: authorization/socket attempt failed')

        if connection_was_stable(opened_at, time.monotonic()):
            reconnect_attempt = 0
        reconnect_attempt += 1
        delay = reconnect_delay(reconnect_attempt)
        _set_stream_status(status='RECONNECTING', reconnect_attempt=reconnect_attempt, next_retry_seconds=delay)
        time.sleep(delay)