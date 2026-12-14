from rest_framework import serializers
from .models import JournalEntry, WatchlistItem

class WatchlistSerializer(serializers.ModelSerializer):
    class Meta:
        model = WatchlistItem
        fields = ['id', 'symbol', 'created_at']
        read_only_fields = ['id', 'created_at']

class JournalEntrySerializer(serializers.ModelSerializer):
    points = serializers.DecimalField(max_digits=14, decimal_places=4, read_only=True)

    class Meta:
        model = JournalEntry
        fields = ['id', 'symbol', 'direction', 'entry_price', 'exit_price', 'points', 'notes', 'created_at']
        read_only_fields = ['id', 'points', 'created_at']

    def validate_symbol(self, value):
        value = value.strip().upper()
        if not value or len(value) > 24:
            raise serializers.ValidationError('Enter a valid symbol.')
        return value
