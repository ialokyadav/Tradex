from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('ai_options', '0008_papersignal'),
    ]

    operations = [
        migrations.AddField(
            model_name='papersignal',
            name='latest_option_bid',
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
        ),
        migrations.AddField(
            model_name='papersignal',
            name='premium_return_percent',
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=10, null=True),
        ),
        migrations.AddField(
            model_name='papersignal',
            name='premium_horizon_observations',
            field=models.PositiveSmallIntegerField(default=8),
        ),
        migrations.AddField(
            model_name='papersignal',
            name='premium_observations',
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='papersignal',
            name='premium_status',
            field=models.CharField(
                choices=[
                    ('PENDING', 'Pending fresh quote observations'),
                    ('POSITIVE', 'Premium mark increased'),
                    ('NEGATIVE', 'Premium mark decreased'),
                    ('FLAT', 'Premium mark stayed within neutral band'),
                    ('UNAVAILABLE', 'Premium tracking unavailable'),
                ],
                default='UNAVAILABLE',
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name='papersignal',
            name='premium_quote_timestamp',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name='papersignal',
            name='premium_last_checked_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='papersignal',
            name='premium_resolved_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='papersignal',
            name='premium_last_error',
            field=models.CharField(blank=True, max_length=255),
        ),
    ]
