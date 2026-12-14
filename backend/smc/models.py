from django.conf import settings
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver


class SavedSMCScan(models.Model):
    PROVIDERS = [('upstox', 'Upstox'), ('yahoo', 'Yahoo Finance')]
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='tradex_saved_smc_scans',
    )
    name = models.CharField(max_length=80)
    provider = models.CharField(max_length=12, choices=PROVIDERS)
    interval = models.CharField(max_length=8, default='15min')
    symbols = models.JSONField(default=list, blank=True)
    filters = models.JSONField(default=dict, blank=True)
    weights = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name', '-updated_at']
        constraints = [
            models.UniqueConstraint(fields=['user', 'name'], name='unique_user_smc_scan_name'),
        ]


def smc_review_evidence_upload_path(instance, filename):
    from pathlib import Path
    from uuid import uuid4

    extension = Path(filename).suffix.lower()
    if extension not in ('.png', '.jpg', '.jpeg', '.webp'):
        extension = '.img'
    return f'smc_review_evidence/{instance.review.user_id}/{instance.review_id}/{uuid4().hex}{extension}'


class SMCReview(models.Model):
    PROVIDERS = [('upstox', 'Upstox'), ('yahoo', 'Yahoo Finance')]
    STATUSES = [
        ('OPEN', 'Open review'),
        ('REVIEWED', 'Reviewed'),
        ('ARCHIVED', 'Archived'),
    ]
    OUTCOMES = [
        ('PENDING', 'Not reviewed'),
        ('WORKED', 'Setup behaved as expected'),
        ('FAILED', 'Setup invalidated / failed'),
        ('UNCLEAR', 'No clear follow-through'),
        ('NOT_TAKEN', 'Setup was not traded'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='tradex_smc_reviews',
    )
    symbol = models.CharField(max_length=24)
    provider = models.CharField(max_length=12, choices=PROVIDERS)
    interval = models.CharField(max_length=8, default='15min')
    bias = models.CharField(max_length=12, default='unknown')
    setup_score = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    reference_price = models.DecimalField(max_digits=16, decimal_places=4, null=True, blank=True)
    support = models.DecimalField(max_digits=16, decimal_places=4, null=True, blank=True)
    resistance = models.DecimalField(max_digits=16, decimal_places=4, null=True, blank=True)
    event_snapshot = models.JSONField(default=dict, blank=True)
    annotations = models.JSONField(default=list, blank=True)
    thesis = models.TextField(blank=True)
    invalidation_condition = models.TextField(blank=True)
    tags = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=12, choices=STATUSES, default='OPEN')
    outcome = models.CharField(max_length=12, choices=OUTCOMES, default='PENDING')
    review_note = models.TextField(blank=True)
    tracking_horizon_bars = models.PositiveSmallIntegerField(default=8)
    observed_bars = models.PositiveSmallIntegerField(default=0)
    baseline_candle_time = models.CharField(max_length=64, blank=True)
    last_candle_time = models.CharField(max_length=64, blank=True)
    latest_price = models.DecimalField(max_digits=16, decimal_places=4, null=True, blank=True)
    price_change_percent = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    market_followthrough = models.CharField(
        max_length=16,
        choices=[
            ('PENDING', 'Pending provider candles'),
            ('FAVOURABLE', 'Price followed saved bias'),
            ('ADVERSE', 'Price moved against saved bias'),
            ('FLAT', 'Price movement was neutral'),
            ('NOT_DIRECTIONAL', 'Saved analysis had no directional bias'),
        ],
        default='PENDING',
    )
    tracking_last_error = models.CharField(max_length=255, blank=True)
    tracking_completed_at = models.DateTimeField(null=True, blank=True)
    captured_at = models.DateTimeField()
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'status', 'created_at'], name='smc_review_user_status_idx'),
            models.Index(fields=['user', 'symbol', 'created_at'], name='smc_review_user_symbol_idx'),
        ]



class SMCReviewEvidence(models.Model):
    review = models.ForeignKey(
        SMCReview,
        on_delete=models.CASCADE,
        related_name='evidence',
    )
    file = models.FileField(upload_to=smc_review_evidence_upload_path)
    original_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=32)
    size_bytes = models.PositiveIntegerField()
    caption = models.CharField(max_length=240, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uploaded_at']
        indexes = [
            models.Index(fields=['review', 'uploaded_at'], name='smc_evidence_review_idx'),
        ]


@receiver(post_delete, sender=SMCReviewEvidence)
def delete_smc_review_evidence_file(sender, instance, **kwargs):
    if instance.file and instance.file.name:
        instance.file.storage.delete(instance.file.name)
