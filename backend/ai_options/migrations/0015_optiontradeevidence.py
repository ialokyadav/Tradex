from django.db import migrations, models
import ai_options.models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('ai_options', '0014_optiontrade_review'),
    ]

    operations = [
        migrations.CreateModel(
            name='OptionTradeEvidence',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('file', models.FileField(upload_to=ai_options.models.option_trade_evidence_upload_path)),
                ('original_name', models.CharField(max_length=255)),
                ('content_type', models.CharField(max_length=32)),
                ('size_bytes', models.PositiveIntegerField()),
                ('caption', models.CharField(blank=True, max_length=240)),
                ('uploaded_at', models.DateTimeField(auto_now_add=True)),
                ('trade', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='evidence', to='ai_options.optiontrade')),
            ],
            options={
                'ordering': ['-uploaded_at'],
                'indexes': [models.Index(fields=['trade', 'uploaded_at'], name='opt_trade_evidence_idx')],
            },
        ),
    ]
