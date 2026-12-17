"""Upstox Market Data Feed V3 worker.

The optional SDK supplies the official Protobuf schema. This module publishes
normalized ticks to Django Channels groups; it never synthesizes market values.
"""
import json
import logging
import os
import queue
import random
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from hashlib import sha256

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)
STREAM_STATUS_CACHE_KEY = 'tradex_upstox_market_stream_status'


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


def reconnect_delay(attempt, maximum=30):
    """Exponential reconnect backoff with bounded jitter."""
    try:
        attempt = max(1, int(attempt))
        maximum = max(1.0, float(maximum))
    except (TypeError, ValueError, OverflowError):
        attempt, maximum = 1, 30.0
    ceiling = min(maximum, float(2 ** min(attempt - 1, 10)))
    return round(random.uniform(max(0.25, ceiling * 0.8), min(maximum, ceiling * 1.2)), 2)


def connection_was_stable(opened_at, closed_at, stable_seconds=60):
    if opened_at is None or closed_at is None:
        return False
    try:
        return max(0.0, float(closed_at) - float(opened_at)) >= max(1.0, float(stable_seconds))
    except (TypeError, ValueError, OverflowError):
        return False




class BoundedTickPublisher:
    """Publish decoded ticks through a bounded queue without silently dropping them."""

    def __init__(self, channel_layer, max_queue_size=2000, enqueue_timeout=0.25, broadcaster=None):
        self.max_queue_size = max(1, min(100000, int(max_queue_size)))
        self.enqueue_timeout = max(0.01, min(5.0, float(enqueue_timeout)))
        self._queue = queue.Queue(maxsize=self.max_queue_size)
        self._publish_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._metrics_lock = threading.Lock()
        self._closed = False
        self._sentinel_sent = False
        self._broadcaster = broadcaster or (lambda payload: _broadcast_tick(channel_layer, payload))
        self._enqueued_count = 0
        self._published_count = 0
        self._publish_error_count = 0
        self._backpressure_count = 0
        self._max_depth = 0
        self._last_error = None
        self._worker = threading.Thread(target=self._run, name='tradex-tick-publisher', daemon=True)
        self._worker.start()

    def publish(self, payload):
        with self._publish_lock:
            with self._state_lock:
                if self._closed:
                    raise RuntimeError('Tick publisher is closed.')
            try:
                self._queue.put(payload, timeout=self.enqueue_timeout)
            except queue.Full:
                with self._metrics_lock:
                    self._backpressure_count += 1
                # Preserve the tick: wait for the bounded queue to free a slot.
                # This deliberately backpressures the upstream WebSocket callback.
                self._queue.put(payload)
            with self._metrics_lock:
                self._enqueued_count += 1
                self._max_depth = max(self._max_depth, self._queue.qsize())

    def _run(self):
        while True:
            payload = self._queue.get()
            try:
                if payload is None:
                    return
                try:
                    self._broadcaster(payload)
                except Exception as exc:
                    with self._metrics_lock:
                        self._publish_error_count += 1
                        self._last_error = f'Channel publish failed: {type(exc).__name__}'
                    logger.exception('Failed to publish Upstox V3 market tick.')
                else:
                    with self._metrics_lock:
                        self._published_count += 1
            finally:
                self._queue.task_done()

    def metrics(self):
        with self._metrics_lock:
            return {
                'publish_queue_depth': self._queue.qsize(),
                'publish_queue_capacity': self.max_queue_size,
                'publish_queue_backpressure_count': self._backpressure_count,
                'publish_queue_max_depth': self._max_depth,
                'publish_queue_enqueued_count': self._enqueued_count,
                'publish_queue_published_count': self._published_count,
                'publish_queue_dropped_count': 0,
                'publish_error_count': self._publish_error_count,
                'publish_queue_last_error': self._last_error,
            }

    def close(self, timeout=5.0):
        with self._publish_lock:
            with self._state_lock:
                self._closed = True
            if not self._sentinel_sent:
                try:
                    self._queue.put(None, timeout=max(0.1, float(timeout)))
                    self._sentinel_sent = True
                except queue.Full:
                    return False
        self._worker.join(timeout=max(0.1, float(timeout)))
        return not self._worker.is_alive()


