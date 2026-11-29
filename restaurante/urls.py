from django.urls import path

from .views import acceso, caja, carta, cocina, comun, configuracion, dashboard, egresos, entregas, facturacion, inventario, mesas, pedidos, plataforma, qr, reportes, reservas, usuarios, venta

urlpatterns = [
    path('', comun.inicio, name='inicio'),
    path('dashboard/', dashboard.dashboard, name='dashboard'),
    path('sucursal/', acceso.elegir_sucursal, name='elegir_sucursal'),
    path('sucursal/cambiar/', acceso.cambiar_sucursal, name='cambiar_sucursal'),

    # Panel del dueño del SaaS
    path('plataforma/', plataforma.panel, name='plataforma'),
    path('plataforma/empresas/nueva/', plataforma.empresa_nueva, name='empresa_nueva'),
    path('plataforma/empresas/<int:pk>/', plataforma.empresa_editar, name='empresa_editar'),
    path('plataforma/empresas/<int:empresa_pk>/sucursal/', plataforma.sucursal_form, name='sucursal_nueva'),
    path('plataforma/sucursales/<int:pk>/', plataforma.sucursal_form, name='sucursal_editar'),
    path('plataforma/planes/', plataforma.planes, name='planes'),
    path('plataforma/planes/<int:pk>/', plataforma.planes, name='plan_editar'),
    path('plataforma/salir-de-sucursal/', plataforma.salir_de_sucursal, name='salir_de_sucursal'),

    # Salón y pedidos
    path('mesas/', mesas.salon, name='mesas'),
    path('mesas/<int:mesa_id>/abrir/', mesas.abrir_pedido, name='abrir_pedido'),
    path('pedidos/nuevo/', pedidos.nuevo, name='nuevo_pedido'),
    path('pedidos/<int:pk>/', pedidos.detalle, name='pedido'),
    path('pedidos/<int:pk>/agregar/', pedidos.agregar_item, name='agregar_item'),
    path('pedidos/<int:pk>/enviar/', pedidos.enviar_a_cocina, name='enviar_a_cocina'),
    path('pedidos/<int:pk>/entregado/', pedidos.marcar_entregado, name='marcar_entregado'),
    path('pedidos/<int:pk>/liberar/', pedidos.liberar, name='liberar'),
    path('pedidos/<int:pk>/mover/', pedidos.mover_mesa, name='mover_mesa'),
    path('pedidos/<int:pk>/comanda/', pedidos.comanda, name='comanda'),

    # Delivery y para llevar
    path('entregas/', entregas.tablero, name='entregas'),
    path('entregas/<int:pk>/salir/', entregas.salir, name='entrega_salir'),
    path('entregas/repartidores/', entregas.repartidores, name='repartidores'),
    path('entregas/repartidores/nuevo/', entregas.repartidor_form, name='repartidor_nuevo'),
    path('entregas/repartidores/<int:pk>/', entregas.repartidor_form, name='repartidor_editar'),
    path('entregas/repartidores/<int:pk>/pagar/', entregas.repartidor_pagar, name='repartidor_pagar'),
    path('entregas/<int:pk>/entregar/', entregas.entregar, name='entrega_entregar'),

    # Reservas
    path('reservas/', reservas.agenda, name='reservas'),
    path('reservas/nueva/', reservas.formulario, name='reserva_nueva'),
    path('reservas/<int:pk>/', reservas.formulario, name='reserva_editar'),
    path('reservas/<int:pk>/estado/', reservas.cambiar_estado, name='reserva_estado'),
    path('items/<int:pk>/cantidad/', pedidos.cambiar_cantidad, name='cambiar_cantidad'),

    # Cocina
    path('cocina/', cocina.cocina, name='cocina'),
    path('cocina/estado/', cocina.estado, name='cocina_estado'),
    path('cocina/<int:pk>/listo/', cocina.marcar_listo, name='marcar_listo'),

    # Caja
    path('caja/', caja.caja, name='caja'),
    path('caja/venta/', venta.venta, name='venta'),
    path('caja/qr/<int:pk>/', qr.esperar, name='qr_esperar'),
    path('caja/qr/<int:pk>/estado/', qr.estado, name='qr_estado'),
    path('caja/qr/<int:pk>/confirmar/', qr.confirmar, name='qr_confirmar'),
    path('caja/qr/<int:pk>/cancelar/', qr.cancelar, name='qr_cancelar'),
    path('caja/<int:pk>/cobrar/', caja.cobrar, name='cobrar'),
    path('caja/<int:pk>/anular/', caja.anular, name='anular'),
    path('caja/recibo/<int:pk>/', caja.recibo, name='recibo'),
    path('caja/turno/abrir/', caja.abrir_turno, name='abrir_turno'),
    path('caja/turno/cerrar/', caja.cerrar_turno, name='cerrar_turno'),
    path('caja/corte/<int:pk>/', caja.corte, name='corte'),
    path('caja/egresos/', egresos.egresos, name='egresos'),
    path('caja/egresos/<int:pk>/borrar/', egresos.egreso_borrar, name='egreso_borrar'),

    # Inventario y recetas
    path('inventario/', inventario.inventario, name='inventario'),
    path('inventario/compra/', inventario.compra, name='inventario_compra'),
    path('inventario/conteo/', inventario.conteo, name='inventario_conteo'),
    path('inventario/lista-de-compras/', inventario.lista_compras, name='lista_compras'),
    path('inventario/proveedores/', inventario.proveedores, name='proveedores'),
    path('inventario/proveedores/nuevo/', inventario.proveedor_form, name='proveedor_nuevo'),
    path('inventario/proveedores/<int:pk>/', inventario.proveedor, name='proveedor'),
    path('inventario/proveedores/<int:pk>/editar/', inventario.proveedor_form, name='proveedor_editar'),
    path('inventario/insumos/nuevo/', inventario.insumo_form, name='insumo_nuevo'),
    path('inventario/insumos/<int:pk>/', inventario.insumo_form, name='insumo_editar'),
    path('inventario/insumos/<int:pk>/kardex/', inventario.kardex, name='kardex'),
    path('inventario/insumos/<int:pk>/desactivar/', inventario.insumo_desactivar, name='insumo_desactivar'),
    path('gestion/platos/<int:plato_pk>/receta/', inventario.receta, name='receta'),

    # Facturación (SIN)
    path('facturas/', facturacion.lista, name='facturas'),
    path('facturas/<int:pk>/', facturacion.ver, name='factura'),
    path('facturas/<int:pk>/anular/', facturacion.anular, name='factura_anular'),
    path('facturas/contingencia/enviar/', facturacion.enviar_contingencia, name='contingencia_enviar'),
    path('caja/recibo/<int:pk>/facturar/', facturacion.facturar_pago, name='facturar_pago'),
    path('configuracion/facturacion/', facturacion.configurar, name='facturacion_configurar'),

    # Administración
    path('reportes/', reportes.reportes, name='reportes'),
    path('configuracion/', configuracion.configuracion, name='configuracion'),
    path('configuracion/pagos-qr/', qr.configurar, name='qr_configurar'),
    path('gestion/turnos/', caja.turnos, name='turnos'),
    path('gestion/usuarios/', usuarios.lista, name='usuarios'),
    path('gestion/usuarios/nuevo/', usuarios.formulario, name='usuario_nuevo'),
    path('gestion/usuarios/<int:pk>/', usuarios.formulario, name='usuario_editar'),
    path('gestion/usuarios/<int:pk>/eliminar/', usuarios.eliminar, name='usuario_eliminar'),
    path('gestion/mesas/', mesas.gestion, name='mesas_gestion'),
    path('gestion/mesas/nueva/', mesas.formulario, name='mesa_nueva'),
    path('gestion/mesas/<int:pk>/', mesas.formulario, name='mesa_editar'),
    path('gestion/platos/', carta.platos, name='platos_gestion'),
    path('gestion/platos/nuevo/', carta.plato_form, name='plato_nuevo'),
    path('gestion/platos/<int:pk>/', carta.plato_form, name='plato_editar'),
    path('gestion/platos/<int:pk>/disponible/', carta.plato_disponible, name='plato_disponible'),
    path('gestion/categorias/nueva/', carta.categoria_crear, name='categoria_crear'),
]
