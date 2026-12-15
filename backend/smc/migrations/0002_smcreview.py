from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('smc', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='SMCReview',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('symbol', models.CharField(max_length=24)),
                ('provider', models.CharField(choices=[('upstox', 'Upstox'), ('yahoo', 'Yahoo Finance')], max_length=12)),
                ('interval', models.CharField(default='15min', max_length=8)),
                ('bias', models.CharField(default='unknown', max_length=12)),
                ('setup_score', models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True)),
                ('reference_price', models.DecimalField(blank=True, decimal_places=4, max_digits=16, null=True)),
                ('support', models.DecimalField(blank=True, decimal_places=4, max_digits=16, null=True)),
                ('resistance', models.DecimalField(blank=True, decimal_places=4, max_digits=16, null=True)),
                ('event_snapshot', models.JSONField(blank=True, default=dict)),
                ('thesis', models.TextField(blank=True)),
                ('invalidation_condition', models.TextField(blank=True)),
                ('tags', models.JSONField(blank=True, default=list)),
                ('status', models.CharField(choices=[('OPEN', 'Open review'), ('REVIEWED', 'Reviewed'), ('ARCHIVED', 'Archived')], default='OPEN', max_length=12)),
                ('outcome', models.CharField(choices=[('PENDING', 'Not reviewed'), ('WORKED', 'Setup behaved as expected'), ('FAILED', 'Setup invalidated / failed'), ('UNCLEAR', 'No clear follow-through'), ('NOT_TAKEN', 'Setup was not traded')], default='PENDING', max_length=12)),
                ('review_note', models.TextField(blank=True)),
                ('captured_at', models.DateTimeField()),
                ('reviewed_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='tradex_smc_reviews', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['-created_at']},
        ),
        migrations.AddIndex(
            model_name='smcreview',
            index=models.Index(fields=['user', 'status', 'created_at'], name='smc_review_user_status_idx'),
        ),
        migrations.AddIndex(
            model_name='smcreview',
            index=models.Index(fields=['user', 'symbol', 'created_at'], name='smc_review_user_symbol_idx'),
        ),
    ]
