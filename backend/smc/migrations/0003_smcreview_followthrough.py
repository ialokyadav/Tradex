from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('smc', '0002_smcreview'),
    ]

    operations = [
        migrations.AddField(
            model_name='smcreview',
            name='tracking_horizon_bars',
            field=models.PositiveSmallIntegerField(default=8),
        ),
        migrations.AddField(
            model_name='smcreview',
            name='observed_bars',
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='smcreview',
            name='baseline_candle_time',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name='smcreview',
            name='last_candle_time',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name='smcreview',
            name='latest_price',
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=16, null=True),
        ),
        migrations.AddField(
            model_name='smcreview',
            name='price_change_percent',
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=10, null=True),
        ),
        migrations.AddField(
            model_name='smcreview',
            name='market_followthrough',
            field=models.CharField(
                choices=[
                    ('PENDING', 'Pending provider candles'),
                    ('FAVOURABLE', 'Price followed saved bias'),
                    ('ADVERSE', 'Price moved against saved bias'),
                    ('FLAT', 'Price movement was neutral'),
                    ('NOT_DIRECTIONAL', 'Saved analysis had no directional bias'),
                ],
                default='PENDING',
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name='smcreview',
            name='tracking_last_error',
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name='smcreview',
            name='tracking_completed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
