# Módulo `construtec_payment_order_stock_19` (solo Enterprise)

Documento de contexto (2026-11-26). No tiene CLAUDE.md propio; depende de `construtec_account_payment_order_19`
(ver `CONTEXTO_MODULO_ACCOUNT_PAYMENT_ORDER.md`).

### Qué es
Extensión de **Materiales desde Bodega** sobre la Solicitud de Materiales: Compras revisa la existencia en bodega,
**traslada lo que hay** y **compra solo el faltante**. Versión 19.0.1.1.0.
`depends: construtec_account_payment_order_19, purchase_stock`. Vive en `odoo19e` y `odoo19enterprise`;
no se instala en Community (allá no hay inventario).

### Piezas
| Archivo | Qué agrega |
|---|---|
| `models/stock_picking.py` | `stock.picking.payment_order_id` (Many2one, `ondelete='restrict'`): requisición que originó el traslado |
| `models/account_payment_order_material_line.py` | En la línea: `warehouse_id` (bodega de origen, default la primera de la compañía), `qty_disponible` (existencia libre en vivo, `free_qty` de esa bodega), `traslado_picking_id`. `write()` marca `bodega_revisada=True` cuando se edita `qty_trasladar` a mano |
| `models/account_payment_order.py` | `traslado_picking_ids`, `traslado_detalle` (JSON), costo de traslados, 3 acciones y la validación previa |
| `views/account_payment_order_views.xml` | Botones **Revisar existencias / Generar traslado / Validar traslado**; columnas Bodega y Disponible (solo `es_procesador`) |

Los campos `de_bodega`, `qty_trasladar`, `bodega_revisada` y los hooks `_check_puede_gestionar_compras`,
`_check_bodega_revisada`, `_check_traslados_listos`, `_compute_costo_traslados` viven en el módulo base; este módulo
los completa.

### Flujo (solo `tipo='anticipo_materiales'`, estado `en_compras` o `aprobado`)
1. El jefe marca líneas como **Bodega** al capturar en Community.
2. **Revisar existencias** (`action_revisar_existencias`): exige Producto (Enterprise) y Bodega en cada línea de
   bodega aún no revisada; propone `qty_trasladar = min(pedido, disponible)`. El faltante queda por comprar. Para
   corregir una línea se edita "A trasladar" a mano. Deja resumen en el chatter.
3. **Generar traslado** (`action_generar_traslado`): crea, con permisos de sistema (Compras no necesita Inventario),
   un `stock.picking` **por bodega de origen** (tipo salida de la bodega, destino ubicación de clientes = consumo en
   obra), `origin` = nombre de la requisición, lo confirma y reserva. Enlaza `traslado_picking_id` en las líneas.
4. **Validar traslado** (`action_validar_traslado`): valida los pendientes (reserva completa obligatoria, sin
   backorder). Falla con mensaje claro si falta existencia.
5. Antes de pasar a la siguiente etapa, `_check_traslados_listos` bloquea si una línea con `qty_trasladar > 0` no
   tiene su traslado validado ("Falta trasladar y validar desde bodega").
6. Lo faltante se compra con la **Orden de Compra** normal de la requisición.

### Costo y reflejo en el ticket
- `_calcular_costo_traslados`: suma del **valor de inventario** (`move.value`, negativo en salidas, se toma el absoluto)
  de los traslados en `done`. Alimenta `costo_real` de la requisición y, por el costeo, el costo del ticket
  (se suma al costo de facturas/pagos).
- `traslado_detalle` (JSON): por cada movimiento hecho, producto, cantidad, unidad, costo unitario y total, bodega,
  traslado y fecha. **Community lo recibe por el pull de estado** y lo muestra en la requisición y en el ticket.

### Reglas / gotchas
- Todo se ejecuta con `sudo()` donde hace falta (el jefe/compras no tienen Inventario); los permisos reales se validan
  con `_check_puede_gestionar_compras`.
- Si un traslado se valida **antes** de cargar costos de bodega, `move.value` puede ser 0: revisar valoración de
  inventario del producto.
- `payment_order_id` en `stock.picking` es `restrict`: no se puede borrar la requisición con traslados.
- Cualquier cambio de este módulo va **solo** a Enterprise (`odoo19e` y `odoo19enterprise`), pero el JSON de
  `traslado_detalle` y los campos de costo deben seguir leyéndolos Community (módulo compartido): al cambiar su
  formato, actualizar ambos lados y el orden de despliegue (Enterprise, luego Community).
