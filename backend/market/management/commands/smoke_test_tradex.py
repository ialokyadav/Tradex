import math
import os
import uuid

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError

from market.services import MarketDataError, get_provider


def _valid_ohlc_candle(candle):
    """Return whether a provider candle has finite, positive and internally consistent OHLC prices."""
    if not isinstance(candle, dict):
        return False

    prices = {}
    for field in ('open', 'high', 'low', 'close'):
        value = candle.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        value = float(value)
        if not math.isfinite(value) or value <= 0:
            return False
        prices[field] = value

    return (
        prices['high'] >= max(prices['open'], prices['close'], prices['low'])
        and prices['low'] <= min(prices['open'], prices['close'], prices['high'])
    )


class Command(BaseCommand):
    help = (
        'Run a read-only TradeX preflight. Optional --live checks Upstox REST quotes/candles; '
        'configured Redis cache and Channels are checked automatically.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--live', action='store_true', help='Make read-only Upstox requests using UPSTOX_ACCESS_TOKEN.')
        parser.add_argument('--symbol', default='SBIN', help='Equity symbol for the live quote/candle check (default: SBIN).')
        parser.add_argument(
            '--interval',
            choices=['1min', '5min', '15min', '30min', '1h', '4h', '1day'],
            default='15min',
            help='Historical candle interval for the live check.',
        )
        parser.add_argument('--require-redis', action='store_true', help='Fail unless Redis cache and Redis Channels both pass.')
        parser.add_argument('--require-stream', action='store_true', help='Fail unless Upstox token, Redis Channels and stream instrument keys are configured.')

    def handle(self, *args, **options):
        passed = 0
        skipped = 0
        failed = 0

        def report(status, name, detail):
            nonlocal passed, skipped, failed
            if status == 'PASS':
                passed += 1
                style = self.style.SUCCESS
            elif status == 'SKIP':
                skipped += 1
                style = self.style.WARNING
            else:
                failed += 1
                style = self.style.ERROR
            self.stdout.write(style(f'{status}: {name} — {detail}'))

        redis_url = str(getattr(settings, 'REDIS_URL', '') or os.getenv('REDIS_URL', '')).strip()
        cache_backend = str(settings.CACHES.get('default', {}).get('BACKEND', ''))
        channel_backend = str(settings.CHANNEL_LAYERS.get('default', {}).get('BACKEND', ''))

        if not redis_url:
            if options['require_redis']:
                report('FAIL', 'Redis configuration', 'REDIS_URL is not configured.')
            else:
                report('SKIP', 'Redis configuration', 'REDIS_URL is not configured; local LocMem/InMemory mode is active.')
        else:
            if not cache_backend.startswith('django_redis.cache.RedisCache'):
                report('FAIL', 'Redis cache backend', 'REDIS_URL exists, but the default cache backend is not django-redis.')
            else:
                key = f'tradex_smoke_{uuid.uuid4().hex}'
                value = uuid.uuid4().hex
                try:
                    cache.set(key, value, timeout=15)
                    if cache.get(key) != value:
                        raise RuntimeError('cache round-trip did not return the stored value')
                    report('PASS', 'Redis cache', 'Temporary write/read/delete round-trip succeeded.')
                except Exception as exc:
                    report('FAIL', 'Redis cache', f'Cache round-trip failed ({type(exc).__name__}).')
                finally:
                    try:
                        cache.delete(key)
                    except Exception:
                        pass

            if not channel_backend.startswith('channels_redis.core.RedisChannelLayer'):
                report('FAIL', 'Redis Channels backend', 'REDIS_URL exists, but the channel layer is not channels-redis.')
            else:
                try:
                    layer = get_channel_layer()
                    if layer is None:
                        raise RuntimeError('channel layer is not configured')
                    channel = async_to_sync(layer.new_channel)('tradex.smoke.')
                    nonce = uuid.uuid4().hex
                    async_to_sync(layer.send)(channel, {'type': 'tradex.smoke', 'nonce': nonce})
                    message = async_to_sync(layer.receive)(channel)
                    if not message or message.get('nonce') != nonce:
                        raise RuntimeError('channel round-trip returned an unexpected message')
                    report('PASS', 'Redis Channels', 'Temporary channel send/receive round-trip succeeded.')
                except Exception as exc:
                    report('FAIL', 'Redis Channels', f'Channel round-trip failed ({type(exc).__name__}).')

        token_configured = bool(os.getenv('UPSTOX_ACCESS_TOKEN', '').strip())
        stream_keys = list(getattr(settings, 'TRADEX_STREAM_INSTRUMENT_KEYS', []) or [])
        if token_configured and redis_url and stream_keys and channel_backend.startswith('channels_redis.core.RedisChannelLayer'):
            report('PASS', 'Streaming prerequisites', f'Credentials, Redis Channels and {len(stream_keys)} allowlisted instrument key(s) are configured.')
        elif options['require_stream']:
            report('FAIL', 'Streaming prerequisites', 'Set UPSTOX_ACCESS_TOKEN, REDIS_URL, Redis Channels and TRADEX_STREAM_INSTRUMENT_KEYS.')
        else:
            report('SKIP', 'Streaming prerequisites', 'Configure Upstox credentials, Redis and allowlisted instrument keys to run the stream worker.')

        if not options['live']:
            report('SKIP', 'Upstox REST smoke test', 'No broker requests were made. Re-run with --live to test read-only quotes and candles.')
        elif not token_configured:
            report('FAIL', 'Upstox REST smoke test', 'UPSTOX_ACCESS_TOKEN is not configured; no request was sent.')
        else:
            symbol = str(options['symbol']).strip().upper()
            try:
                provider = get_provider('upstox')
            except MarketDataError as exc:
                provider = None
                report('FAIL', 'Upstox provider', str(exc))
            except Exception as exc:
                provider = None
                report('FAIL', 'Upstox provider', f'Provider initialization failed ({type(exc).__name__}).')

            if provider is not None:
                try:
                    instrument_key = provider._instruments().get(symbol)
                    if not instrument_key:
                        raise MarketDataError(f'No Upstox instrument key found for {symbol}.')
                    quotes = provider._quotes([instrument_key])
                    if not isinstance(quotes, dict) or not quotes:
                        raise MarketDataError(f'Upstox returned no quote for {symbol}.')
                    report('PASS', 'Upstox quote', f'Received a provider quote for {symbol}.')
                except MarketDataError as exc:
                    report('FAIL', 'Upstox quote', str(exc))
                except Exception as exc:
                    report('FAIL', 'Upstox quote', f'Quote check failed ({type(exc).__name__}).')

                try:
                    candles = provider.candles(symbol, options['interval'], 10)
                    valid = [candle for candle in candles if _valid_ohlc_candle(candle)]
                    rejected = max(len(candles) - len(valid), 0)
                    if not valid:
                        raise MarketDataError(f'Upstox returned no internally consistent OHLC candles for {symbol}.')
                    detail = f'Received {len(valid)} valid {options["interval"]} OHLC candle(s) for {symbol}.'
                    if rejected:
                        detail += f' Rejected {rejected} malformed candle(s).'
                        report('FAIL', 'Upstox historical candles', detail)
                    else:
                        report('PASS', 'Upstox historical candles', detail)
                except MarketDataError as exc:
                    report('FAIL', 'Upstox historical candles', str(exc))
                except Exception as exc:
                    report('FAIL', 'Upstox historical candles', f'Candle check failed ({type(exc).__name__}).')

        self.stdout.write('')
        self.stdout.write(f'Summary: PASS {passed} · SKIP {skipped} · FAIL {failed}')
        self.stdout.write('Read-only checks only. This command does not start the WebSocket worker or place broker orders.')
        if failed:
            raise CommandError(f'{failed} TradeX smoke check(s) failed.')
