from django.contrib import admin
from django.utils.html import format_html

from .models import Categoria, Egreso, Mesa, Pago, Pedido, PedidoItem, Plato, Turno


@admin.register(Categoria)
class CategoriaAdmin(admin.ModelAdmin):
    list_display = ['nombre', 'orden']
    list_editable = ['orden']


@admin.register(Plato)
class PlatoAdmin(admin.ModelAdmin):
    list_display = ['miniatura', 'nombre', 'categoria', 'precio', 'disponible']
    list_display_links = ['miniatura', 'nombre']
    list_editable = ['precio', 'disponible']
    list_filter = ['categoria', 'disponible']
    search_fields = ['nombre']

    @admin.display(description='Foto')
    def miniatura(self, obj):
        if not obj.imagen:
            return '—'
        return format_html('<img src="{}" style="width:48px;height:48px;object-fit:cover;border-radius:8px">', obj.imagen.url)


@admin.register(Mesa)
class MesaAdmin(admin.ModelAdmin):
    list_display = ['numero', 'capacidad', 'activa']
    list_editable = ['activa']


class PedidoItemInline(admin.TabularInline):
    model = PedidoItem
    extra = 0
    autocomplete_fields = ['plato']
    readonly_fields = ['precio_unitario', 'subtotal', 'enviado_en', 'pago']


class PagoInline(admin.TabularInline):
    model = Pago
    extra = 0
    can_delete = False
    readonly_fields = ['metodo', 'monto', 'costo_envio', 'recibido', 'turno', 'creado']

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Pedido)
class PedidoAdmin(admin.ModelAdmin):
    list_display = ['id', 'tipo', 'mesa', 'cliente', 'estado', 'total', 'creado']
    list_filter = ['estado', 'tipo', 'creado']
    search_fields = ['cliente', 'telefono']
    inlines = [PedidoItemInline, PagoInline]
    readonly_fields = ['total', 'creado', 'actualizado', 'cerrado_en']

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('mesa').prefetch_related('items')


@admin.register(Turno)
class TurnoAdmin(admin.ModelAdmin):
    list_display = ['id', 'cajero', 'abierto_en', 'cerrado_en', 'monto_inicial', 'monto_contado']
    list_filter = ['cajero']


@admin.register(Egreso)
class EgresoAdmin(admin.ModelAdmin):
    list_display = ['fecha', 'categoria', 'descripcion', 'monto', 'metodo', 'empleado', 'proveedor', 'registrado_por']
    list_filter = ['categoria', 'metodo', 'fecha']
