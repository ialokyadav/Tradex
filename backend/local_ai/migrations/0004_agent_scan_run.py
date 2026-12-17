from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("local_ai", "0003_ollama_model_preference"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AgentScanRun",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("provider", models.CharField(choices=[("upstox", "Upstox"), ("yahoo", "Yahoo Finance")], max_length=12)),
                ("interval", models.CharField(default="15min", max_length=8)),
                ("scan_scope", models.CharField(choices=[("MARKET_SCAN", "Market scan"), ("USER_WATCHLIST", "User watchlist")], default="MARKET_SCAN", max_length=20)),
                ("symbols", models.JSONField(blank=True, default=list)),
                ("report", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="local_ai_scan_runs", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddIndex(
            model_name="agentscanrun",
            index=models.Index(fields=["user", "-created_at"], name="local_ai_scan_user_idx"),
        ),
    ]
