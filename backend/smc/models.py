from django.conf import settings
from django.db import models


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
