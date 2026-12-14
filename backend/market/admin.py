from django.contrib import admin
from .models import JournalEntry, WatchlistItem

@admin.register(WatchlistItem)
class WatchlistItemAdmin(admin.ModelAdmin):
    list_display = ('user', 'symbol', 'created_at')
    search_fields = ('user__username', 'symbol')

@admin.register(JournalEntry)
class JournalEntryAdmin(admin.ModelAdmin):
    list_display = ('user', 'symbol', 'direction', 'entry_price', 'exit_price', 'created_at')
    search_fields = ('user__username', 'symbol')
