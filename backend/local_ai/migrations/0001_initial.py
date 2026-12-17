from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="AgentRiskSettings",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("paper_capital", models.DecimalField(blank=True, decimal_places=2, max_digits=16, null=True)),
                ("risk_percent", models.DecimalField(decimal_places=2, default=0.5, max_digits=5)),
                ("max_daily_loss_percent", models.DecimalField(decimal_places=2, default=2.0, max_digits=5)),
                ("max_exposure_percent", models.DecimalField(decimal_places=2, default=50.0, max_digits=5)),
                ("max_open_positions", models.PositiveSmallIntegerField(default=3)),
                ("max_trades_per_day", models.PositiveSmallIntegerField(default=5)),
                ("auto_paper_enabled", models.BooleanField(default=False)),
                ("kill_switch_enabled", models.BooleanField(default=False)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="local_ai_risk_settings", to=settings.AUTH_USER_MODEL)),
            ],
            options={"verbose_name": "Local AI paper-trading risk settings"},
        ),
        migrations.CreateModel(
            name="PaperPosition",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("provider", models.CharField(choices=[("upstox", "Upstox"), ("yahoo", "Yahoo Finance")], max_length=12)),
                ("symbol", models.CharField(max_length=32)),
                ("side", models.CharField(choices=[("LONG", "Long"), ("SHORT", "Short")], max_length=5)),
                ("quantity", models.PositiveIntegerField()),
                ("entry_price", models.DecimalField(decimal_places=4, max_digits=16)),
                ("current_price", models.DecimalField(decimal_places=4, max_digits=16)),
                ("stop_loss", models.DecimalField(decimal_places=4, max_digits=16)),
                ("target_price", models.DecimalField(decimal_places=4, max_digits=16)),
                ("risk_amount", models.DecimalField(decimal_places=2, max_digits=16)),
                ("realized_pnl", models.DecimalField(blank=True, decimal_places=2, max_digits=16, null=True)),
                ("status", models.CharField(choices=[("OPEN", "Open"), ("CLOSED", "Closed")], default="OPEN", max_length=8)),
                ("close_reason", models.CharField(blank=True, max_length=24)),
                ("idempotency_key", models.CharField(max_length=160)),
                ("signal_score", models.DecimalField(decimal_places=2, max_digits=6)),
                ("signal_snapshot", models.JSONField(blank=True, default=dict)),
                ("opened_at", models.DateTimeField(auto_now_add=True)),
                ("closed_at", models.DateTimeField(blank=True, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="local_ai_paper_positions", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-opened_at"]},
        ),
        migrations.AddConstraint(
            model_name="paperposition",
            constraint=models.UniqueConstraint(fields=("user", "idempotency_key"), name="uniq_local_paper_user_key"),
        ),
        migrations.AddIndex(
            model_name="paperposition",
            index=models.Index(fields=["user", "status", "opened_at"], name="local_paper_open_idx"),
        ),
        migrations.AddIndex(
            model_name="paperposition",
            index=models.Index(fields=["user", "closed_at"], name="local_paper_close_idx"),
        ),
    ]
