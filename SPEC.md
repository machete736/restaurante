# Spec: Sistema de Restaurante

## Decisiones confirmadas

1. App web interna para el personal (no para clientes ni delivery), un solo local.
2. Bolivia: zona horaria `America/La_Paz`, moneda **Bs** (bolivianos), idioma español.
3. Meseros usan **celular y a veces tablet** → todas las pantallas responsive (Bootstrap 5).
4. **Se paga por pedido completo**, sin dividir la cuenta.
5. Comprobante: **recibo simple** en impresora **térmica**, partido en dos: copia **cliente** (con precios
   y cambio) + corte + copia **cocina** (sin precios). Factura electrónica (SIN) más adelante.
   Un pedido pagado (recibo entregado) **no se puede anular**.
8. Sin propina. En efectivo el sistema **calcula el cambio**.
   Delivery: se cobra el **costo de envío (recorrido)** aparte; caja lo ingresa al cobrar.
   Cocina puede **imprimir cada comanda** desde su pantalla (útil para pedidos en mesa).
9. Tipos de pedido: **mesa, para llevar, delivery** (este último con teléfono y dirección obligatorios).
10. Se instala en **una PC del local**; meseros y cocina entran por WiFi desde celular/tablet.
    Bootstrap va copiado en `restaurante/static/vendor/` → funciona sin internet.
