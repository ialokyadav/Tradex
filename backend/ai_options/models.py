from django.conf import settings
from django.db import models

class SmartAlert(models.Model):
    PRICE = 'PRICE'
    OPTION_PREMIUM = 'OPTION_PREMIUM'
    PCR = 'PCR'
    OI = 'OI'
    IV = 'IV'
    ALERT_TYPES = [(PRICE,'Underlying price'),(OPTION_PREMIUM,'Option premium'),(PCR,'Put/call ratio'),(OI,'Open interest'),(IV,'Implied volatility')]
    ABOVE = 'ABOVE'
    BELOW = 'BELOW'
    OPERATORS = [(ABOVE,'Above'),(BELOW,'Below')]
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE,related_name='tradex_options_alerts')
    symbol = models.CharField(max_length=24,default='NIFTY')
    alert_type = models.CharField(max_length=20,choices=ALERT_TYPES)
    operator = models.CharField(max_length=8,choices=OPERATORS)
    threshold = models.DecimalField(max_digits=18,decimal_places=6)
    provider = models.CharField(max_length=12,choices=[('upstox','Upstox'),('yahoo','Yahoo Finance')],default='upstox')
    option_type = models.CharField(max_length=2,choices=[('CE','Call'),('PE','Put')],blank=True)
    strike = models.DecimalField(max_digits=12,decimal_places=2,null=True,blank=True)
    instrument_key = models.CharField(max_length=120,blank=True)
    is_active = models.BooleanField(default=True)
    last_value = models.DecimalField(max_digits=18,decimal_places=6,null=True,blank=True)
    triggered_at = models.DateTimeField(null=True,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
