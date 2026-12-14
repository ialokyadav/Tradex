from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name='SmartAlert',
            fields=[
                ('id',models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name='ID')),
                ('symbol',models.CharField(default='NIFTY',max_length=24)),
                ('alert_type',models.CharField(choices=[('PRICE','Underlying price'),('OPTION_PREMIUM','Option premium'),('PCR','Put/call ratio'),('OI','Open interest'),('IV','Implied volatility')],max_length=20)),
                ('operator',models.CharField(choices=[('ABOVE','Above'),('BELOW','Below')],max_length=8)),
                ('threshold',models.DecimalField(decimal_places=6,max_digits=18)),
                ('provider',models.CharField(choices=[('upstox','Upstox'),('yahoo','Yahoo Finance')],default='upstox',max_length=12)),
                ('option_type',models.CharField(blank=True,choices=[('CE','Call'),('PE','Put')],max_length=2)),
                ('strike',models.DecimalField(blank=True,decimal_places=2,max_digits=12,null=True)),
                ('instrument_key',models.CharField(blank=True,max_length=120)),
                ('is_active',models.BooleanField(default=True)),
                ('last_value',models.DecimalField(blank=True,decimal_places=6,max_digits=18,null=True)),
                ('triggered_at',models.DateTimeField(blank=True,null=True)),
                ('created_at',models.DateTimeField(auto_now_add=True)),
                ('user',models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,related_name='tradex_options_alerts',to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering':['-created_at']},
        ),
    ]
