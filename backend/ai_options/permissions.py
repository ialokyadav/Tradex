from django.conf import settings
from rest_framework.permissions import BasePermission


class IsBrokerAccountUser(BasePermission):
    """Restrict the shared server-side broker token to explicitly trusted users."""

    message = 'This TradeX account is not authorized to access the configured Upstox account.'

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.is_staff or user.is_superuser:
            return True
        allowed = getattr(settings, 'TRADEX_BROKER_API_ALLOWED_USERS', set())
        return user.get_username().strip().lower() in allowed
