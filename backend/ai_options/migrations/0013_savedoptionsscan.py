from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('ai_options', '0012_optiontrade_strategy_id'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='SavedOptionsScan',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=64)),
                ('provider', models.CharField(choices=[('upstox', 'Upstox'), ('yahoo', 'Yahoo Finance')], default='upstox', max_length=12)),
                ('expiry', models.CharField(blank=True, max_length=10)),
                ('filters', models.JSONField(default=dict)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='tradex_saved_options_scans', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['name', '-updated_at'],
            },
        ),
        migrations.AddConstraint(
            model_name='savedoptionsscan',
            constraint=models.UniqueConstraint(fields=('user', 'name'), name='uniq_user_options_scan_name'),
        ),
    ]
