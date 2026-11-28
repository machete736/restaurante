from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('cuentas/login/', auth_views.LoginView.as_view(), name='login'),
    path('cuentas/logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('', include('restaurante.urls')),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)  # solo actúa con DEBUG; en la nube sirve el hosting
