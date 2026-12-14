from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('ai_options', '0011_strategyriskbudget'),
    ]

    operations = [
        migrations.AddField(
            model_name='optiontrade',
            name='strategy_id',
            field=models.CharField(blank=True, default='', max_length=48),
        ),
    ]
