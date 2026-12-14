from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('ai_options', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='OptionChainSnapshot',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('provider', models.CharField(max_length=12)),
                ('underlying', models.CharField(default='NIFTY', max_length=24)),
                ('expiry', models.CharField(max_length=10)),
                ('spot', models.DecimalField(decimal_places=4, max_digits=14)),
                ('atm_iv', models.DecimalField(blank=True, decimal_places=8, max_digits=12, null=True)),
                ('chain', models.JSONField()),
                ('provider_timestamp', models.CharField(blank=True, max_length=64)),
                ('captured_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={
                'ordering': ['-captured_at'],
                'indexes': [
                    models.Index(fields=['provider', 'underlying', 'expiry', 'captured_at'], name='opt_snap_history_idx'),
                ],
            },
        ),
    ]
