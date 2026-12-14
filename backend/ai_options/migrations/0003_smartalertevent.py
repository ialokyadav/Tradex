from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('ai_options', '0002_optionchainsnapshot'),
    ]

    operations = [
        migrations.CreateModel(
            name='SmartAlertEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('symbol', models.CharField(max_length=24)),
                ('alert_type', models.CharField(max_length=20)),
                ('provider', models.CharField(max_length=12)),
                ('value', models.DecimalField(decimal_places=6, max_digits=18)),
                ('threshold', models.DecimalField(decimal_places=6, max_digits=18)),
                ('payload', models.JSONField(blank=True, default=dict)),
                ('triggered_at', models.DateTimeField(auto_now_add=True)),
                ('alert', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='events', to='ai_options.smartalert')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='tradex_options_alert_events', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-triggered_at'],
                'indexes': [
                    models.Index(fields=['user', 'triggered_at'], name='opt_alert_event_idx'),
                ],
            },
        ),
    ]
