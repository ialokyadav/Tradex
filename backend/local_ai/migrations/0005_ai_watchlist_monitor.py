from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("local_ai", "0004_agent_scan_run")]

    operations = [
        migrations.AddField(
            model_name="agentrisksettings",
            name="ai_watchlist_monitor_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="agentrisksettings",
            name="ai_watchlist_provider",
            field=models.CharField(choices=[("upstox", "Upstox"), ("yahoo", "Yahoo Finance")], default="upstox", max_length=12),
        ),
        migrations.AddField(
            model_name="agentrisksettings",
            name="ai_watchlist_interval",
            field=models.CharField(default="15min", max_length=8),
        ),
        migrations.AddField(
            model_name="agentrisksettings",
            name="ai_watchlist_min_score",
            field=models.PositiveSmallIntegerField(default=70),
        ),
    ]
