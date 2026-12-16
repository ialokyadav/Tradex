from django.conf import settings
from django.db import models


class SmartAlert(models.Model):
    PRICE = 'PRICE'
    OPTION_PREMIUM = 'OPTION_PREMIUM'
    PCR = 'PCR'
    OI = 'OI'
    IV = 'IV'
    SMC_EVENT = 'SMC_EVENT'
    ALERT_TYPES = [(PRICE,'Underlying price'),(OPTION_PREMIUM,'Option premium'),(PCR,'Put/call ratio'),(OI,'Open interest'),(IV,'Implied volatility'),(SMC_EVENT,'Smart Money event')]
    SMC_EVENTS = [('BOS','Break of structure'),('CHOCH','Change of character'),('FVG','Fair value gap'),('LIQUIDITY_SWEEP','Liquidity sweep'),('FRESH_ORDER_BLOCK','Fresh order block')]
    SMC_BIASES = [('ANY','Any direction'),('BULLISH','Bullish'),('BEARISH','Bearish')]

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
    email_on_trigger = models.BooleanField(default=False)
    interval = models.CharField(max_length=8, default='15min')
    smc_event = models.CharField(max_length=24, choices=SMC_EVENTS, blank=True)
    smc_bias = models.CharField(max_length=8, choices=SMC_BIASES, default='ANY')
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
    email_status = models.CharField(max_length=16, default='NOT_REQUESTED')
    email_attempts = models.PositiveSmallIntegerField(default=0)
    email_sent_at = models.DateTimeField(null=True, blank=True)
    email_last_attempt_at = models.DateTimeField(null=True, blank=True)
    email_last_error = models.CharField(max_length=500, blank=True)
    triggered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-triggered_at']
        indexes = [
            models.Index(fields=['user', 'triggered_at'], name='opt_alert_event_idx'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['alert'],
                condition=models.Q(alert__isnull=False),
                name='uniq_event_per_smart_alert',
            ),
        ]


class OptionTrade(models.Model):
    OPTION_TYPES = [('CE', 'Call'), ('PE', 'Put')]
    SIDES = [('BUY', 'Buy'), ('SELL', 'Sell')]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='tradex_option_trades',
    )
    underlying = models.CharField(max_length=24, default='NIFTY')
    expiry = models.CharField(max_length=10)
    strike = models.DecimalField(max_digits=12, decimal_places=2)
    option_type = models.CharField(max_length=2, choices=OPTION_TYPES)
    side = models.CharField(max_length=4, choices=SIDES)
    quantity = models.PositiveIntegerField()
    entry_premium = models.DecimalField(max_digits=14, decimal_places=4)
    exit_premium = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    charges = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    setup = models.CharField(max_length=80, blank=True)
    strategy_id = models.CharField(max_length=48, blank=True, default='')
    entry_notes = models.TextField(blank=True)
    exit_notes = models.TextField(blank=True)
    tags = models.JSONField(default=list, blank=True)
    review_status = models.CharField(
        max_length=12,
        choices=[('PENDING', 'Pending review'), ('REVIEWED', 'Reviewed')],
        default='PENDING',
    )
    review_notes = models.TextField(blank=True)
    paper_signal = models.ForeignKey(
        'PaperSignal',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='journal_trades',
    )
    entry_at = models.DateTimeField(auto_now_add=True)
    exit_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-entry_at']
        indexes = [
            models.Index(fields=['user', 'entry_at'], name='opt_trade_user_date_idx'),
        ]



class BrokerTradeFill(models.Model):
    """Private, idempotently imported Upstox execution fill linked to an optional journal trade."""

    ENTRY = 'ENTRY'
    EXIT = 'EXIT'
    JOURNAL_ROLES = [(ENTRY, 'Entry'), (EXIT, 'Exit')]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='tradex_broker_trade_fills',
    )
    broker_trade_id = models.CharField(max_length=120)
    trade_date = models.DateField()
    exchange = models.CharField(max_length=16, blank=True)
    segment = models.CharField(max_length=16, blank=True)
    transaction_type = models.CharField(max_length=4, choices=[('BUY', 'Buy'), ('SELL', 'Sell')])
    quantity = models.PositiveIntegerField()
    price = models.DecimalField(max_digits=14, decimal_places=4)
    amount = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    scrip_name = models.CharField(max_length=120, blank=True)
    symbol = models.CharField(max_length=64, blank=True)
    option_type = models.CharField(max_length=2, blank=True)
    strike_price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    expiry = models.CharField(max_length=10, blank=True)
    isin = models.CharField(max_length=16, blank=True)
    instrument_token = models.CharField(max_length=120, blank=True)
    journal_trade = models.ForeignKey(
        OptionTrade,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='broker_fills',
    )
    journal_role = models.CharField(max_length=5, choices=JOURNAL_ROLES, blank=True)
    imported_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-trade_date', '-id']
        constraints = [
            models.UniqueConstraint(fields=['user', 'broker_trade_id'], name='broker_fill_user_trade_uniq'),
        ]
        indexes = [
            models.Index(fields=['user', 'trade_date'], name='broker_fill_user_date_idx'),
            models.Index(fields=['journal_trade', 'journal_role'], name='broker_fill_journal_idx'),
        ]


def option_trade_evidence_upload_path(instance, filename):
    from pathlib import Path
    from uuid import uuid4

    extension = Path(filename).suffix.lower()
    if extension not in ('.png', '.jpg', '.jpeg', '.webp'):
        extension = '.img'
    return f'option_trade_evidence/{instance.trade.user_id}/{instance.trade_id}/{uuid4().hex}{extension}'


