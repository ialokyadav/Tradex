import math
import os
import re
import warnings
from decimal import Decimal, InvalidOperation

from PIL import Image
from django.http import FileResponse
from django.db.models import Q
from django.utils import timezone
from django.utils.text import get_valid_filename
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from market.services import MarketDataError
from .models import SMCReview, SMCReviewEvidence, SavedSMCScan
from .services import ALLOWED_INTERVALS, analyze_multi_timeframe, analyze_symbol, backtest_symbol, walk_forward_backtest_symbol, rolling_walk_forward_backtest_symbol, scan_market
from .reviews import evaluate_smc_review


class SMCAnalyzeView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, symbol):
        try:
            payload = analyze_symbol(
                symbol,
                request.query_params.get("provider"),
                request.query_params.get("interval", "15min"),
                request.query_params.get("outputsize", 240),
            )
            return Response(payload)
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


class SMCScanView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        try:
            filters = {
                "bias": request.query_params.get("bias", "any"),
                "min_score": request.query_params.get("min_score", 0),
                "min_relative_volume": request.query_params.get("min_relative_volume"),
                "require_fresh_ob": request.query_params.get("require_fresh_ob", "").lower() in ("1", "true", "yes"),
            }
            weights = {
                "structure": request.query_params.get("weight_structure", 35),
                "momentum": request.query_params.get("weight_momentum", 25),
                "volume": request.query_params.get("weight_volume", 20),
                "indicator_alignment": request.query_params.get("weight_indicator_alignment", 20),
            }
            payload = scan_market(
                request.query_params.get("provider"),
                request.query_params.get("interval", "15min"),
                request.query_params.get("symbols"),
                request.query_params.get("limit", 40),
                filters=filters,
                weights=weights,
            )
            return Response(payload)
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


class SMCBacktestView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, symbol):
        try:
            reward_risk = float(request.query_params.get("reward_risk", 2.0))
            max_hold = int(request.query_params.get("max_hold", 30))
            spread_bps = float(request.query_params.get("spread_bps", 0))
            slippage_bps = float(request.query_params.get("slippage_bps", 0))
            fee_per_unit = float(request.query_params.get("fee_per_unit_round_trip", 0))
            risk_budget_raw = request.query_params.get("risk_budget")
            risk_budget = float(risk_budget_raw) if risk_budget_raw not in (None, "") else None
            point_value = float(request.query_params.get("point_value", 1))
            quantity_step = int(request.query_params.get("quantity_step", 1))
            if request.query_params.get("rolling_walk_forward", "").lower() in ("1", "true", "yes"):
                initial_train_fraction = float(request.query_params.get("initial_train_fraction", 0.5))
                folds = int(request.query_params.get("folds", 3))
                payload = rolling_walk_forward_backtest_symbol(
                    symbol,
                    request.query_params.get("provider"),
                    request.query_params.get("interval", "15min"),
                    request.query_params.get("outputsize", 300),
                    initial_train_fraction,
                    folds,
                    reward_risk,
                    max_hold,
                    spread_bps,
                    slippage_bps,
                    fee_per_unit,
                    risk_budget,
                    point_value,
                    quantity_step,
                )
                return Response(payload)
            if request.query_params.get("walk_forward", "").lower() in ("1", "true", "yes"):
                train_fraction = float(request.query_params.get("train_fraction", 0.7))
                payload = walk_forward_backtest_symbol(
                    symbol,
                    request.query_params.get("provider"),
                    request.query_params.get("interval", "15min"),
                    request.query_params.get("outputsize", 300),
                    train_fraction,
                    reward_risk,
                    max_hold,
                    spread_bps,
                    slippage_bps,
                    fee_per_unit,
                    risk_budget,
                    point_value,
                    quantity_step,
                )
                return Response(payload)
            payload = backtest_symbol(
                symbol,
                request.query_params.get("provider"),
                request.query_params.get("interval", "15min"),
                request.query_params.get("outputsize", 300),
                reward_risk,
                max_hold,
                spread_bps,
                slippage_bps,
                fee_per_unit,
                risk_budget,
                point_value,
                quantity_step,
            )
            return Response(payload)
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


