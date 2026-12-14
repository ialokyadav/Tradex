import logging

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings
from rest_framework.authtoken.models import Token

from .streaming import market_tick_group_name

logger = logging.getLogger(__name__)


@database_sync_to_async
def _active_user_for_token(token_key):
    if not token_key or len(token_key) > 64:
        return None
    try:
        token = Token.objects.select_related('user').get(key=token_key)
    except Token.DoesNotExist:
        return None
    return token.user if token.user.is_active else None


class MarketTickConsumer(AsyncJsonWebsocketConsumer):
    """Authenticated, allow-listed fanout of provider ticks. No broker secrets are sent to clients."""

    async def connect(self):
        self.authenticated = False
        self.user_id = None
        self.subscribed_groups = set()
        self.allowed_instruments = set(getattr(settings, 'TRADEX_STREAM_INSTRUMENT_KEYS', []))
        await self.accept()
        await self.send_json({
            'type': 'connection',
            'status': 'AUTH_REQUIRED',
            'detail': 'Send an authenticate action using your TradeX account token.',
        })

    async def receive_json(self, content, **kwargs):
        if not isinstance(content, dict):
            await self.send_json({'type': 'error', 'detail': 'Message must be a JSON object.'})
            return

        action = str(content.get('action', '')).lower()
        if not self.authenticated:
            if action != 'authenticate':
                await self.send_json({'type': 'error', 'detail': 'Authenticate before subscribing to market data.'})
                await self.close(code=4401)
                return
            user = await _active_user_for_token(str(content.get('token', '')).strip())
            if user is None:
                await self.send_json({'type': 'auth', 'status': 'REJECTED', 'detail': 'Invalid or inactive TradeX session.'})
                await self.close(code=4401)
                return
            self.authenticated = True
            self.user_id = user.pk
            await self.send_json({'type': 'auth', 'status': 'AUTHENTICATED'})
            return

        if action == 'authenticate':
            await self.send_json({'type': 'error', 'detail': 'This WebSocket session is already authenticated.'})
            return

        if action in ('subscribe', 'unsubscribe'):
            raw_instruments = content.get('instruments')
            if not isinstance(raw_instruments, list) or not raw_instruments:
                await self.send_json({'type': 'error', 'detail': 'Provide a non-empty instruments array.'})
                return
            instruments = list(dict.fromkeys(str(value).strip() for value in raw_instruments if str(value).strip()))
            if len(instruments) > 50:
                await self.send_json({'type': 'error', 'detail': 'Subscribe to at most 50 instrument keys per browser connection.'})
                return
            denied = [value for value in instruments if value not in self.allowed_instruments]
            if denied:
                await self.send_json({
                    'type': 'error',
                    'detail': 'One or more instrument keys are not enabled in the TradeX stream allowlist.',
                    'unsupported_instruments': denied,
                })
                return

            for instrument_key in instruments:
                group = market_tick_group_name(instrument_key)
                if action == 'subscribe' and group not in self.subscribed_groups:
                    await self.channel_layer.group_add(group, self.channel_name)
                    self.subscribed_groups.add(group)
                elif action == 'unsubscribe' and group in self.subscribed_groups:
                    await self.channel_layer.group_discard(group, self.channel_name)
                    self.subscribed_groups.discard(group)

            await self.send_json({
                'type': 'subscription',
                'action': action,
                'instruments': instruments,
                'status': 'OK',
            })
            return

        await self.send_json({'type': 'error', 'detail': 'Supported actions are subscribe and unsubscribe.'})

    async def market_tick(self, event):
        if self.authenticated:
            await self.send_json(event.get('payload', {}))

    async def disconnect(self, close_code):
        for group in list(getattr(self, 'subscribed_groups', set())):
            await self.channel_layer.group_discard(group, self.channel_name)
        self.subscribed_groups = set()
