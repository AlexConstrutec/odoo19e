# Módulo `construtec_account_payment_order_19` (compartido Community ↔ Enterprise)

Documento de contexto (2026-11-26). Detalle histórico completo en `construtec_account_payment_order_19\CLAUDE.md`.
El módulo de bodega es `construtec_payment_order_stock_19` (ver `CONTEXTO_MODULO_PAYMENT_ORDER_STOCK.md`).

### Qué es
Modelo `account.payment.order` (en pantalla: **Requisición / Orden de Pago**, app propia "Órdenes de Pago"). Representa
flujos donde el dinero pasa por un intermediario y después se concilia contra facturas de **otro** contacto, algo que la
conciliación nativa de Odoo no hace sola. Migrado del módulo Odoo 16 `bolson` (cajas chicas y liquidaciones).

El **mismo módulo** vive en 3 repos (Odoo19C, Odoo19E, Odoo19enterprise) y **puede desincronizarse en silencio**:
verificar con `diff -rq` antes de confiar en que "es idéntico". Nunca copiar el `__manifest__.py` de uno al otro
(en Enterprise rompió la build de Odoo.sh por un archivo de datos solo-Community).

### Dos roles según la instalación (`res.company.payment_order_role`)
- **Solicitante (Community)**: el jefe de técnicos captura y envía. Solo ve/crea los tipos habilitados
  (`payment_order_habilitar_*`): normalmente Viáticos, Solicitud de Materiales y Pago Directo.
- **Procesador (Enterprise)**: el contable aprueba (por monto: Nivel Medio / Nivel Alto), aplica, paga y liquida.
  Campo `es_procesador` en el encabezado (úsese `parent.es_procesador` dentro de listas anidadas).

### Tipos (`tipo`)
| Clave | En pantalla | Qué hace |
|---|---|---|
| `anticipo` | Anticipo | Dinero por adelantado a un contacto; pago contra cuenta "anticipos por liquidar" |
| `anticipo_viaticos` | Anticipo Viáticos | Igual que anticipo + líneas por técnico (`viaticos_line_ids`); lo que Community usa |
| `anticipo_materiales` | **Solicitud de Materiales** (la clave técnica no cambió) | Líneas de material, "Pagar a" jefe o proveedor directo, genera Orden de Compra |
| `pago_directo` | Pago Directo | Alguien pagó una factura de su bolsillo; se reembolsa. Va de borrador a liquidado |

`ANTICIPO_TIPOS = ('anticipo', 'anticipo_viaticos')`. "Liquidación" **ya no es un registro aparte**: se liquida el mismo
registro hasta `state='liquidado'`.

### Estados
`borrador → enviado → aprobado → aplicado → liquidado`, más `rechazado`, `cancelado`, `dividida` (orden original
cuando se divide por técnico). En Solicitud de Materiales hay estado intermedio **`en_compras`** (Gestión de Compras).

### Ciclo y reglas clave
- **Aplicar** (`action_aplicar`): crea `account.payment` saliente contra `cuenta_anticipo_id` (debe ser
  `asset_receivable`/`liability_payable`). Solo `account.group_account_manager`, validado en Python.
- **Liquidar** (`action_conciliar`): netea `factura_ids` contra `pago_ids` (N:M) y postea un asiento regularizador;
  tolera diferencia solo con `cuenta_ajuste_id` (Pago Directo debe cuadrar exacto). `action_crear_pago` crea el pago
  complementario.
- Un anticipo solo puede tener una liquidación (constraint SQL + Python). Una factura puede pasar por varias órdenes,
  nunca al mismo tiempo.
- **Dividir viáticos por técnico**: depósito directo a cada técnico; Excel de transferencia bancaria masiva
  (`lote_origen`); wizard de importación masiva desde Excel; wizard "Cargar Cotización" con IA (Anthropic, solo Community).
- **Solicitud de Materiales**: líneas con Producto SAT (`catalogo_id`, catálogo espejo de proveedores/precios),
  proveedor sugerido (Many2one al catálogo de proveedores), `de_bodega` (marca la línea para sacarla de inventario),
  `action_generar_orden_compra` (una OC en borrador con las líneas que tienen producto).
