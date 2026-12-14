from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('ai_options', '0013_savedoptionsscan'),
    ]

    operations = [
        migrations.AddField(
            model_name='optiontrade',
            name='tags',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='optiontrade',
            name='review_status',
            field=models.CharField(
                choices=[('PENDING', 'Pending review'), ('REVIEWED', 'Reviewed')],
                default='PENDING',
                max_length=12,
            ),
        ),
        migrations.AddField(
            model_name='optiontrade',
            name='review_notes',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='optiontrade',
            name='paper_signal',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='journal_trades',
                to='ai_options.papersignal',
            ),
        ),
    ]
