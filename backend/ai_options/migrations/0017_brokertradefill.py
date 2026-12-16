from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('ai_options', '0016_smart_alert_event_deduplication'),
    ]

    operations = [
        migrations.CreateModel(
            name='BrokerTradeFill',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('broker_trade_id', models.CharField(max_length=120)),
                ('trade_date', models.DateField()),
                ('exchange', models.CharField(blank=True, max_length=16)),
                ('segment', models.CharField(blank=True, max_length=16)),
                ('transaction_type', models.CharField(choices=[('BUY', 'Buy'), ('SELL', 'Sell')], max_length=4)),
                ('quantity', models.PositiveIntegerField()),
                ('price', models.DecimalField(decimal_places=4, max_digits=14)),
                ('amount', models.DecimalField(blank=True, decimal_places=4, max_digits=18, null=True)),
                ('scrip_name', models.CharField(blank=True, max_length=120)),
                ('symbol', models.CharField(blank=True, max_length=64)),
                ('option_type', models.CharField(blank=True, max_length=2)),
                ('strike_price', models.DecimalField(blank=True, decimal_places=2, max_digits=14, null=True)),
                ('expiry', models.CharField(blank=True, max_length=10)),
                ('isin', models.CharField(blank=True, max_length=16)),
                ('instrument_token', models.CharField(blank=True, max_length=120)),
                ('journal_role', models.CharField(blank=True, choices=[('ENTRY', 'Entry'), ('EXIT', 'Exit')], max_length=5)),
                ('imported_at', models.DateTimeField(auto_now_add=True)),
                ('journal_trade', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='broker_fills', to='ai_options.optiontrade')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='tradex_broker_trade_fills', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-trade_date', '-id'],
            },
        ),
        migrations.AddConstraint(
            model_name='brokertradefill',
            constraint=models.UniqueConstraint(fields=('user', 'broker_trade_id'), name='broker_fill_user_trade_uniq'),
        ),
        migrations.AddIndex(
            model_name='brokertradefill',
            index=models.Index(fields=['user', 'trade_date'], name='broker_fill_user_date_idx'),
        ),
        migrations.AddIndex(
            model_name='brokertradefill',
            index=models.Index(fields=['journal_trade', 'journal_role'], name='broker_fill_journal_idx'),
        ),
    ]
