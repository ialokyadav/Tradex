from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('ai_options', '0006_userriskprofile'),
    ]

    operations = [
        migrations.AddField(
            model_name='smartalert',
            name='interval',
            field=models.CharField(default='15min', max_length=8),
        ),
        migrations.AddField(
            model_name='smartalert',
            name='smc_event',
            field=models.CharField(blank=True, choices=[('BOS', 'Break of structure'), ('CHOCH', 'Change of character'), ('FVG', 'Fair value gap'), ('LIQUIDITY_SWEEP', 'Liquidity sweep'), ('FRESH_ORDER_BLOCK', 'Fresh order block')], max_length=24),
        ),
        migrations.AddField(
            model_name='smartalert',
            name='smc_bias',
            field=models.CharField(choices=[('ANY', 'Any direction'), ('BULLISH', 'Bullish'), ('BEARISH', 'Bearish')], default='ANY', max_length=8),
        ),
    ]