class SMCMultiTimeframeView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, symbol):
        intervals = request.query_params.get("intervals", "5min,15min,1h,4h").split(",")
        try:
            payload = analyze_multi_timeframe(
                symbol,
                request.query_params.get("provider"),
                intervals,
                request.query_params.get("outputsize", 180),
            )
            return Response(payload)
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


def _normalize_review_annotations(raw):
    if not isinstance(raw, list) or len(raw) > 20:
        raise ValueError('Provide up to 20 structured price annotations.')
    allowed_kinds = {'ENTRY', 'INVALIDATION', 'SUPPORT', 'RESISTANCE', 'TARGET', 'NOTE'}
    result = []
    for index, annotation in enumerate(raw, start=1):
        if not isinstance(annotation, dict):
            raise ValueError(f'Annotation {index} must be an object.')
        kind = str(annotation.get('kind', '')).strip().upper()
        if kind not in allowed_kinds:
            raise ValueError(f'Annotation {index} kind must be one of: {", ".join(sorted(allowed_kinds))}.')
        try:
            price = float(annotation.get('price'))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f'Annotation {index} requires a positive finite price.') from exc
        if not math.isfinite(price) or price <= 0:
            raise ValueError(f'Annotation {index} requires a positive finite price.')
        label = str(annotation.get('label', kind.title())).strip()
        note = str(annotation.get('note', '')).strip()
        if not label or len(label) > 32 or len(note) > 120:
            raise ValueError(f'Annotation {index} label must be 1–32 characters and note at most 120.')
        result.append({
            'kind': kind,
            'price': round(price, 4),
            'label': label,
            'note': note,
        })
    return result


def _smc_review_payload(item):
    return {
        'id': item.id,
        'symbol': item.symbol,
        'provider': item.provider,
        'interval': item.interval,
        'bias': item.bias,
        'setup_score': float(item.setup_score) if item.setup_score is not None else None,
        'reference_price': float(item.reference_price) if item.reference_price is not None else None,
        'support': float(item.support) if item.support is not None else None,
        'resistance': float(item.resistance) if item.resistance is not None else None,
        'event_snapshot': item.event_snapshot,
        'annotations': item.annotations,
        'evidence': [
            {
                'id': evidence.id,
                'original_name': evidence.original_name,
                'content_type': evidence.content_type,
                'size_bytes': evidence.size_bytes,
                'caption': evidence.caption,
                'uploaded_at': evidence.uploaded_at,
            }
            for evidence in item.evidence.all()
        ],
        'thesis': item.thesis,
        'invalidation_condition': item.invalidation_condition,
        'tags': item.tags,
        'status': item.status,
        'outcome': item.outcome,
        'review_note': item.review_note,
        'tracking_horizon_bars': item.tracking_horizon_bars,
        'observed_bars': item.observed_bars,
        'baseline_candle_time': item.baseline_candle_time,
        'last_candle_time': item.last_candle_time,
        'latest_price': float(item.latest_price) if item.latest_price is not None else None,
        'price_change_percent': float(item.price_change_percent) if item.price_change_percent is not None else None,
        'market_followthrough': item.market_followthrough,
        'tracking_last_error': item.tracking_last_error or None,
        'tracking_completed_at': item.tracking_completed_at,
        'captured_at': item.captured_at,
        'reviewed_at': item.reviewed_at,
        'created_at': item.created_at,
        'updated_at': item.updated_at,
    }


