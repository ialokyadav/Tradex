from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('ai_options', '0009_papersignal_premium_tracking'),
    ]

    operations = [
        migrations.CreateModel(
            name='RiskPreset',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=48)),
                ('settings', models.JSONField(default=dict)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='tradex_risk_presets', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['name', 'id']},
        ),
        migrations.AddConstraint(
            model_name='riskpreset',
            constraint=models.UniqueConstraint(fields=('user', 'name'), name='uniq_user_risk_preset_name'),
        ),
        migrations.AddIndex(
            model_name='riskpreset',
            index=models.Index(fields=['user', 'name'], name='risk_preset_user_name_idx'),
        ),
    ]
