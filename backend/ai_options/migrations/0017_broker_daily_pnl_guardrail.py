from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('ai_options', '0016_portfoliosectormapping'),
    ]

    operations = [
        migrations.AddField(
            model_name='userriskprofile',
            name='use_broker_daily_pnl',
            field=models.BooleanField(default=False),
        ),
    ]
