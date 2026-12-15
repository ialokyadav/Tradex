import math
import os
import time

from django.core.management.base import BaseCommand, CommandError

from market.services import MarketDataError, get_provider
from market.streaming import authorize_upstox_market_feed, decode_upstox_feed, subscription_message


class Command(BaseCommand):
    help = 'Run an opt-in live Upstox REST and V3 feed smoke test without printing credentials.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--stream-seconds',
            type=int,
            default=0,
            help='Optional live WebSocket probe duration (1-120 seconds); run during market hours to require a decoded NIFTY tick.',
        )

    def handle(self, *args, **options):
        if os.getenv('TRADEX_LIVE_SMOKE') != '1':
            raise CommandError(
                'Live smoke tests are disabled. Set TRADEX_LIVE_SMOKE=1 in your local environment to opt in.'
            )
        stream_seconds = options['stream_seconds']
        if stream_seconds < 0 or stream_seconds > 120:
            raise CommandError('--stream-seconds must be between 0 and 120.')

        token = os.getenv('UPSTOX_ACCESS_TOKEN', '').strip()
        if not token:
            raise CommandError('UPSTOX_ACCESS_TOKEN is not configured in the local environment.')

        try:
            provider = get_provider('upstox')
            instruments = provider._instruments()
            nifty_key = instruments.get('NIFTY 50')
            if not nifty_key:
                raise MarketDataError('NIFTY 50 is missing from the Upstox instrument master.')

            candles = provider.candles('NIFTY 50', interval='15min', outputsize=2)
            if not candles or not candles[-1].get('time'):
                raise MarketDataError('Upstox returned no timestamped NIFTY 50 candles.')

            quotes = provider.full_market_quotes([nifty_key])
            quote = provider._quote_for(quotes, nifty_key)
            last_price = float((quote or {}).get('last_price'))
            if not math.isfinite(last_price) or last_price <= 0:
                raise MarketDataError('Upstox returned no valid NIFTY 50 market quote.')

            overview = provider.overview()
            if not overview.get('stocks'):
                raise MarketDataError('Upstox overview returned no supported equity quotes.')

            authorized_uri = authorize_upstox_market_feed(token)
        except (MarketDataError, ValueError, RuntimeError, TypeError) as exc:
            raise CommandError(f'Upstox live smoke test failed: {exc}') from None

        self.stdout.write(self.style.SUCCESS('REST instrument master: PASS'))
        self.stdout.write(self.style.SUCCESS(f"NIFTY 50 candles: PASS · {candles[-1]['time']}"))
        self.stdout.write(self.style.SUCCESS(f'NIFTY 50 quote: PASS · {last_price:.2f}'))
        self.stdout.write(self.style.SUCCESS(f"Tracked overview: PASS · {len(overview['stocks'])} instruments"))
        self.stdout.write(self.style.SUCCESS('V3 feed authorization: PASS · one-time URI obtained (not displayed)'))

        redis_url = os.getenv('REDIS_URL', '').strip()
        if redis_url:
            try:
                import redis
                client = redis.Redis.from_url(redis_url, socket_connect_timeout=3, socket_timeout=3)
                client.ping()
                client.close()
                self.stdout.write(self.style.SUCCESS('Redis: PASS'))
            except Exception as exc:
                raise CommandError(f'Redis health check failed: {type(exc).__name__}') from None
        else:
            self.stdout.write(self.style.WARNING('Redis: NOT CONFIGURED · cross-process live broadcast worker cannot run.'))

        if stream_seconds:
            try:
                import websocket
                from websocket import ABNF, WebSocketTimeoutException

                socket = websocket.create_connection(authorized_uri, timeout=5)
                try:
                    socket.send(subscription_message([nifty_key], mode='ltpc'), opcode=ABNF.OPCODE_BINARY)
                    socket.settimeout(1)
                    deadline = time.monotonic() + stream_seconds
                    tick_received = False
                    while time.monotonic() < deadline:
                        try:
                            message = socket.recv()
                        except WebSocketTimeoutException:
                            continue
                        if not isinstance(message, (bytes, bytearray)):
                            continue
                        ticks = decode_upstox_feed(message)
                        if any(item.get('instrument_key') == nifty_key and item.get('ltp') is not None for item in ticks):
                            tick_received = True
                            break
                    if not tick_received:
                        raise CommandError(
                            'WebSocket connected but no decoded NIFTY 50 tick arrived. Check market session, subscription entitlement and instrument key.'
                        )
                finally:
                    socket.close()
            except CommandError:
                raise
            except Exception as exc:
                raise CommandError(f'Upstox WebSocket smoke test failed: {type(exc).__name__}') from None
            self.stdout.write(self.style.SUCCESS('V3 WebSocket subscription and decoded NIFTY tick: PASS'))
        else:
            self.stdout.write('V3 WebSocket subscription: SKIPPED · pass --stream-seconds during market hours to test a live tick.')