class OptionTradeEvidence(models.Model):
    trade = models.ForeignKey(
        OptionTrade,
        on_delete=models.CASCADE,
        related_name='evidence',
    )
    file = models.FileField(upload_to=option_trade_evidence_upload_path)
    original_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=32)
    size_bytes = models.PositiveIntegerField()
    caption = models.CharField(max_length=240, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uploaded_at']
        indexes = [
            models.Index(fields=['trade', 'uploaded_at'], name='opt_trade_evidence_idx'),
        ]


from django.db.models.signals import post_delete
from django.dispatch import receiver


@receiver(post_delete, sender=OptionTradeEvidence)
def delete_option_trade_evidence_file(sender, instance, **kwargs):
    if instance.file and instance.file.name:
        instance.file.storage.delete(instance.file.name)


class UserRiskProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='tradex_options_risk_profile',
    )
    risk_percent = models.DecimalField(max_digits=5, decimal_places=2, default=1.0)
    default_lot_size = models.PositiveIntegerField(default=25)
    max_daily_loss = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    max_weekly_loss = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    max_trades_per_day = models.PositiveSmallIntegerField(null=True, blank=True)
    cooldown_minutes = models.PositiveSmallIntegerField(default=0)
    max_exposure = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    kill_switch_enabled = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'User options risk profile'
        verbose_name_plural = 'User options risk profiles'



class PaperSignal(models.Model):
    """User-scoped recommendation log; outcome is underlying direction, not option P&L."""
    OUTCOMES = [
        ('PENDING', 'Pending'),
        ('CORRECT', 'Underlying moved in expected direction'),
        ('INCORRECT', 'Underlying moved against expected direction'),
        ('FLAT', 'Underlying move was within the neutral band'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='tradex_paper_signals',
    )
    provider = models.CharField(max_length=12, choices=[('upstox', 'Upstox'), ('yahoo', 'Yahoo Finance')])
    interval = models.CharField(max_length=8, default='15min')
    signal = models.CharField(max_length=2, choices=[('CE', 'Call / bullish'), ('PE', 'Put / bearish')])
    underlying = models.CharField(max_length=24, default='NIFTY')
    reference_spot = models.DecimalField(max_digits=14, decimal_places=4)
    latest_spot = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    change_percent = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    expiry = models.CharField(max_length=10, blank=True)
    strike = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    instrument_key = models.CharField(max_length=120, blank=True)
    entry_premium = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    latest_option_bid = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    premium_return_percent = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    premium_horizon_observations = models.PositiveSmallIntegerField(default=8)
    premium_observations = models.PositiveSmallIntegerField(default=0)
    premium_status = models.CharField(
        max_length=16,
        choices=[
            ('PENDING', 'Pending fresh quote observations'),
            ('POSITIVE', 'Premium mark increased'),
            ('NEGATIVE', 'Premium mark decreased'),
            ('FLAT', 'Premium mark stayed within neutral band'),
            ('UNAVAILABLE', 'Premium tracking unavailable'),
        ],
        default='UNAVAILABLE',
    )
    premium_quote_timestamp = models.CharField(max_length=64, blank=True)
    premium_last_checked_at = models.DateTimeField(null=True, blank=True)
    premium_resolved_at = models.DateTimeField(null=True, blank=True)
    premium_last_error = models.CharField(max_length=255, blank=True)
    stop_loss = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    targets = models.JSONField(default=list, blank=True)
    horizon_bars = models.PositiveSmallIntegerField(default=8)
    observed_bars = models.PositiveSmallIntegerField(default=0)
    baseline_candle_time = models.CharField(max_length=64, blank=True)
    last_candle_time = models.CharField(max_length=64, blank=True)
    outcome = models.CharField(max_length=12, choices=OUTCOMES, default='PENDING')
    recommendation = models.JSONField(default=dict, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'outcome', 'created_at'], name='paper_signal_user_idx'),
        ]


class RiskPreset(models.Model):
    """Named, user-owned snapshot of validated options risk-policy settings."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='tradex_risk_presets',
    )
    name = models.CharField(max_length=48)
    settings = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name', 'id']
        constraints = [
            models.UniqueConstraint(fields=['user', 'name'], name='uniq_user_risk_preset_name'),
        ]
        indexes = [
            models.Index(fields=['user', 'name'], name='risk_preset_user_name_idx'),
        ]


class StrategyRiskBudget(models.Model):
    """User-owned risk limits for one named options strategy."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='tradex_strategy_risk_budgets',
    )
    strategy_id = models.CharField(max_length=48)
    risk_percent = models.DecimalField(max_digits=5, decimal_places=2, default=1.0)
    max_daily_loss = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    max_open_trades = models.PositiveSmallIntegerField(null=True, blank=True)
    enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['strategy_id']
        constraints = [
            models.UniqueConstraint(fields=['user', 'strategy_id'], name='uniq_user_strategy_risk_budget'),
        ]
        indexes = [
            models.Index(fields=['user', 'strategy_id'], name='strategy_budget_user_idx'),
        ]


class SavedOptionsScan(models.Model):
    """Named, user-owned options scanner filters; never stores market snapshots."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='tradex_saved_options_scans',
    )
    name = models.CharField(max_length=64)
    provider = models.CharField(max_length=12, choices=[('upstox', 'Upstox'), ('yahoo', 'Yahoo Finance')], default='upstox')
    expiry = models.CharField(max_length=10, blank=True)
    filters = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name', '-updated_at']
        constraints = [
            models.UniqueConstraint(fields=['user', 'name'], name='uniq_user_options_scan_name'),
        ]
