from django.conf import settings
from django.db import models


class AgentRiskSettings(models.Model):
    """Explicit user-owned guardrails for automatic paper trading only."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="local_ai_risk_settings")
    paper_capital = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    risk_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0.50)
    max_daily_loss_percent = models.DecimalField(max_digits=5, decimal_places=2, default=2.00)
    max_exposure_percent = models.DecimalField(max_digits=5, decimal_places=2, default=50.00)
    max_open_positions = models.PositiveSmallIntegerField(default=3)
    max_trades_per_day = models.PositiveSmallIntegerField(default=5)
    auto_paper_enabled = models.BooleanField(default=False)
    kill_switch_enabled = models.BooleanField(default=False)
    ollama_model = models.CharField(max_length=80, blank=True, default="")
    ai_watchlist_monitor_enabled = models.BooleanField(default=False)
    ai_watchlist_provider = models.CharField(max_length=12, choices=[("upstox", "Upstox"), ("yahoo", "Yahoo Finance")], default="upstox")
    ai_watchlist_interval = models.CharField(max_length=8, default="15min")
    ai_watchlist_min_score = models.PositiveSmallIntegerField(default=70)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Local AI paper-trading risk settings"


class PaperPosition(models.Model):
    """A simulated equity position. This model never represents a broker order."""
    STATUS_CHOICES = [("OPEN", "Open"), ("CLOSED", "Closed")]
    SIDES = [("LONG", "Long"), ("SHORT", "Short")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="local_ai_paper_positions")
    provider = models.CharField(max_length=12, choices=[("upstox", "Upstox"), ("yahoo", "Yahoo Finance")])
    symbol = models.CharField(max_length=32)
    side = models.CharField(max_length=5, choices=SIDES)
    quantity = models.PositiveIntegerField()
    entry_price = models.DecimalField(max_digits=16, decimal_places=4)
    current_price = models.DecimalField(max_digits=16, decimal_places=4)
    stop_loss = models.DecimalField(max_digits=16, decimal_places=4)
    target_price = models.DecimalField(max_digits=16, decimal_places=4)
    risk_amount = models.DecimalField(max_digits=16, decimal_places=2)
    realized_pnl = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=8, choices=STATUS_CHOICES, default="OPEN")
    close_reason = models.CharField(max_length=24, blank=True)
    idempotency_key = models.CharField(max_length=160)
    signal_score = models.DecimalField(max_digits=6, decimal_places=2)
    signal_snapshot = models.JSONField(default=dict, blank=True)
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-opened_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "idempotency_key"], name="uniq_local_paper_user_key"),
        ]
        indexes = [
            models.Index(fields=["user", "status", "opened_at"], name="local_paper_open_idx"),
            models.Index(fields=["user", "closed_at"], name="local_paper_close_idx"),
        ]


class ChatConversation(models.Model):
    """User-owned local assistant conversation metadata."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="local_ai_conversations")
    title = models.CharField(max_length=120, default="New conversation")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [models.Index(fields=["user", "-updated_at"], name="local_ai_chat_user_idx")]


class ChatMessage(models.Model):
    ROLE_CHOICES = [("user", "User"), ("assistant", "Assistant")]
    conversation = models.ForeignKey(ChatConversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=9, choices=ROLE_CHOICES)
    content = models.TextField()
    model = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["conversation", "created_at"], name="local_ai_msg_time_idx")]


class AgentScanRun(models.Model):
    SCOPES = [("MARKET_SCAN", "Market scan"), ("USER_WATCHLIST", "User watchlist")]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="local_ai_scan_runs")
    provider = models.CharField(max_length=12, choices=[("upstox", "Upstox"), ("yahoo", "Yahoo Finance")])
    interval = models.CharField(max_length=8, default="15min")
    scan_scope = models.CharField(max_length=20, choices=SCOPES, default="MARKET_SCAN")
    symbols = models.JSONField(default=list, blank=True)
    report = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"], name="local_ai_scan_user_idx")]
