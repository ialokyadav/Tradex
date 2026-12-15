from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('ai_options', '0003_smartalertevent'),
    ]

    operations = [
        migrations.CreateModel(
            name='OptionTrade',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('underlying', models.CharField(default='NIFTY', max_length=24)),
                ('expiry', models.CharField(max_length=10)),
                ('strike', models.DecimalField(decimal_places=2, max_digits=12)),
                ('option_type', models.CharField(choices=[('CE', 'Call'), ('PE', 'Put')], max_length=2)),
                ('side', models.CharField(choices=[('BUY', 'Buy'), ('SELL', 'Sell')], max_length=4)),
                ('quantity', models.PositiveIntegerField()),
                ('entry_premium', models.DecimalField(decimal_places=4, max_digits=14)),
                ('exit_premium', models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True)),
                ('charges', models.DecimalField(decimal_places=2, default=0, max_digits=14)),
                ('setup', models.CharField(blank=True, max_length=80)),
                ('entry_notes', models.TextField(blank=True)),
                ('exit_notes', models.TextField(blank=True)),
                ('entry_at', models.DateTimeField(auto_now_add=True)),
                ('exit_at', models.DateTimeField(blank=True, null=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='tradex_option_trades', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-entry_at'],
                'indexes': [
                    models.Index(fields=['user', 'entry_at'], name='opt_trade_user_date_idx'),
                ],
            },
        ),
    ]
