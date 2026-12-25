from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from api.metrics import metrics_view

urlpatterns = [
    path('admin/', admin.site.urls),
    path('metrics', metrics_view),
    path('accounts/', include('allauth.urls')),
    path('_allauth/', include('allauth.headless.urls')),
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema')),
    path('api/proctor/', include('proctoring.urls')),
    path('api/integrations/', include('integrations.urls')),
    path('api/', include('accounts.urls')),
    path('api/', include('api.urls')),
]
