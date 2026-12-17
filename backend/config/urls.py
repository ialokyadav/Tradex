from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('market.urls')),
    path('api/smc/', include('smc.urls')),
    path('api/options/', include('ai_options.urls')),
    path('api/local-ai/', include('local_ai.urls')),
]
