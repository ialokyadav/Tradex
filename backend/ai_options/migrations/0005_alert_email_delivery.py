from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('ai_options', '0004_optiontrade'),
    ]

    operations = [
        migrations.AddField(
            model_name='smartalert',
            name='email_on_trigger',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='smartalertevent',
            name='email_status',
            field=models.CharField(default='NOT_REQUESTED', max_length=16),
        ),
        migrations.AddField(
            model_name='smartalertevent',
            name='email_attempts',
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='smartalertevent',
            name='email_sent_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='smartalertevent',
            name='email_last_attempt_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='smartalertevent',
            name='email_last_error',
            field=models.CharField(blank=True, max_length=500),
        ),
    ]
