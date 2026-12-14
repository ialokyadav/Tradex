from django.conf import settings
from django.db import models

class WatchlistItem(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='watchlist_items')
    symbol = models.CharField(max_length=24)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['user', 'symbol'], name='unique_user_watchlist_symbol')]

    def __str__(self):
        return f'{self.user_id}:{self.symbol}'

class JournalEntry(models.Model):
    LONG = 'LONG'
    SHORT = 'SHORT'
    DIRECTIONS = [(LONG, 'Long'), (SHORT, 'Short')]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='journal_entries')
    symbol = models.CharField(max_length=24)
    direction = models.CharField(max_length=5, choices=DIRECTIONS, default=LONG)
    entry_price = models.DecimalField(max_digits=14, decimal_places=4)
    exit_price = models.DecimalField(max_digits=14, decimal_places=4)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def points(self):
        delta = self.exit_price - self.entry_price
        return delta if self.direction == self.LONG else -delta

    def __str__(self):
        return f'{self.symbol} {self.direction} ({self.created_at:%Y-%m-%d})'