def run_upstox_stream_smoke(instrument_key, mode='ltpc', timeout_seconds=20):
    """Open a bounded read-only V3 socket, publish the first matching tick, then close."""
    import websocket
    from channels.layers import get_channel_layer
    from django.core.exceptions import ImproperlyConfigured

    timeout_seconds = float(timeout_seconds)
    if not 5 <= timeout_seconds <= 120:
        raise ValueError('WebSocket smoke timeout must be between 5 and 120 seconds.')
    if mode not in ('ltpc', 'full'):
        raise ValueError('mode must be ltpc or full.')

    token = os.getenv('UPSTOX_ACCESS_TOKEN', '').strip()
    if not token:
        raise ImproperlyConfigured('UPSTOX_ACCESS_TOKEN is required for the WebSocket smoke test.')
    redis_url = getattr(settings, 'REDIS_URL', '') or os.getenv('REDIS_URL', '')
    if not redis_url:
        raise ImproperlyConfigured('REDIS_URL is required for the WebSocket smoke test.')
    channel_backend = str(settings.CHANNEL_LAYERS.get('default', {}).get('BACKEND', ''))
    if not channel_backend.startswith('channels_redis.core.RedisChannelLayer'):
        raise ImproperlyConfigured('The WebSocket smoke test requires the Redis Channels backend.')
    allowed = set(getattr(settings, 'TRADEX_STREAM_INSTRUMENT_KEYS', []))
    instrument_key = str(instrument_key or '').strip()
    if not instrument_key or instrument_key not in allowed:
        raise ImproperlyConfigured('The WebSocket smoke instrument must be in TRADEX_STREAM_INSTRUMENT_KEYS.')

    channel_layer = get_channel_layer()
    if channel_layer is None:
        raise ImproperlyConfigured('Django Channels layer is not configured.')

    finished = threading.Event()
    result = {'message_count': 0, 'tick_count': 0, 'error': None}

    def on_open(ws):
        ws.send(subscription_message([instrument_key], mode), opcode=websocket.ABNF.OPCODE_BINARY)

    def on_message(ws, message):
        result['message_count'] += 1
        try:
            if not isinstance(message, (bytes, bytearray)):
                raise ValueError('Upstox returned a non-binary V3 feed packet.')
            ticks = decode_upstox_feed(message)
            for tick in ticks:
                if tick.get('instrument_key') == instrument_key:
                    _broadcast_tick(channel_layer, tick)
                    result['tick_count'] += 1
                    finished.set()
                    ws.close()
                    return
        except Exception as exc:
            result['error'] = f'WebSocket decode/publish failed: {type(exc).__name__}'
            finished.set()
            ws.close()

    def on_error(ws, error):
        message = str(error).replace(token, '[REDACTED]') if token else str(error)
        result['error'] = message[:240]
        finished.set()

    def on_close(ws, close_status_code, close_msg):
        if not result['tick_count'] and not result['error']:
            result['error'] = 'Upstox WebSocket closed before a matching tick arrived.'
        finished.set()

    app = websocket.WebSocketApp(
        'wss://api.upstox.com/v3/feed/market-data-feed',
        header=upstox_websocket_headers(token),
        on_open=on_open,
        on_message=on_message,
        on_error=on_error,
        on_close=on_close,
    )

    def run_socket():
        try:
            app.run_forever(ping_interval=20, ping_timeout=10)
        except Exception as exc:
            result['error'] = f'WebSocket connection failed: {type(exc).__name__}'
            finished.set()

    worker = threading.Thread(target=run_socket, name='tradex-websocket-smoke', daemon=True)
    worker.start()
    if not finished.wait(timeout_seconds):
        result['error'] = f'No matching Upstox tick received within {int(timeout_seconds)} seconds.'
        app.close()
        worker.join(timeout=5)
        raise TimeoutError(result['error'])
    worker.join(timeout=5)
    if worker.is_alive():
        app.close()
        raise TimeoutError('Upstox WebSocket smoke thread did not stop after the first tick.')
    if result['error']:
        raise RuntimeError(result['error'])
    return {
        'provider': 'upstox',
        'instrument_key': instrument_key,
        'mode': mode,
        'message_count': result['message_count'],
        'tick_count': result['tick_count'],
        'published_to_channels': True,
    }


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
    if mode not in ('ltpc', 'full'):
        raise ValueError('mode must be ltpc or full.')
    limit = 1500 if mode == 'full' else 5000
    if len(keys) > limit:
        raise ImproperlyConfigured(f'Upstox V3 {mode} mode supports at most {limit} instruments in this worker configuration.')

    channel_layer = get_channel_layer()
    if channel_layer is None:
        raise ImproperlyConfigured('Django Channels layer is not configured.')
    try:
        publish_queue_size = int(os.getenv('TRADEX_STREAM_PUBLISH_QUEUE_SIZE', '2000'))
    except (TypeError, ValueError):
        publish_queue_size = 2000
    try:
        publish_enqueue_timeout = float(os.getenv('TRADEX_STREAM_PUBLISH_ENQUEUE_TIMEOUT', '0.25'))
    except (TypeError, ValueError):
        publish_enqueue_timeout = 0.25
    publisher = BoundedTickPublisher(
        channel_layer,
        max_queue_size=publish_queue_size,
        enqueue_timeout=publish_enqueue_timeout,
    )

    reconnect_attempt = 0
    tick_count = 0
    message_count = 0
    decode_error_count = 0
    publish_error_count = 0
    empty_packet_count = 0
    connection_count = 0
    last_status_write = 0.0
    last_tick_at = None
    last_message_at = None
    current_error = None
    fatal_error = None
    try:
        stable_seconds = max(10.0, float(os.getenv('TRADEX_STREAM_STABLE_CONNECTION_SECONDS', '60')))
    except (TypeError, ValueError):
        stable_seconds = 60.0
    try:
        maximum_backoff = max(1.0, float(os.getenv('TRADEX_STREAM_MAX_RECONNECT_SECONDS', '30')))
    except (TypeError, ValueError):
        maximum_backoff = 30.0
    worker_started_at = datetime.now(timezone.utc).isoformat()
    worker_instance_id = uuid.uuid4().hex

    _set_stream_status(
        status='CONNECTING',
        provider='upstox',
        mode=mode,
        instruments=keys,
        worker_instance_id=worker_instance_id,
        worker_started_at=worker_started_at,
        connected_at=None,
        last_tick_at=None,
        last_message_at=None,
        last_heartbeat_at=None,
        tick_count=0,
        message_count=0,
        decode_error_count=0,
        empty_packet_count=0,
        **publisher.metrics(),
        connection_count=0,
        reconnect_count=0,
        reconnect_attempt=0,
        next_retry_seconds=None,
        last_connection_duration_seconds=None,
        closed_at=None,
        close_code=None,
        stopped_at=None,
        last_error=None,
    )

    while True:
        opened_at = None
        current_error = None
        fatal_error = None

        def on_open(ws):
            nonlocal opened_at, connection_count, last_tick_at, last_message_at, last_status_write, current_error
            opened_at = time.monotonic()
            connection_count += 1
            last_tick_at = None
            last_message_at = None
            last_status_write = 0.0
            current_error = None
            request = subscription_message(keys, mode)
            ws.send(request, opcode=websocket.ABNF.OPCODE_BINARY)
            _set_stream_status(
                status='CONNECTED',
                connected_at=datetime.now(timezone.utc).isoformat(),
                connection_count=connection_count,
                reconnect_count=max(0, connection_count - 1),
                reconnect_attempt=reconnect_attempt,
                next_retry_seconds=None,
                last_tick_at=None,
                last_message_at=None,
                last_heartbeat_at=None,
                last_connection_duration_seconds=None,
                closed_at=None,
                close_code=None,
                last_error=None,
                **publisher.metrics(),
            )

        def on_message(ws, message):
            nonlocal tick_count, message_count, decode_error_count, publish_error_count
            nonlocal empty_packet_count, last_status_write, last_tick_at, last_message_at, current_error
            message_count += 1
            last_message_at = datetime.now(timezone.utc).isoformat()
            if not isinstance(message, (bytes, bytearray)):
                decode_error_count += 1
                current_error = 'Upstox returned a non-binary V3 feed packet.'
            else:
                try:
                    ticks = decode_upstox_feed(message)
                    if not ticks:
                        empty_packet_count += 1
                    for tick in ticks:
                        publisher.publish(tick)
                    metrics = publisher.metrics()
                    tick_count = metrics['publish_queue_published_count']
                    publish_error_count = metrics['publish_error_count']
                    if publish_error_count:
                        current_error = metrics['publish_queue_last_error']
                    elif metrics['publish_queue_depth'] < metrics['publish_queue_capacity']:
                        current_error = None
                    if tick_count and not last_tick_at:
                        last_tick_at = datetime.now(timezone.utc).isoformat()
                except Exception as exc:
                    decode_error_count += 1
                    current_error = f'Feed decode failed: {type(exc).__name__}'
                    logger.exception('Failed to decode Upstox V3 feed packet.')

            now = time.monotonic()
            if now - last_status_write >= 3 or last_status_write == 0:
                _set_stream_status(
                    status='DEGRADED' if current_error else 'CONNECTED',
                    last_message_at=last_message_at,
                    last_tick_at=last_tick_at,
                    tick_count=tick_count,
                    message_count=message_count,
                    decode_error_count=decode_error_count,
                    empty_packet_count=empty_packet_count,
                    reconnect_attempt=reconnect_attempt,
                    last_error=current_error,
                    **publisher.metrics(),
                )
                last_status_write = now

        def on_ping(ws, message):
            _set_stream_status(
                status='DEGRADED' if current_error else 'CONNECTED',
                last_heartbeat_at=datetime.now(timezone.utc).isoformat(),
                reconnect_attempt=reconnect_attempt,
                last_error=current_error,
                **publisher.metrics(),
            )

        def on_pong(ws, message):
            _set_stream_status(
                status='DEGRADED' if current_error else 'CONNECTED',
                last_heartbeat_at=datetime.now(timezone.utc).isoformat(),
                reconnect_attempt=reconnect_attempt,
                last_error=current_error,
                **publisher.metrics(),
            )

        def on_error(ws, error):
            nonlocal current_error, fatal_error
            message = str(error).replace(token, '[REDACTED]') if token else str(error)
            current_error = message[:240]
            if any(marker in message.lower() for marker in ('401', '403', 'unauthorized', 'forbidden')):
                fatal_error = 'Upstox rejected the WebSocket credentials or permissions. Update UPSTOX_ACCESS_TOKEN and restart the worker.'
                _set_stream_status(status='AUTH_ERROR', last_error=fatal_error)
                logger.error('Upstox WebSocket authentication/permission failure.')
                return
            logger.warning('Upstox market stream error: %s', message)
            _set_stream_status(status='RECONNECTING', last_error=current_error, **publisher.metrics())

        def on_close(ws, close_status_code, close_msg):
            nonlocal current_error
            duration = max(0.0, time.monotonic() - opened_at) if opened_at is not None else None
            if close_msg and not fatal_error:
                current_error = str(close_msg).replace(token, '[REDACTED]')[:240] if token else str(close_msg)[:240]
            _set_stream_status(
                status='AUTH_ERROR' if fatal_error else 'RECONNECTING',
                closed_at=datetime.now(timezone.utc).isoformat(),
                close_code=close_status_code,
                last_connection_duration_seconds=round(duration, 2) if duration is not None else None,
                last_error=fatal_error or current_error,
                **publisher.metrics(),
            )

        app = websocket.WebSocketApp(
            'wss://api.upstox.com/v3/feed/market-data-feed',
            header=upstox_websocket_headers(token),
            on_open=on_open,
            on_message=on_message,
            on_ping=on_ping,
            on_pong=on_pong,
            on_error=on_error,
            on_close=on_close,
        )

        try:
            app.run_forever(ping_interval=20, ping_timeout=10)
        except KeyboardInterrupt:
            publisher.close()
            _set_stream_status(status='STOPPED', stopped_at=datetime.now(timezone.utc).isoformat(), **publisher.metrics())
            raise
        except Exception as exc:
            current_error = f'{type(exc).__name__}: {exc}'.replace(token, '[REDACTED]')[:240]
            logger.error('Upstox market stream loop failed: %s', current_error)
            _set_stream_status(status='RECONNECTING', last_error=current_error, **publisher.metrics())

        if fatal_error:
            publisher.close()
            _set_stream_status(status='AUTH_ERROR', stopped_at=datetime.now(timezone.utc).isoformat(), last_error=fatal_error, **publisher.metrics())
            raise ImproperlyConfigured(fatal_error)

        closed_at = time.monotonic()
        duration = max(0.0, closed_at - opened_at) if opened_at is not None else None
        if connection_was_stable(opened_at, closed_at, stable_seconds):
            reconnect_attempt = 0
        reconnect_attempt += 1
        delay = reconnect_delay(reconnect_attempt, maximum_backoff)
        _set_stream_status(
            status='RECONNECTING',
            reconnect_attempt=reconnect_attempt,
            reconnect_count=max(0, connection_count - 1),
            next_retry_seconds=delay,
            last_connection_duration_seconds=round(duration, 2) if duration is not None else None,
            last_error=current_error,
        )
        try:
            time.sleep(delay)
        except KeyboardInterrupt:
            publisher.close()
            _set_stream_status(status='STOPPED', stopped_at=datetime.now(timezone.utc).isoformat(), **publisher.metrics())
            raise
