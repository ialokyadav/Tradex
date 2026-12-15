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
        options = {
            'scan_type': request.query_params.get('scan_type', 'all'),
            'min_oi': request.query_params.get('min_oi', 0),
            'min_volume': request.query_params.get('min_volume', 0),
            'max_spread_percent': request.query_params.get('max_spread_percent', 5),
            'max_quote_age_seconds': request.query_params.get('max_quote_age_seconds', 60),
            'limit': request.query_params.get('limit', 30),
            'max_atm_distance_percent': request.query_params.get('max_atm_distance_percent', 1.5),
            'min_iv': request.query_params.get('min_iv', 20),
            'max_iv': request.query_params.get('max_iv', 15),
            'min_volume_oi_ratio': request.query_params.get('min_volume_oi_ratio', 0.5),
            'min_score': request.query_params.get('min_score', 0),
            'activity_weight': request.query_params.get('activity_weight', 12),
            'oi_change_weight': request.query_params.get('oi_change_weight', 0.5),
            'iv_bonus': request.query_params.get('iv_bonus', 10),
            'spread_base_bonus': request.query_params.get('spread_base_bonus', 15),
            'spread_penalty': request.query_params.get('spread_penalty', 3),
        }
        try:
            # Validate filters before contacting a provider. Invalid user input
            # must be a 400 even when the selected market-data source is offline.
            scan_option_chain({'chain': []}, **options)
            chain = get_option_chain(provider, request.query_params.get('expiry'))
            chain = enrich_option_chain_quotes(chain)
            archive_option_chain(chain)
            return Response(scan_option_chain(chain, **options))
        except MarketDataError as exc:
            return Response({'status': 'UNAVAILABLE', 'source': provider, 'detail': str(exc)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except (TypeError, ValueError, OverflowError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