class SMCReviewJournalView(APIView):
    """Personal review journal; snapshots come from the selected provider, not client-supplied prices."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = SMCReview.objects.filter(user=request.user).prefetch_related('evidence')
        symbol = str(request.query_params.get('symbol', '')).strip().upper()
        status_filter = str(request.query_params.get('status', '')).strip().upper()
        outcome_filter = str(request.query_params.get('outcome', '')).strip().upper()
        if symbol:
            rows = rows.filter(symbol=symbol)
        if status_filter:
            if status_filter not in dict(SMCReview.STATUSES):
                return Response({'detail': 'Unknown review status.'}, status=status.HTTP_400_BAD_REQUEST)
            rows = rows.filter(status=status_filter)
        if outcome_filter:
            if outcome_filter not in dict(SMCReview.OUTCOMES):
                return Response({'detail': 'Unknown review outcome.'}, status=status.HTTP_400_BAD_REQUEST)
            rows = rows.filter(outcome=outcome_filter)
        try:
            limit = int(request.query_params.get('limit', 100))
        except (TypeError, ValueError):
            return Response({'detail': 'limit must be a whole number.'}, status=status.HTTP_400_BAD_REQUEST)
        limit = min(max(limit, 1), 200)
        records = list(rows[:limit])
        summary = {
            'total': SMCReview.objects.filter(user=request.user).count(),
            'open': SMCReview.objects.filter(user=request.user, status='OPEN').count(),
            'reviewed': SMCReview.objects.filter(user=request.user, status='REVIEWED').count(),
            'archived': SMCReview.objects.filter(user=request.user, status='ARCHIVED').count(),
            'pending_outcome': SMCReview.objects.filter(user=request.user, outcome='PENDING').count(),
            'pending_followthrough': SMCReview.objects.filter(user=request.user, market_followthrough='PENDING').count(),
            'favourable_followthrough': SMCReview.objects.filter(user=request.user, market_followthrough='FAVOURABLE').count(),
            'adverse_followthrough': SMCReview.objects.filter(user=request.user, market_followthrough='ADVERSE').count(),
        }
        return Response({
            'count': len(records),
            'results': [_smc_review_payload(item) for item in records],
            'summary': summary,
            'scope_note': 'The stored event snapshot is an analytical context captured from the selected provider at save time. It is not a trade fill, proof of an order block or realized P&L.',
        })

    def post(self, request):
        symbol = str(request.data.get('symbol', '')).strip().upper()
        provider = str(request.data.get('provider', 'upstox')).strip().lower()
        interval = str(request.data.get('interval', '15min')).strip()
        thesis = str(request.data.get('thesis', '')).strip()
        invalidation = str(request.data.get('invalidation_condition', '')).strip()
        tags = request.data.get('tags') or []
        raw_annotations = request.data.get('annotations') or []
        try:
            annotations = _normalize_review_annotations(raw_annotations)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        try:
            tracking_horizon = int(request.data.get('tracking_horizon_bars', 8))
        except (TypeError, ValueError):
            return Response({'detail': 'tracking_horizon_bars must be a whole number.'}, status=status.HTTP_400_BAD_REQUEST)

        if not 1 <= tracking_horizon <= 50:
            return Response({'detail': 'tracking_horizon_bars must be between 1 and 50.'}, status=status.HTTP_400_BAD_REQUEST)
        if not re.fullmatch(r'[A-Z0-9&._ -]{1,24}', symbol):
            return Response({'detail': 'Enter a valid market symbol (1–24 letters, digits or . _ & - characters).'}, status=status.HTTP_400_BAD_REQUEST)
        if provider not in ('upstox', 'yahoo') or interval not in ALLOWED_INTERVALS:
            return Response({'detail': 'Choose a supported provider and timeframe.'}, status=status.HTTP_400_BAD_REQUEST)
        if len(thesis) > 5000 or len(invalidation) > 2000:
            return Response({'detail': 'Thesis is limited to 5,000 characters and invalidation condition to 2,000.'}, status=status.HTTP_400_BAD_REQUEST)
        if isinstance(tags, str):
            tags = [item.strip() for item in tags.split(',') if item.strip()]
        if not isinstance(tags, list) or len(tags) > 10 or any(not isinstance(tag, str) or len(tag.strip()) > 32 for tag in tags):
            return Response({'detail': 'Provide up to ten text tags, each at most 32 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        tags = list(dict.fromkeys(tag.strip() for tag in tags if tag.strip()))

        try:
            analysis = analyze_symbol(symbol, provider, interval, 240)
        except (MarketDataError, ValueError, TypeError) as exc:
            return Response({'detail': str(exc), 'status': 'DATA_UNAVAILABLE'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        summary = analysis.get('summary') or {}
        candles = analysis.get('candles') or []
        baseline_candle_time = str((candles[-1] or {}).get('time') or (candles[-1] or {}).get('timestamp') or '')
        if not baseline_candle_time:
            return Response({'detail': 'Latest provider candle has no usable timestamp; this review cannot be anchored safely.'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        bias = str(summary.get('bias') or 'unknown')[:12]
        events = {
            'order_blocks': [
                {key: zone.get(key) for key in ('side', 'low', 'high', 'status', 'index', 'break_index')}
                for zone in (analysis.get('order_blocks') or [])[-5:]
            ],
            'structure_breaks': [
                {key: event.get(key) for key in ('type', 'side', 'level', 'index')}
                for event in (analysis.get('structure_breaks') or [])[-5:]
            ],
            'fair_value_gaps': [
                {key: gap.get(key) for key in ('side', 'low', 'high', 'status', 'index')}
                for gap in (analysis.get('fair_value_gaps') or [])[-5:]
            ],
            'liquidity_sweeps': [
                {key: event.get(key) for key in ('side', 'level', 'index')}
                for event in (analysis.get('liquidity_sweeps') or [])[-5:]
            ],
            'liquidity_pools': [
                {key: pool.get(key) for key in ('type', 'side', 'level', 'touches', 'status')}
                for pool in (analysis.get('liquidity_pools') or [])[-5:]
            ],
        }

        score = summary.get('setup_score')
        try:
            score = Decimal(str(score)) if score is not None else None
            if score is not None and (not score.is_finite() or score < 0 or score > 100):
                score = None
        except (InvalidOperation, TypeError, ValueError):
            score = None

        def decimal_or_none(value):
            try:
                number = Decimal(str(value))
                return number if number.is_finite() else None
            except (InvalidOperation, TypeError, ValueError):
                return None

        item = SMCReview.objects.create(
            user=request.user,
            symbol=symbol,
            provider=provider,
            interval=interval,
            bias=bias,
            setup_score=score,
            reference_price=decimal_or_none(summary.get('last_price')),
            support=decimal_or_none(summary.get('support')),
            resistance=decimal_or_none(summary.get('resistance')),
            event_snapshot={
                'captured_at': timezone.now().isoformat(),
                'provider': provider,
                'interval': interval,
                'candle_count': analysis.get('candle_count'),
                'summary': {
                    key: summary.get(key)
                    for key in ('trend', 'bias', 'setup_score', 'last_price', 'support', 'resistance', 'relative_volume', 'valid_candles')
                },
                **events,
                'method': analysis.get('method'),
            },
            annotations=annotations,
            thesis=thesis,
            invalidation_condition=invalidation,
            tags=tags,
            tracking_horizon_bars=tracking_horizon,
            baseline_candle_time=baseline_candle_time,
            last_candle_time=baseline_candle_time,
            market_followthrough='PENDING' if bias in ('bullish', 'bearish') else 'NOT_DIRECTIONAL',
            tracking_completed_at=timezone.now() if bias not in ('bullish', 'bearish') else None,
            captured_at=timezone.now(),
        )
        return Response(_smc_review_payload(item), status=status.HTTP_201_CREATED)


class SMCReviewJournalEvaluateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        pending = SMCReview.objects.filter(
            user=request.user,
            market_followthrough='PENDING',
        ).order_by('created_at')[:100]
        results = []
        for review in pending:
            try:
                results.append(evaluate_smc_review(review))
            except (MarketDataError, ValueError, TypeError) as exc:
                review.tracking_last_error = str(exc)[:255]
                review.save(update_fields=['tracking_last_error', 'updated_at'])
                results.append({
                    'id': review.id,
                    'market_followthrough': review.market_followthrough,
                    'updated': False,
                    'detail': str(exc),
                })
        return Response({
            'results': results,
            'count': len(results),
            'detail': 'Only new completed provider-returned candles after each saved review timestamp are counted. This is underlying price-path context, not realized trade P&L.',
        })


MAX_SMC_EVIDENCE_BYTES = 5 * 1024 * 1024
MAX_SMC_IMAGE_DIMENSION = 8000
MAX_SMC_IMAGE_PIXELS = 32_000_000


def _smc_evidence_payload(item):
    return {
        'id': item.id,
        'original_name': item.original_name,
        'content_type': item.content_type,
        'size_bytes': item.size_bytes,
        'caption': item.caption,
        'uploaded_at': item.uploaded_at,
    }


def _validate_smc_evidence(uploaded_file):
    if uploaded_file.size <= 0 or uploaded_file.size > MAX_SMC_EVIDENCE_BYTES:
        raise ValueError('Screenshot must be larger than 0 bytes and at most 5 MB.')

    header = uploaded_file.read(12)
    uploaded_file.seek(0)
    if header.startswith(b'\x89PNG\r\n\x1a\n'):
        allowed_format, content_type, extension = 'PNG', 'image/png', '.png'
    elif header.startswith(b'\xff\xd8\xff'):
        allowed_format, content_type, extension = 'JPEG', 'image/jpeg', '.jpg'
    elif len(header) >= 12 and header[:4] == b'RIFF' and header[8:12] == b'WEBP':
        allowed_format, content_type, extension = 'WEBP', 'image/webp', '.webp'
    else:
        raise ValueError('Only PNG, JPEG and WebP screenshots are supported.')

    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(uploaded_file) as image:
                if image.format != allowed_format:
                    raise ValueError('Screenshot extension/content does not match a supported image format.')
                width, height = image.size
                if (
                    width <= 0 or height <= 0
                    or width > MAX_SMC_IMAGE_DIMENSION
                    or height > MAX_SMC_IMAGE_DIMENSION
                    or width * height > MAX_SMC_IMAGE_PIXELS
                ):
                    raise ValueError('Screenshot dimensions exceed the 8,000 px / 32 MP safety limit.')
                image.verify()
    except (Image.UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning, OSError) as exc:
        raise ValueError('Uploaded file is not a valid supported image.') from exc
    finally:
        uploaded_file.seek(0)

    safe_name = get_valid_filename(os.path.basename(str(uploaded_file.name or 'screenshot')))
    if not safe_name:
        safe_name = 'screenshot'
    return content_type, extension, safe_name[:255]


class SMCReviewEvidenceListUploadView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request, review_id):
        review = SMCReview.objects.filter(user=request.user, id=review_id).first()
        if review is None:
            return Response({'detail': 'SMC review not found.'}, status=status.HTTP_404_NOT_FOUND)
        rows = review.evidence.all()
        return Response({
            'count': rows.count(),
            'results': [_smc_evidence_payload(item) for item in rows],
            'max_file_size_bytes': MAX_SMC_EVIDENCE_BYTES,
            'supported_formats': ['image/png', 'image/jpeg', 'image/webp'],
        })

    def post(self, request, review_id):
        review = SMCReview.objects.filter(user=request.user, id=review_id).first()
        if review is None:
            return Response({'detail': 'SMC review not found.'}, status=status.HTTP_404_NOT_FOUND)
        uploaded_file = request.FILES.get('file')
        if uploaded_file is None:
            return Response({'detail': 'Attach one screenshot image using the file field.'}, status=status.HTTP_400_BAD_REQUEST)
        caption = str(request.data.get('caption', '')).strip()
        if len(caption) > 240:
            return Response({'detail': 'Screenshot caption is limited to 240 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        if review.evidence.count() >= 5:
            return Response({'detail': 'A review can contain at most five screenshot attachments.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            content_type, extension, safe_name = _validate_smc_evidence(uploaded_file)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        upload_name = os.path.splitext(safe_name)[0] + extension
        item = SMCReviewEvidence.objects.create(
            review=review,
            file=uploaded_file,
            original_name=upload_name,
            content_type=content_type,
            size_bytes=uploaded_file.size,
            caption=caption,
        )
        return Response(_smc_evidence_payload(item), status=status.HTTP_201_CREATED)


class SMCReviewEvidenceDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, evidence_id):
        item = SMCReviewEvidence.objects.filter(
            id=evidence_id,
            review__user=request.user,
        ).first()
        if item is None:
            return Response({'detail': 'Review evidence not found.'}, status=status.HTTP_404_NOT_FOUND)
        response = FileResponse(
            item.file.open('rb'),
            as_attachment=True,
            filename=item.original_name,
            content_type=item.content_type,
        )
        response['Cache-Control'] = 'private, no-store'
        response['X-Content-Type-Options'] = 'nosniff'
        return response

    def delete(self, request, evidence_id):
        item = SMCReviewEvidence.objects.filter(
            id=evidence_id,
            review__user=request.user,
        ).first()
        if item is None:
            return Response({'detail': 'Review evidence not found.'}, status=status.HTTP_404_NOT_FOUND)
        item.file.delete(save=False)
        item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class SMCReviewJournalDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, review_id):
        item = SMCReview.objects.filter(user=request.user, id=review_id).first()
        if item is None:
            return Response({'detail': 'SMC review not found.'}, status=status.HTTP_404_NOT_FOUND)

        allowed = {'status', 'outcome', 'review_note', 'thesis', 'invalidation_condition', 'tags', 'annotations'}
        unknown = set(request.data.keys()) - allowed
        if unknown:
            return Response({'detail': f'Unsupported review field(s): {", ".join(sorted(unknown))}.'}, status=status.HTTP_400_BAD_REQUEST)

        if 'status' in request.data:
            value = str(request.data['status']).upper()
            if value not in dict(SMCReview.STATUSES):
                return Response({'detail': 'Unknown review status.'}, status=status.HTTP_400_BAD_REQUEST)
            item.status = value
        if 'outcome' in request.data:
            value = str(request.data['outcome']).upper()
            if value not in dict(SMCReview.OUTCOMES):
                return Response({'detail': 'Unknown review outcome.'}, status=status.HTTP_400_BAD_REQUEST)
            item.outcome = value

        for field, maximum in (
            ('review_note', 5000),
            ('thesis', 5000),
            ('invalidation_condition', 2000),
        ):
            if field in request.data:
                value = str(request.data[field]).strip()
                if len(value) > maximum:
                    return Response({'detail': f'{field} exceeds the {maximum}-character limit.'}, status=status.HTTP_400_BAD_REQUEST)
                setattr(item, field, value)

        if 'annotations' in request.data:
            try:
                item.annotations = _normalize_review_annotations(request.data['annotations'])
            except ValueError as exc:
                return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        if 'tags' in request.data:
            tags = request.data['tags']
            if isinstance(tags, str):
                tags = [value.strip() for value in tags.split(',') if value.strip()]
            if not isinstance(tags, list) or len(tags) > 10 or any(not isinstance(tag, str) or len(tag.strip()) > 32 for tag in tags):
                return Response({'detail': 'Provide up to ten text tags, each at most 32 characters.'}, status=status.HTTP_400_BAD_REQUEST)
            item.tags = list(dict.fromkeys(tag.strip() for tag in tags if tag.strip()))

        if item.outcome != 'PENDING' or item.status == 'REVIEWED':
            item.reviewed_at = item.reviewed_at or timezone.now()
        elif item.status == 'OPEN':
            item.reviewed_at = None

        item.save()
        return Response(_smc_review_payload(item))

    def delete(self, request, review_id):
        deleted, _ = SMCReview.objects.filter(user=request.user, id=review_id).delete()
        if not deleted:
            return Response({'detail': 'SMC review not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SavedSMCScanListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        scans = SavedSMCScan.objects.filter(user=request.user)
        return Response([{
            'id': scan.id,
            'name': scan.name,
            'provider': scan.provider,
            'interval': scan.interval,
            'symbols': scan.symbols,
            'filters': scan.filters,
            'weights': scan.weights,
            'updated_at': scan.updated_at,
        } for scan in scans])

    def post(self, request):
        data = request.data
        name = str(data.get('name', '')).strip()
        provider = str(data.get('provider', '')).lower()
        interval = str(data.get('interval', '15min'))
        symbols = data.get('symbols') or []
        filters = data.get('filters') or {}
        weights = data.get('weights') or {}
        if not name or len(name) > 80:
            return Response({'detail': 'Scan name is required and must be at most 80 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        if provider not in ('upstox', 'yahoo') or interval not in ALLOWED_INTERVALS:
            return Response({'detail': 'Choose a supported provider and timeframe.'}, status=status.HTTP_400_BAD_REQUEST)
        if isinstance(symbols, str):
            symbols = [value.strip().upper() for value in symbols.split(',') if value.strip()]
        if not isinstance(symbols, list) or len(symbols) > 50:
            return Response({'detail': 'symbols must be a list of at most 50 symbols.'}, status=status.HTTP_400_BAD_REQUEST)
        symbols = [str(value).strip().upper() for value in symbols if str(value).strip()]
        if any(len(value) > 24 for value in symbols):
            return Response({'detail': 'Each symbol must be at most 24 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(filters, dict) or not isinstance(weights, dict):
            return Response({'detail': 'filters and weights must be objects.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            min_score = float(filters.get('min_score', 0))
            min_volume = filters.get('min_relative_volume')
            min_volume = float(min_volume) if min_volume not in (None, '') else None
            normalized_weights = {
                'structure': float(weights.get('structure', 35)),
                'momentum': float(weights.get('momentum', 25)),
                'volume': float(weights.get('volume', 20)),
                'indicator_alignment': float(weights.get('indicator_alignment', 20)),
            }
            bias = str(filters.get('bias', 'any')).lower()
            if bias not in ('any', 'bullish', 'bearish', 'neutral') or not 0 <= min_score <= 100:
                raise ValueError
            if min_volume is not None and min_volume < 0:
                raise ValueError
            if any(value < 0 for value in normalized_weights.values()) or sum(normalized_weights.values()) <= 0:
                raise ValueError
        except (TypeError, ValueError):
            return Response({'detail': 'Invalid scan filters or non-negative score weights.'}, status=status.HTTP_400_BAD_REQUEST)
        normalized_filters = {
            'bias': bias,
            'min_score': min_score,
            'min_relative_volume': min_volume,
            'require_fresh_ob': bool(filters.get('require_fresh_ob', False)),
        }
        scan, created = SavedSMCScan.objects.update_or_create(
            user=request.user,
            name=name,
            defaults={
                'provider': provider,
                'interval': interval,
                'symbols': symbols,
                'filters': normalized_filters,
                'weights': normalized_weights,
            },
        )
        return Response({
            'id': scan.id,
            'name': scan.name,
            'provider': scan.provider,
            'interval': scan.interval,
            'symbols': scan.symbols,
            'filters': scan.filters,
            'weights': scan.weights,
            'created': created,
            'detail': 'Saved scanner configuration.',
        }, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class SavedSMCScanDeleteView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, scan_id):
        deleted, _ = SavedSMCScan.objects.filter(user=request.user, id=scan_id).delete()
        if not deleted:
            return Response({'detail': 'Saved scan not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)
