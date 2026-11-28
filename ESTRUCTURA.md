# Estructura del proyecto

Cada área del restaurante tiene su archivo en **modelos**, **vistas**, **formularios**, **plantillas** y
**tests**, siempre con el mismo nombre. Si buscas "algo de caja", está en los archivos `caja`.

```
Restautante/
├── core/                         Configuración de Django (settings.py, urls.py)
├── restaurante/                  La aplicación
│   ├── tenant.py                 Multi-tenant: sucursal activa y managers que filtran solos por sucursal
│   ├── middleware.py             Activa la sucursal del usuario en cada request
│   ├── cobros.py                 Registrar cobros (caja, venta rápida y QR usan el mismo código)
│   ├── stock.py                  Movimientos de stock y descuento de insumos al cobrar
│   ├── siat.py                   Facturación SIN: SOAP, CUIS/CUFD, CUF, XML, envío, anulación, sincronización
│   ├── pagos_qr.py               Leer avisos del banco por IMAP, verificar firma y emparejar con cobros QR
│   ├── models/                   Datos (qué se guarda)
│   │   ├── facturacion.py        DatosFacturacion (SIAT de la sucursal), Cufd, Catalogo, Factura
│   │   ├── inventario.py         Insumo, RecetaLinea, Existencia (stock por sucursal), Movimiento (kárdex)
│   │   ├── qr.py                 CuentaCorreo (Gmail de la sucursal), CobroQR (en espera), CorreoLeido
│   │   ├── saas.py               Plan, Empresa (cliente, entra por /<slug>/), Sucursal, Perfil (usuario → empresa/sucursales)
│   │   ├── carta.py              Categoria, Plato (con foto)
│   │   ├── mesas.py              Mesa
│   │   ├── reservas.py           Reserva
│   │   ├── pedidos.py            Pedido, PedidoItem, Pago
│   │   ├── caja.py               Turno (corte de caja), Egreso (sueldos, compras, servicios...)
│   │   ├── configuracion.py      Configuracion de cada sucursal: nombre, logo, moneda, colores, datos del recibo
│   │   └── validadores.py        Solo letras, teléfono, tamaño y reducción de fotos
│   ├── views/                    Pantallas (qué hace cada botón)
│   │   ├── comun.py              Roles (por sucursal) y permisos, pantalla de inicio
│   │   ├── acceso.py             Login de cada empresa, salir, elegir / cambiar de sucursal
│   │   ├── plataforma.py         Panel del dueño del SaaS: empresas, sucursales, planes
│   │   ├── mesas.py              Salón del mesero + gestión de mesas
│   │   ├── pedidos.py            Tomar pedido (agrupa platos iguales, apartado para llevar), cocina, liberar mesa
│   │   ├── cocina.py             Comandas, aviso con sonido, "listo"
│   │   ├── entregas.py           Tablero de delivery / para llevar (preparando → listo → en camino → entregado)
│   │   ├── reservas.py           Agenda de reservas, llegada del cliente
│   │   ├── caja.py               Cobrar (también por partes), recibo, turnos, corte
│   │   ├── venta.py              Venta rápida de mostrador (tocar productos → cobrar → recibo)
│   │   ├── facturacion.py        Configurar SIN, emitir al cobrar, ver/imprimir, anular, reenviar, lista
│   │   ├── inventario.py         Inventario, insumos, kárdex y recetas de los platos
│   │   ├── qr.py                 Pantalla de espera del QR, confirmar/cancelar, configurar el Gmail
│   │   ├── egresos.py            Egresos con filtros y exportación
│   │   ├── reportes.py           Reportes por periodo + exportar a Excel (CSV)
│   │   ├── configuracion.py      Pantalla de configuración
│   │   ├── dashboard.py          Resumen del administrador
│   │   ├── usuarios.py           Gestión de usuarios y roles
│   │   └── carta.py              Gestión de platos y categorías
│   ├── forms/                    Formularios y sus validaciones (mismos nombres que views/)
│   ├── templatetags/restaurante.py  Enlaces de WhatsApp (con código de país y aviso prellenado)
│   ├── templates/
│   │   ├── base.html             Menú lateral, barra superior, notificaciones, "abrir caja"
│   │   ├── _campo.html           Cómo se dibuja un campo de formulario
│   │   ├── _barras.html, _columnas.html, _filtro_fechas.html   Gráficos y filtro de periodo reutilizables
│   │   └── restaurante/
│   │       ├── acceso/           elegir_sucursal.html
│   │       ├── venta/            venta.html (venta rápida)
│   │       ├── qr/               esperar.html, configurar.html
│   │       ├── facturacion/      configurar.html, lista.html, factura.html, _cliente.html
│   │       ├── inventario/       inventario.html, insumo_form.html, kardex.html, receta.html
│   │       ├── plan_no_incluye.html  Aviso cuando el plan no tiene una función
│   │       ├── plataforma/       panel.html, form.html, planes.html
│   │       ├── mesas/            salon.html, gestion.html, form.html, dibujos SVG de mesas
│   │       ├── pedidos/          detalle.html, nuevo.html, comanda.html, _acciones.html, _item.html, _cliente.html
│   │       ├── entregas/         tablero.html
│   │       ├── reservas/         agenda.html, form.html
│   │       ├── cocina/           cocina.html, _comandas.html
│   │       ├── caja/             caja.html, cobrar.html, recibo.html, cerrar_turno.html, corte.html, turnos.html
│   │       ├── egresos/          egresos.html
│   │       ├── reportes/         reportes.html
│   │       ├── configuracion/    configuracion.html
│   │       ├── usuarios/         lista.html, form.html
│   │       ├── carta/            platos.html, plato_form.html
│   │       └── dashboard/        dashboard.html
│   ├── static/
│   │   ├── vendor/               Bootstrap e íconos (copiados: no dependen de internet)
│   │   └── restaurante/          sonido.js (avisos sonoros)
│   ├── tests/                    test_pedidos.py, test_cocina.py, test_caja.py, test_gestion.py, test_reportes.py, test_entregas_reservas.py, test_humo.py, test_multitenant.py, test_venta_planes.py, test_pagos_qr.py, test_inventario.py, test_facturacion.py
│   ├── migrations/               Historial de cambios de la base de datos (no editar a mano)
│   ├── fixtures/demo.json        Carta y mesas de ejemplo
│   ├── admin.py                  "Admin avanzado" de Django
│   ├── urls.py                   Todas las direcciones, agrupadas por área
│   ├── context_processors.py     Datos disponibles en todas las pantallas (roles, nombre del local)
│   └── signals.py                Al iniciar sesión: ofrecer abrir la caja
├── SPEC.md                       Qué hace el sistema y decisiones tomadas
├── DESPLIEGUE.md                 Cómo subirlo a la nube
└── ESTRUCTURA.md                 Este archivo
```

## Dónde tocar para...

| Quiero... | Archivo |
|---|---|
| Cambiar nombre, logo, moneda, colores, ciudad, datos del recibo | Pantalla **Configuración** (menú lateral, solo administrador) |
| Cambiar cómo se ve una mesa | `templates/restaurante/mesas/_mesa_svg.html` |
| Cambiar el recibo impreso | `templates/restaurante/caja/recibo.html` |
| Cambiar el sonido de cocina | `static/restaurante/sonido.js` |
| Agregar un tipo de egreso | `models/caja.py` → `Egreso.Categoria` (y crear migración) |
| Agregar un reporte | `views/reportes.py` + `templates/restaurante/reportes/reportes.html` |
| Agregar un método de pago | `models/pedidos.py` → `MetodoPago` |

## Comandos

```
venv\Scripts\activate
python manage.py runserver          # abrir http://127.0.0.1:8000
python manage.py test               # correr las pruebas
python manage.py makemigrations     # después de cambiar un modelo
python manage.py migrate            # aplicar cambios a la base de datos
```
