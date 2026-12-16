from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('smc', '0003_smcreview_followthrough'),
    ]

    operations = [
        migrations.AddField(
            model_name='smcreview',
            name='annotations',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
