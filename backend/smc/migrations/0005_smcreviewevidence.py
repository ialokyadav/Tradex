from django.db import migrations, models
import django.db.models.deletion
import smc.models


class Migration(migrations.Migration):
    dependencies = [
        ('smc', '0004_smcreview_annotations'),
    ]

    operations = [
        migrations.CreateModel(
            name='SMCReviewEvidence',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('file', models.FileField(upload_to=smc.models.smc_review_evidence_upload_path)),
                ('original_name', models.CharField(max_length=255)),
                ('content_type', models.CharField(max_length=32)),
                ('size_bytes', models.PositiveIntegerField()),
                ('caption', models.CharField(blank=True, max_length=240)),
                ('uploaded_at', models.DateTimeField(auto_now_add=True)),
                ('review', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='evidence', to='smc.smcreview')),
            ],
            options={'ordering': ['-uploaded_at']},
        ),
        migrations.AddIndex(
            model_name='smcreviewevidence',
            index=models.Index(fields=['review', 'uploaded_at'], name='smc_evidence_review_idx'),
        ),
    ]