- **Costeo de tickets** (cadena 2026-11): `costo_real` por requisición = facturas sin IVA, si no hay, pagos
  (+ traslados desde bodega); el ticket suma plan + costo real + directos y de ahí margen, IVA y precio.
- **Área de negocio** visible en la requisición (ambos lados). Campo **ticket** visible en Enterprise (editable en las
  creadas allá).
- Cuentas analíticas, contactos, empleados (datos personales, cuenta bancaria, puestos), niveles de puesto y
  distribución analítica de departamentos se sincronizan desde Enterprise (pull) o hacia Enterprise (push).

### Sincronización Community ↔ Enterprise (JSON-RPC)
- **Community → Enterprise (push)** al enviar; reintentos por cron. Idempotente por `external_ref` con candado
  advisory de Postgres (evita duplicados por reintentos concurrentes).
- **Enterprise → Community (pull)**: estado/costos de requisiciones (cron cada 1 h, configurable), directorio de
  empleados y cuentas analíticas (6 h), contactos, catálogo de materiales y de proveedores, niveles de puesto.
  El pull escoge la copia remota más avanzada.
- Regla de diseño de toda sync: cron/cola por origen, estado y reintento por registro, éxito visible, links cruzados
  a ambos lados (`community_url`/`enterprise_url`). Credenciales: `payment_order_sync_*` en Ajustes > Facturación.
- Las bases de datos locales de prueba nunca deben sincronizar hacia los servidores reales.

### Seguridad
- Crear/editar en borrador: `account.group_account_invoice` (y reglas `ir.rule` "solo mis órdenes" para el jefe).
- Avanzar estado: `account.group_account_manager`, forzado en Python además del botón.
- Aprobación por monto: grupos `group_payment_order_approver_medio` / `_alto`.
- **`group_costos_personal`** ("Costos de personal"): único que ve costo por empleado/mes/día/hora y costo promedio de
  nivel de puesto. Los jefes ven el monto del trabajo registrado, nunca la tarifa; el cliente nunca ve costos.

### Cambios recientes (nov 2026)
- **F1–F4 de costeo**, F2 distribución analítica en departamentos (heredada por el empleado), F3 costo del empleado
  por día/hora, F4 margen/IVA/precio en el ticket (pendiente de subir).
- **Nivel de puesto** (`hr.nivel.puesto`): catálogo con nombre y costo promedio; `hr.job.nivel_puesto_id`
  (varios puestos → un nivel). En Enterprise el promedio se recalcula al cerrar cada nómina
  (historial `hr.nivel.puesto.costo`, módulo `construtec_hr_payroll_19`); Community lo trae por el pull y costea el
  trabajo de un técnico con **solo el nivel** (pendiente de subir).
- Corrección de duplicados (RP/0585 se enviaba 3 veces), bloqueo de planes analíticos que ya no frena crear cuentas,
  relleno de distribución analítica de empleados desde su departamento.

### Despliegue
1. Enterprise primero, luego Community (`odoo-bin -u <modulo> --stop-after-init`; no el botón de Ajustes).
2. En Community, "Sincronizar ahora" después de actualizar.
3. Trampas conocidas de Odoo 19: `xpath` por `@string` prohibido; campos repetidos en una vista hacen el xpath
   ambiguo; en listas anidadas siempre `parent.<campo>`; un `-u` que falla por vista rompe todo el módulo
   (verificar el código de salida real); un modelo eliminado deja su tabla (borrarla en `end-migrate`).

### Crons (resumen; lista completa en `ACCIONES_PLANIFICADAS_2026-11-26.md`)
Estado de órdenes (1 h), reintento de órdenes (30 min), reintento de envío de facturas de gastos (15 min), directorio
de empleados y analíticas (6 h), autoetiquetar contactos (1 día), reintentos de analíticas/contactos/datos personales
(30 min). **Odoo apaga un cron tras 5 fallos y más de 7 días**: en Community hay 4 apagados desde el 13 y 24 de nov.
(causa pendiente: logs del servidor).
