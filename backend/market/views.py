from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from rest_framework import status
from rest_framework.authentication import TokenAuthentication
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .analytics import analyze_market_structure, detect_order_blocks
from .institutional import get_institutional_activity
from .models import JournalEntry, WatchlistItem
from .serializers import JournalEntrySerializer, WatchlistSerializer
from .services import MarketDataError, get_provider

User = get_user_model()

class HealthView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    def get(self, request):
        return Response({'status': 'ok', 'service': 'TradeX API'})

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
            outputsize = int(request.query_params.get('outputsize', '60'))
            candles = get_provider(request.query_params.get('provider')).candles(symbol, interval, outputsize)
        except (MarketDataError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        provider = get_provider(request.query_params.get('provider'))
        return Response({'symbol': symbol.upper(), 'interval': interval, 'source': provider.name, 'candles': candles})

class OrderBlockView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    def get(self, request, symbol):
        try:
            candles = get_provider(request.query_params.get('provider')).candles(symbol, request.query_params.get('interval', '15min'), 100)
        except (MarketDataError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        zones = detect_order_blocks(candles)
        provider = get_provider(request.query_params.get('provider'))
        return Response({'symbol': symbol.upper(), 'source': provider.name, 'method': 'swing break + displacement + opposite-candle heuristic', 'is_educational_heuristic': True, 'disclaimer': 'Candidate price-action zones only; these do not identify institutional orders.', 'zones': zones})


class MarketStructureView(APIView):
    """Return price-action structure candidates for chart overlays."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, symbol):
        interval = request.query_params.get('interval', '15min')
        try:
            candles = get_provider(request.query_params.get('provider')).candles(symbol, interval, 180)
            analysis = analyze_market_structure(candles)
        except (MarketDataError, ValueError) as exc:
            return Response(
                {'detail': str(exc)},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        provider = get_provider(request.query_params.get('provider'))
        return Response({
            'symbol': symbol.upper(),
            'interval': interval,
            'source': provider.name,
            **analysis,
        })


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
