from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('ai_options', '0010_riskpreset'),
    ]

    operations = [
        migrations.CreateModel(
            name='StrategyRiskBudget',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('strategy_id', models.CharField(max_length=48)),
                ('risk_percent', models.DecimalField(decimal_places=2, default=1.0, max_digits=5)),
                ('max_daily_loss', models.DecimalField(blank=True, decimal_places=2, max_digits=16, null=True)),
                ('max_open_trades', models.PositiveSmallIntegerField(blank=True, null=True)),
                ('enabled', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='tradex_strategy_risk_budgets', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['strategy_id']},
        ),
        migrations.AddConstraint(
            model_name='strategyriskbudget',
            constraint=models.UniqueConstraint(fields=('user', 'strategy_id'), name='uniq_user_strategy_risk_budget'),
        ),
        migrations.AddIndex(
            model_name='strategyriskbudget',
            index=models.Index(fields=['user', 'strategy_id'], name='strategy_budget_user_idx'),
        ),
    ]
