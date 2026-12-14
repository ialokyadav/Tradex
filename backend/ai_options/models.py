from django.conf import settings
from django.db import models


class SmartAlert(models.Model):
    PRICE = 'PRICE'
    OPTION_PREMIUM = 'OPTION_PREMIUM'
    PCR = 'PCR'
    OI = 'OI'
    IV = 'IV'
    ALERT_TYPES = [(PRICE,'Underlying price'),(OPTION_PREMIUM,'Option premium'),(PCR,'Put/call ratio'),(OI,'Open interest'),(IV,'Implied volatility')]
    ABOVE = 'ABOVE'
    BELOW = 'BELOW'
    OPERATORS = [(ABOVE,'Above'),(BELOW,'Below')]
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE,related_name='tradex_options_alerts')
    symbol = models.CharField(max_length=24,default='NIFTY')
    alert_type = models.CharField(max_length=20,choices=ALERT_TYPES)
    operator = models.CharField(max_length=8,choices=OPERATORS)
    threshold = models.DecimalField(max_digits=18,decimal_places=6)
    provider = models.CharField(max_length=12,choices=[('upstox','Upstox'),('yahoo','Yahoo Finance')],default='upstox')
    option_type = models.CharField(max_length=2,choices=[('CE','Call'),('PE','Put')],blank=True)
    strike = models.DecimalField(max_digits=12,decimal_places=2,null=True,blank=True)
    instrument_key = models.CharField(max_length=120,blank=True)
    is_active = models.BooleanField(default=True)
    last_value = models.DecimalField(max_digits=18,decimal_places=6,null=True,blank=True)
    triggered_at = models.DateTimeField(null=True,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class OptionChainSnapshot(models.Model):
    """Append-only snapshots captured from the selected, supported broker feed."""
    provider = models.CharField(max_length=12)
    underlying = models.CharField(max_length=24, default='NIFTY')
    expiry = models.CharField(max_length=10)
    spot = models.DecimalField(max_digits=14, decimal_places=4)
    atm_iv = models.DecimalField(max_digits=12, decimal_places=8, null=True, blank=True)
    chain = models.JSONField()
    provider_timestamp = models.CharField(max_length=64, blank=True)
    captured_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-captured_at']
        indexes = [
            models.Index(
                fields=['provider', 'underlying', 'expiry', 'captured_at'],
                name='opt_snap_history_idx',
            ),
        ]


class SmartAlertEvent(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='tradex_options_alert_events',
    )
    alert = models.ForeignKey(
        SmartAlert,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='events',
    )
    symbol = models.CharField(max_length=24)
    alert_type = models.CharField(max_length=20)
    provider = models.CharField(max_length=12)
    value = models.DecimalField(max_digits=18, decimal_places=6)
    threshold = models.DecimalField(max_digits=18, decimal_places=6)
    payload = models.JSONField(default=dict, blank=True)
    triggered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-triggered_at']
        indexes = [
            models.Index(fields=['user', 'triggered_at'], name='opt_alert_event_idx'),
        ]
