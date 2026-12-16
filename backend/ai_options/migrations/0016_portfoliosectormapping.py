from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('ai_options', '0015_optiontradeevidence'),
    ]

    operations = [
        migrations.CreateModel(
            name='PortfolioSectorMapping',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('symbol', models.CharField(max_length=32)),
                ('sector', models.CharField(max_length=64)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('user', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='tradex_portfolio_sector_mappings',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={'ordering': ['symbol']},
        ),
        migrations.AddConstraint(
            model_name='portfoliosectormapping',
            constraint=models.UniqueConstraint(
                fields=('user', 'symbol'),
                name='uniq_user_portfolio_sector_symbol',
            ),
        ),
    ]
