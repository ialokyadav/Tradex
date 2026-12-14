from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import status

from market.services import MarketDataError
from .data import get_option_chain, enrich_option_chain_quotes, archive_option_chain
from .scanner import scan_option_chain


class OptionsScannerView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        provider = request.query_params.get('provider', 'upstox').lower()
        try:
            chain = get_option_chain(provider, request.query_params.get('expiry'))
            chain = enrich_option_chain_quotes(chain)
            archive_option_chain(chain)
            result = scan_option_chain(
                chain,
                scan_type=request.query_params.get('scan_type', 'all'),
                min_oi=request.query_params.get('min_oi', 0),
                min_volume=request.query_params.get('min_volume', 0),
                max_spread_percent=request.query_params.get('max_spread_percent', 5),
                max_quote_age_seconds=request.query_params.get('max_quote_age_seconds', 60),
                limit=request.query_params.get('limit', 30),
            )
            return Response(result)
        except MarketDataError as exc:
            return Response({'status': 'UNAVAILABLE', 'source': provider, 'detail': str(exc)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except (TypeError, ValueError, OverflowError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
