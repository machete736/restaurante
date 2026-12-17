from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

from restaurante import iconos
from restaurante.views import acceso

urlpatterns = [
    path('admin/', admin.site.urls),
    path('cuentas/login/', acceso.Ingreso.as_view(), name='login'),
    path('cuentas/logout/', acceso.salir, name='logout'),
    # Íconos (PC, celular, tableta) y manifiesto de cada sucursal, sacados de su logo
    path('pwa/manifest.json', iconos.manifiesto, name='pwa_manifiesto'),
    path('pwa/<int:sucursal_id>/manifest.json', iconos.manifiesto, name='pwa_manifiesto_sucursal'),
    path('pwa/<int:sucursal_id>/<str:nombre>', iconos.icono, name='pwa_icono_sucursal'),
    path('pwa/<str:nombre>', iconos.icono, name='pwa_icono'),
    path('', include('restaurante.urls')),
    path('<slug:slug>/', acceso.ingreso_empresa, name='ingreso_empresa'),  # al final: login de cada empresa
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)  # solo actúa con DEBUG; en la nube sirve el hosting

if not settings.DEBUG:
    # En producción (Railway) Django entrega los logos y las fotos del volumen, que son públicos de todas formas.
    # Va antes de la ruta /<slug>/ de cada empresa.
    urlpatterns.insert(0, re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}))
