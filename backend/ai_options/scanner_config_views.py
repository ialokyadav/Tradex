from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import SavedOptionsScan
from .scanner import scan_option_chain


FILTER_KEYS = {
    'scan_type', 'min_oi', 'min_volume', 'max_spread_percent',
    'max_quote_age_seconds', 'limit', 'max_atm_distance_percent',
    'min_iv', 'max_iv', 'min_volume_oi_ratio', 'min_score',
    'activity_weight', 'oi_change_weight', 'iv_bonus',
    'spread_base_bonus', 'spread_penalty',
}


def _payload(item):
    return {
        'id': item.id,
        'name': item.name,
        'provider': item.provider,
        'expiry': item.expiry,
        'filters': item.filters,
        'created_at': item.created_at,
        'updated_at': item.updated_at,
    }


class SavedOptionsScanListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = SavedOptionsScan.objects.filter(user=request.user)
        return Response([_payload(item) for item in rows])

    def post(self, request):
        name = str(request.data.get('name', '')).strip()
        provider = str(request.data.get('provider', 'upstox')).strip().lower()
        expiry = str(request.data.get('expiry', '')).strip()
        filters = request.data.get('filters') or {}
        if not name or len(name) > 64:
            return Response({'detail': 'Name is required and must be at most 64 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        if provider not in ('upstox', 'yahoo'):
            return Response({'detail': 'Choose Upstox or Yahoo Finance.'}, status=status.HTTP_400_BAD_REQUEST)
        if len(expiry) > 10:
            return Response({'detail': 'Expiry must be at most 10 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(filters, dict) or set(filters) - FILTER_KEYS:
            return Response({'detail': 'Scanner filters must be an object containing only supported filter fields.'}, status=status.HTTP_400_BAD_REQUEST)
        normalized = {
            'scan_type': filters.get('scan_type', 'all'),
            'min_oi': filters.get('min_oi', 0),
            'min_volume': filters.get('min_volume', 0),
            'max_spread_percent': filters.get('max_spread_percent', 5),
            'max_quote_age_seconds': filters.get('max_quote_age_seconds', 60),
            'limit': filters.get('limit', 50),
            'max_atm_distance_percent': filters.get('max_atm_distance_percent', 1.5),
            'min_iv': filters.get('min_iv', 20),
            'max_iv': filters.get('max_iv', 15),
            'min_volume_oi_ratio': filters.get('min_volume_oi_ratio', 0.5),
            'min_score': filters.get('min_score', 0),
            'activity_weight': filters.get('activity_weight', 12),
            'oi_change_weight': filters.get('oi_change_weight', 0.5),
            'iv_bonus': filters.get('iv_bonus', 10),
            'spread_base_bonus': filters.get('spread_base_bonus', 15),
            'spread_penalty': filters.get('spread_penalty', 3),
        }
        try:
            scan_option_chain({'chain': []}, **normalized)
        except (TypeError, ValueError, OverflowError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        item, created = SavedOptionsScan.objects.update_or_create(
            user=request.user,
            name=name,
            defaults={'provider': provider, 'expiry': expiry, 'filters': normalized},
        )
        payload = _payload(item)
        payload['created'] = created
        return Response(payload, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class SavedOptionsScanDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, scan_id):
        deleted, _ = SavedOptionsScan.objects.filter(user=request.user, id=scan_id).delete()
        if not deleted:
            return Response({'detail': 'Saved options scan not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)
