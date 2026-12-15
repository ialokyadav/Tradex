from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('ai_options', '0005_alert_email_delivery'),
    ]

    operations = [
        migrations.CreateModel(
            name='UserRiskProfile',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('risk_percent', models.DecimalField(decimal_places=2, default=1.0, max_digits=5)),
                ('default_lot_size', models.PositiveIntegerField(default=25)),
                ('max_daily_loss', models.DecimalField(blank=True, decimal_places=2, max_digits=16, null=True)),
                ('max_weekly_loss', models.DecimalField(blank=True, decimal_places=2, max_digits=16, null=True)),
                ('max_trades_per_day', models.PositiveSmallIntegerField(blank=True, null=True)),
                ('cooldown_minutes', models.PositiveSmallIntegerField(default=0)),
                ('max_exposure', models.DecimalField(blank=True, decimal_places=2, max_digits=16, null=True)),
                ('kill_switch_enabled', models.BooleanField(default=False)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='tradex_options_risk_profile', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'User options risk profile',
                'verbose_name_plural': 'User options risk profiles',
            },
        ),
    ]
