from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from restaurante.views import acceso

urlpatterns = [
    path('admin/', admin.site.urls),
    path('cuentas/login/', acceso.Ingreso.as_view(), name='login'),
    path('cuentas/logout/', acceso.salir, name='logout'),
    path('', include('restaurante.urls')),
    path('<slug:slug>/', acceso.ingreso_empresa, name='ingreso_empresa'),  # al final: login de cada empresa
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)  # solo actúa con DEBUG; en la nube sirve el hosting
