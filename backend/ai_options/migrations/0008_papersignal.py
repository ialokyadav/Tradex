from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('ai_options', '0007_smc_event_alerts'),
    ]

    operations = [
        migrations.CreateModel(
            name='PaperSignal',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('provider', models.CharField(choices=[('upstox', 'Upstox'), ('yahoo', 'Yahoo Finance')], max_length=12)),
                ('interval', models.CharField(default='15min', max_length=8)),
                ('signal', models.CharField(choices=[('CE', 'Call / bullish'), ('PE', 'Put / bearish')], max_length=2)),
                ('underlying', models.CharField(default='NIFTY', max_length=24)),
                ('reference_spot', models.DecimalField(decimal_places=4, max_digits=14)),
                ('latest_spot', models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True)),
                ('change_percent', models.DecimalField(blank=True, decimal_places=4, max_digits=10, null=True)),
                ('expiry', models.CharField(blank=True, max_length=10)),
                ('strike', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('instrument_key', models.CharField(blank=True, max_length=120)),
                ('entry_premium', models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True)),
                ('stop_loss', models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True)),
                ('targets', models.JSONField(blank=True, default=list)),
                ('horizon_bars', models.PositiveSmallIntegerField(default=8)),
                ('observed_bars', models.PositiveSmallIntegerField(default=0)),
                ('baseline_candle_time', models.CharField(blank=True, max_length=64)),
                ('last_candle_time', models.CharField(blank=True, max_length=64)),
                ('outcome', models.CharField(choices=[('PENDING', 'Pending'), ('CORRECT', 'Underlying moved in expected direction'), ('INCORRECT', 'Underlying moved against expected direction'), ('FLAT', 'Underlying move was within the neutral band')], default='PENDING', max_length=12)),
                ('recommendation', models.JSONField(blank=True, default=dict)),
                ('resolved_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='tradex_paper_signals', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['-created_at']},
        ),
        migrations.AddIndex(
            model_name='papersignal',
            index=models.Index(fields=['user', 'outcome', 'created_at'], name='paper_signal_user_idx'),
        ),
    ]