11. Frontend: **plantillas de Django + Bootstrap**, sin React (ver decisión abajo).
12. **En la nube** (PythonAnywhere, ver `DESPLIEGUE.md`): funciona desde cualquier celular/tablet aunque
    la PC esté apagada. Configuración por variables de entorno (`DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, ...).
13. Interfaz: **menú lateral izquierdo** (en celular se abre con ☰). **Dashboard** para el administrador.
    Mesas dibujadas con sillas según capacidad y color por estado (libre / ocupada / platos listos).
    Platos con **foto** (se reduce a 800 px al subirla); en el pedido, **tocar la foto agrega 1 unidad**.
14. Barra superior + menú lateral **plegable** (solo iconos; se recuerda). Gestión propia de
    **usuarios, mesas, platos/categorías** (el admin de Django queda como "Admin avanzado").
15. **Turnos de caja**: para cobrar hay que abrir turno (efectivo inicial). Al cerrar se cuenta el
    efectivo y se imprime el **corte**: recaudado por método, efectivo esperado y diferencia.
16. Cliente sin nombre → se guarda **"Sin nombre"**. Delivery muestra la dirección en **Google Maps**
    (se agrega `RESTAURANTE_CIUDAD` a la búsqueda).
17. Validación: nombres de personas **solo letras**; teléfono, cantidades, mesas y montos **solo números**
    (se filtra al escribir y el servidor vuelve a validar).
18. Al **iniciar sesión**, quien tiene rol Caja y no tiene la caja abierta ve un aviso para **abrirla**.
19. **Pagos parciales**: un pedido puede cobrarse varias veces (antes, durante o después de consumir).
    Cada cobro es un `Pago` con su recibo; el pedido de mesa sigue abierto hasta **liberar la mesa**
    (opción al cobrar, o botón). Pedidos sin mesa se cierran solos al quedar sin saldo.
20. Desde una mesa: **"Para llevar aparte"** crea un pedido para llevar vinculado, que se cobra por separado.
21. **Egresos**: pago a empleado (con empleado), compras, servicios, otros. Si salen del efectivo de la
    caja se descuentan del efectivo esperado del corte.
22. **Cocina con sonido**: campana al llegar un pedido (consulta cada 5 s), comandas en verde/naranja/rojo
    según la espera. El salón avisa con sonido cuando hay platos listos.
23. Código organizado en carpetas por área (ver `ESTRUCTURA.md`).
24. **Para llevar en la misma cuenta**: en una mesa se elige "Para servir aquí" o "Para llevar"; los
    platos para llevar van en un apartado del mismo pedido y se cobran juntos (recibo y cocina los marcan).
    Se eliminó el pedido "para llevar aparte".
25. **Platos iguales se agrupan** (1× → 2× → 3×) si son el mismo plato, nota y apartado, y aún no se
    enviaron ni pagaron. Botones − / + para corregir.
26. Cada plato muestra **Pagado / No pagado**; al pagarse va solo a cocina.
27. **Reportes** (administrador): ventas, egresos, utilidad, por día/hora, método, tipo, mesero, cajero,
    platos y categorías; periodo configurable; exportación a Excel (CSV `;` y coma decimal).
28. **Egresos detallados**: 11 tipos, fecha, cómo se pagó (efectivo de caja, efectivo, QR, transferencia,
    tarjeta), proveedor, N° de comprobante, foto del comprobante; filtros y exportación.
29. **Configuración** (administrador): nombre, logo, moneda, colores, ciudad, dirección/teléfono/NIT del
    recibo, mensaje del recibo y minutos de alerta de cocina. Se quitó "Admin avanzado" del menú
    (sigue en `/admin/` solo para emergencias).
30. **Dashboard** renovado: saludo, comparación con ayer a la misma hora, alertas (comandas demoradas,
    platos sin enviar), ventas por hora / 7 días, mapa del salón en vivo, cocina y entregas, reservas
    próximas, cajas abiertas, más vendidos y últimos cobros. Se refresca cada minuto.
31. **Delivery y para llevar**: tablero por etapas (nuevo, preparando, listo, en camino, entregado),
    hora de entrega, repartidor, botón WhatsApp con aviso prellenado ("listo" / "en camino").
    Se puede **pegar la ubicación** que el cliente manda por WhatsApp: si trae coordenadas se muestra el
    punto exacto y "Cómo llegar"; si es un enlace corto se abre tal cual.
32. **Cambiar de mesa**: el pedido (platos, cocina y pagos) pasa a una mesa libre.
33. **Reservas**: agenda por día con semana, mesa opcional (valida capacidad y choques de ±2 h),
    estados pendiente/confirmada/llegó/no vino/cancelada; "Llegó" abre la mesa. El salón marca en
    ámbar las mesas reservadas en las próximas 2 horas.
34. **Modo de cocina** (Configuración): en el sistema (pantalla; recibo solo cliente), ticket impreso
    (al enviar se imprime la comanda; recibo en 2 copias) o ambos.
35. **Una sola caja abierta** (hay una caja física): la abre un usuario; los demás con rol Caja cobran en
    ella (cada cobro guarda quién cobró y el corte lo desglosa); solo quien la abrió o un administrador
    la cierra. Un egreso "efectivo de la caja" no puede superar el efectivo que hay en ella.
36. Revisión de errores: prueba de humo que recorre todas las pantallas y botones con cada rol
    (`tests/test_humo.py`) y un test de regresión por cada error corregido.
37. **SaaS multi-tenant** (una sola base, columna `sucursal`): Empresa (cliente) → Sucursales. Cada sucursal tiene sus
    mesas, caja, pedidos, reservas, egresos, configuración y personal; la **carta es de la empresa**. Los datos se
    filtran solos por la sucursal activa (`tenant.py` + `middleware.py`) y `tests/test_multitenant.py` verifica que
    ninguna sucursal vea ni abra por id datos de otra.
38. **Ingreso**: cada empresa entra por `/<slug>/` (su logo y colores), sin comprar dominio. Usuario único en todo el
    sistema (ej. `juan.donpepe`). Empresa suspendida: nadie entra y las sesiones abiertas se cierran.
39. **Roles por sucursal**: grupo Administrador / Mesero / Cocina / Caja. El **dueño** de la empresa entra a todas sus
    sucursales y cambia desde la barra superior. `is_superuser` = **dueño del SaaS** (panel `/plataforma/`), que puede
    "Entrar" a cualquier sucursal para dar soporte o crear usuarios.
40. **Planes** (editables en el panel): Emprendedor 150 Bs (1 usuario, sin mesas), Estándar 200 Bs (5 usuarios, mesas,
    inventario, reportes avanzados), Avanzado 250 Bs (ilimitado + facturación). El plan es **por sucursal**; el dueño
    del SaaS lo sube o baja. Al bajar no se borra nada. El límite cuenta usuarios activos (sin el dueño).
    Crear/editar usuarios: el dueño del SaaS siempre; el administrador si el plan lo incluye o si se lo habilitan.
41. **Qué incluye cada plan** (`@requiere('mesas')` en las vistas, menú y dashboard según `plan_suc`): sin "mesas" no hay
    salón, mesas del salón, delivery/para llevar, reservas ni pantalla de cocina (403 "no incluido en tu plan").
    Reportes básicos: ventas, método de pago, más vendidos y egresos; los avanzados suman horas pico, por mesero,
    cajero, tipo y categoría, y exportar a Excel. Al bajar de plan lo que quedó abierto se puede seguir cobrando.
42. **Venta rápida** (todos los planes, rol Caja): tocar productos → cobrar → recibo, en una pantalla. Crea un pedido
    tipo "Venta rápida" ya cerrado con un solo cobro; opcional "enviar a cocina" (si el plan tiene cocina); sin
    cocina no imprime comanda. En el plan Emprendedor la cajera entra directo aquí.
43. **Pagos QR automáticos** (sin API del banco): cada sucursal configura en "Pagos QR" su Gmail + contraseña de
    aplicación (guardada cifrada con `cryptography`, clave `CIFRADO_CLAVE` o derivada de SECRET_KEY), los remitentes
    del banco y la imagen de su QR fijo. Al cobrar con QR (caja o venta rápida) se abre una pantalla de espera con el
    monto y un código de 3 cifras para la glosa; consulta el correo por IMAP cada 4 s (máx. 1 lectura / 5 s por
    sucursal, sin procesos de fondo). Se confirma solo si el aviso: es de un remitente permitido, trae firma
    DKIM/DMARC válida según Gmail, llegó después de crear el cobro, tiene el monto exacto y no se usó antes; con dos
    cobros del mismo monto decide el código de la glosa o la cajera elige. Siempre se puede confirmar a mano o
    cancelar. "Guardar y ver últimos correos" muestra cómo se lee cada correo (para conocer el formato del banco).
    Lógica de cobro común en `cobros.py`; lectura y emparejamiento en `pagos_qr.py`.
44. **Inventario y recetas** (planes con `inventario`): insumos y recetas son de la empresa; el stock (con su mínimo)
    y el kárdex son de cada sucursal. Compras (actualizan el costo), mermas y conteo físico (ajuste a lo contado).
    **Se descuenta cuando el plato sale a cocina** (enviar, o cobrar algo aún no enviado) **o al vender en mostrador**
    (`stock.descontar`). **El stock nunca queda negativo** (también lo exige la BD): si falta un insumo, el plato no se
    puede agregar, enviar ni vender, y sale "Sin stock" en las pantallas de venta; una merma no puede superar el stock. Cada plato
    muestra costo y margen; el dashboard avisa los insumos en o bajo su mínimo. La cajera registra movimientos; crear
    insumos y recetas es del administrador. Los decimales aceptan coma ("0,5").
45. **Facturación en línea SIN** (plan Avanzado), modalidad **computarizada en línea**, sector compra-venta, conexión
    directa al SIAT (`siat.py`: SOAP con `apikey: TokenApi <token>`). Cada sucursal carga NIT, razón social, código de
    sistema, sucursal/punto de venta SIN, actividad, producto SIN y **token delegado** (cifrado). Se prueba con el NIT de
    un cliente en el ambiente piloto. **Modo práctica**: emite todo localmente (CUF, XML, QR) marcado "SIN VALIDEZ FISCAL".
    Al cobrar (caja, venta rápida o QR) se marca "Emitir factura" con documento y razón social (vacío = S/N, 0); también
    se puede facturar desde el recibo. CUIS se pide una vez y el CUFD diario se reutiliza. CUF verificado con el ejemplo
    del SIN (módulo 11 + base 16 + código de control). Si el SIN no responde la factura queda "pendiente" y se reenvía;
    si la rechaza se ven sus mensajes; si no hay CUFD se cobra igual sin gastar número. Anulación (solo administrador)
    con motivos del SIN. Catálogos (actividades, productos, leyendas, etc.) se sincronizan desde el SIN.
    **Contingencia**: si el SIN no responde (sin internet o servicio caído) la factura se emite **fuera de línea**
    (tipo de emisión 2 en el CUF) con el último CUFD y queda en un **evento significativo**; al volver la conexión,
    "Enviar al SIN" registra el evento, manda las facturas en un paquete tar.gz y lo valida (las observadas quedan
    rechazadas con su motivo; si el SIN aún valida, se reintenta sin registrar otra vez el evento).
    **Código de producto SIN por plato** (vacío = el general de la sucursal).
    Pendiente: firma digital (modalidad electrónica) y validar contra el WSDL/XSD del piloto con un token real.
47. **Los clientes no ven los planes** (nombres ni precios): ven "función no habilitada / comunícate con el proveedor".
48. **Menú lateral en grupos desplegables**; se abre el grupo de la página actual y los abiertos se recuerdan.
49. **Impresión al cobrar**: el cobro por **QR** imprime solo (recibo o factura) y vuelve a la caja; en **efectivo y
    tarjeta** se muestra el recibo con el botón Imprimir enfocado (Enter). Impresora térmica: navegador con
    `--kiosk-printing` y la térmica como predeterminada (imprime sin diálogo).
50. **Inventario**: compra de varios insumos en una sola pantalla (opcional: anotar el gasto en Egresos como
    "Compras de insumos", con la misma regla de efectivo de la caja), conteo físico de todo a la vez (vacío = no se toca),
    lista de compras (insumos en o bajo su mínimo; se sugiere llegar al doble del mínimo) y "platos que se acaban pronto".
51. **Delivery con repartidores** (propios o externos, sin usuario): al despachar se elige de la lista (muestra cuántos
    lleva cada uno) y el **pago del viaje lo decide el vendedor**. El pedido se le manda por **WhatsApp** (cliente,
    dirección, mapa, lo que lleva, pagado/falta, su pago). **Sin ningún pago del cliente no sale**; el repartidor no cobra.
    Lo que se le debe se paga desde Repartidores y queda en Egresos como "Sueldo / pago a empleado".
52. **Proveedores** (de la empresa): rubro, celular, NIT, notas; las compras quedan ligadas al proveedor (historial y
    gasto del mes) y la lista de compras se agrupa por proveedor con botón "Pedir por WhatsApp".
53. **Tipos de insumo**: ingrediente, **descartable** (en la receta como "solo para llevar": se descuenta solo en
    platos para llevar, delivery o venta rápida marcada "para llevar"; no impide vender para comer en el local) y
    **reventa** (precio de compra + producto de la carta con su precio de venta: muestra la ganancia por unidad).
    Inventario muestra el uso de los últimos 7 días y para cuántos días alcanza.
46. QR de la factura con `segno` (sin internet).
6. Roles: **Mesero, Cocina, Caja** + administrador (ver 39). Sin inventario por ahora.
7. **PostgreSQL** (también en desarrollo; credenciales por variables `DB_*`).

## Objetivo

Que el personal registre la carta, tome pedidos por mesa desde el celular, que cocina vea qué
preparar y que caja cobre e imprima el recibo, sin papel.

## Mapa de capacidades

| Módulo | Responsabilidad | Depende de | Estado |
|---|---|---|---|
| `carta-salon-pedidos` | Categorías, platos, mesas, pedidos con ítems y total | — | ✅ hecho |
| `usuarios-roles` | Grupos Mesero / Cocina / Caja, acceso por rol | — | ✅ hecho |
| `toma-pedidos` | Pantalla de mesas + pedido para el mesero (celular) | los dos anteriores | ✅ hecho |
| `cocina` | Comandas pendientes, marcar "listo" | los dos primeros | ✅ hecho |
| `caja` | Cobrar (efectivo / QR / tarjeta), cambio, anular, recibo doble, cobrado del día | carta-salon-pedidos | ✅ hecho |
| `llevar-delivery` | Pedidos sin mesa, cobro adelantado | carta-salon-pedidos | ✅ hecho |
| `nube` | Despliegue en PythonAnywhere + backups diarios | todo lo anterior | listo para subir (guía) |
| `dashboard` | Ventas hoy/7 días, ticket promedio, más vendidos, por método y tipo | caja | ✅ hecho |
| `reportes` | Rangos de fechas, por mesero, exportar a Excel | dashboard | pendiente |
| `factura-sin` | Facturación electrónica Bolivia | caja | futuro |

## Flujo

```
Mesero: toca mesa libre → se abre pedido → agrega platos (cantidad + nota) → "Enviar a cocina"
Cocina: ve la comanda (se actualiza cada 15 s) → "Listo"
Mesero: ve "listo" en la mesa → recoge → "Entregado"   (puede seguir agregando platos)
Caja:   "Cobrar" → método de pago (+ recibido → cambio) → imprime recibo doble → la mesa queda libre

Para llevar / delivery (cobro adelantado):
Mesero/Caja: "Para llevar" o "Delivery" → datos del cliente → platos
Caja: "Cobrar" → lo no enviado pasa a cocina → imprime cliente + comanda cocina
Cocina lo ve en pantalla aunque ya esté pagado → "Listo" → Mesero "Entregado"
```

## Decisión: ¿React?

No por ahora. El sistema es interno, con pocas pantallas y un solo servidor en la PC del local.
React obligaría a mantener dos proyectos (API con Django REST Framework + app React con Node/Vite),
duplicar validaciones y agregar un paso de build, sin una mejora real para el usuario.
Si una pantalla necesita más interactividad (ej. cocina en tiempo real), primero se evalúa
**htmx** o JS puntual. Se reconsidera React si aparece una app para clientes o una app móvil.

## Modelo de datos

- **Categoria**: nombre, orden. **Plato**: categoría, nombre, descripción, precio, disponible.
- **Mesa**: número (único), capacidad, activa.
- **Pedido**: tipo (`mesa` | `llevar` | `delivery`), mesa (solo si tipo mesa), cliente, teléfono, dirección,
  mesero, estado (`abierto` → `pagado` | `anulado`), método de pago, monto recibido, fechas.
  Una mesa solo puede tener **un pedido abierto**; delivery exige dirección (restricciones en la BD).
- **PedidoItem**: plato, cantidad (1-99), precio_unitario, nota, estado
  (`pendiente` → `en_cocina` → `listo` → `entregado`), enviado_en.
  `precio_unitario` se copia del plato al agregarlo: cambiar la carta no altera pedidos hechos.
- **Total** = Σ cantidad × precio_unitario (calculado).

## Comandos

```
Activar entorno:   venv\Scripts\activate
Migraciones:       python manage.py migrate
Datos de ejemplo:  python manage.py loaddata demo
Servidor:          python manage.py runserver 0.0.0.0:8000
Tests:             python manage.py test
```

## Estructura

```
core/                          → settings, urls
restaurante/models.py          → datos
restaurante/views.py           → pantallas por rol
restaurante/templates/         → base.html, login, mesas, pedido, cocina, caja, cobrar, recibo
restaurante/fixtures/demo.json → carta y mesas de ejemplo
restaurante/tests.py           → tests
```

## Límites

- Siempre: tests pasando; validar en servidor (no solo en el HTML); toda lógica de dinero con test.
- Preguntar antes: agregar dependencias de Python, cambiar de base de datos, borrar datos.
- Nunca: subir `SECRET_KEY` real ni `db.sqlite3` al repositorio; borrar tests que fallan.

## Criterios de éxito (cumplidos)

- [x] Login; cada rol solo ve sus pantallas (los demás reciben 403).
- [x] Mesero abre mesa, agrega platos con nota, envía a cocina, desde el celular.
- [x] Cocina ve comandas por orden de llegada y las marca listas sin tocar platos que llegaron después.
- [x] Caja cobra una sola vez (seguro ante doble clic / dos cajeros), libera la mesa e imprime el recibo.
- [x] No se puede agregar a un pedido pagado, ni quitar un plato ya enviado a cocina.

## Preguntas abiertas

1. ¿Plan gratuito para probar o Hacker (~5 USD/mes)? ¿Dominio propio?
2. Impresora térmica: marca aún no definida. Recomendado: 80 mm con USB + Bluetooth.
3. ¿Un mesero puede ver/cobrar? (hoy cobrar es solo de Caja y Administrador)
4. ¿Egresos solo los registra Caja/Administrador? (hoy sí)
