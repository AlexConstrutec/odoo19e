# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

> **Actualización 2026-12-01 (1.2.0): lo que esta página dice de un cron propio, del catálogo de proveedores y de la ventana de 7 días ya no aplica; ver «Sincronizaciones desglosadas» al final.**

## What this module is — now deployed in BOTH Community and Enterprise

Originally built as Community-only (the receiving side of the catalog Enterprise builds from imported SAT invoices). Since the "Anticipo Materiales" catalog integration (`construtec_account_payment_order_19`, sección "Catálogo SAT en la Solicitud de Materiales"), this exact module/model also lives in Enterprise (this copy), and in Community (`Odoo19C\server\odoo19c\construtec_sat_catalog_sync_19`, same folder copied verbatim, kept in sync manually) — **same `_name`, same fields, same file layout on both sides**, per explicit user request ("que sea el mismo nombre de modelo... reflejarse en ambos Odoo"). Whatever consumes this catalog (`construtec_account_payment_order_19`'s Materiales tab, or anything else) depends on this module directly, on either edition.

- **En Community**: sigue siendo receptor puro - `construtec.materials.catalog.mirror` se llena vía `sync_from_enterprise()`, ahora llamado **localmente en Community** (no por RPC entrante) desde su propio pull (`res_company.py::_sync_materials_catalog_from_enterprise()`, ver más abajo).
- **En Enterprise (este árbol)**: `sync_from_enterprise()` se llama **localmente, sin red** (misma base de datos), desde `construtec_account_19.sat_product_catalog.py::_sat_sync_local_mirror()` - ver el CLAUDE.md de ese módulo, sección "Catálogo de Productos de Proveedor". Enterprise nunca depende de Community para tener su propia copia consultable.

Standalone module (`depends: ['base']` only en ambos lados) - deliberadamente **no** depende de `construtec_account_19` ni de `construtec_account_payment_order_19`, para que ninguno de los dos tenga que estar instalado para que este exista - son ellos los que dependen de este módulo, nunca al revés (evita dependencia circular).

## Sincronización Community↔Enterprise: PULL, no push (cambio de diseño, 2026-09-01)

**Reemplaza el diseño original de esta sección** (Enterprise empujando por XML-RPC hacia Community en cada cambio del catálogo). Pedido explícito del usuario, comparando contra el patrón ya usado en `construtec_account_payment_order_19` para empleados/cuentas analíticas: *"¿no sería mejor que Community jale la información de Enterprise? Así lo hace con contactos."* Correcto y más consistente - empleados, cuentas analíticas y el estado de las Órdenes de Pago ya se jalan desde Community; el catálogo era la única pieza que empujaba en sentido contrario.

- **`tools/enterprise_sync_api.py`** (nuevo, en ambas copias) - copia deliberada del mismo patrón JSON-RPC ya usado en `construtec_account_payment_order_19/tools/enterprise_sync_api.py` (no una dependencia compartida - mismo criterio de "cada integración con sus propias credenciales", ver el CLAUDE.md de ese módulo). `fetch_materials_catalog()` hace `search_read` directo sobre la copia LOCAL de Enterprise de este mismo modelo (`construtec.materials.catalog.mirror`) - no sobre `construtec.sat.product.catalog` (el modelo de origen real, con campos relacionales) - porque Enterprise YA mantiene su propio espejo plano (mismo `_name`, mismos campos texto) vía `_sat_sync_local_mirror()`; leerlo directamente evita cualquier conversión de campos relacionales (`partner_id`→texto, etc.) del lado Community, que ya viene resuelta.
- **`res.company` (nuevo `models/res_company.py`, este módulo)**: 4 campos de conexión (`materials_catalog_sync_url`/`_db`/`_login`/`_api_key`) + `materials_catalog_sync_enabled` + intervalo configurable, **independientes** de los campos homónimos de `construtec_account_payment_order_19` (`payment_order_sync_*`) - aunque en la práctica apunten al mismo servidor Enterprise, son credenciales/configuración separadas a propósito: este módulo es deliberadamente standalone (`depends: ['base']`) y no puede depender de ese otro módulo sin crear una dependencia circular (ese módulo YA depende de este). Quien configure esto tendrá que capturar la misma URL/usuario/API Key una segunda vez, en una sección de Ajustes distinta - trade-off aceptado a cambio de no acoplar los dos módulos.
- **La UI de configuración vive en `construtec_account_payment_order_19`, no aquí** (corrección tras el primer intento de esta misma pasada, que la puso en la ficha de la Compañía - el usuario esperaba encontrarla junto a "Sincronización de Empleados" en Ajustes > Facturación, donde ya vive el resto de la configuración de sincronización de este proyecto): este módulo (`construtec_sat_catalog_sync_19`) sigue siendo `depends: ['base']` solamente y no puede colgar de Ajustes > Facturación por sí mismo (esa pantalla la define `account`) - pero `construtec_account_payment_order_19` YA depende de este módulo, así que puede agregar campos `related=` hacia `res.company.materials_catalog_sync_*` (definidos aquí) en su propio `res_config_settings.py`/vista, sin crear ninguna dependencia circular. Los 4 campos de conexión + intervalo + botón "Sincronizar Ahora" viven ahí, en un bloque nuevo "Catálogo de Materiales" - ver la CLAUDE.md de ese módulo.
- **`_sync_materials_catalog_from_enterprise()`**: pull + upsert reutilizando el `sync_from_enterprise()` YA existente en este mismo modelo - antes ese método solo se llamaba desde una llamada RPC ENTRANTE (Enterprise empujando); ahora se llama LOCALMENTE en Community, con lo que se acaba de traer del `search_read`. Upsert por `origin_id` (el id de la entrada en `construtec.sat.product.catalog`, Enterprise) - mismo contrato de siempre, `sync_from_enterprise()` no cambió. Deliberadamente **no se reenvía `company_id`** de Enterprise (un id de compañía de otra base no significa nada aquí) - `sync_from_enterprise()` ya cae en `self.env.company.id` cuando falta, verificado que resuelve a la compañía activa de Community, no a ningún id cruzado.
- **Cron nuevo** (`data/ir_cron_materials_catalog_sync.xml`, cada 1 hora por defecto, mismo patrón/limitación de "un cron global, no por compañía" que el resto de los cron de sincronización de este proyecto) + botón manual "Sincronizar Ahora" en la ficha de Compañía.
- **`construtec_account_19` (Enterprise) simplificado**: `_sat_sync_to_community()` se renombró a `_sat_sync_local_mirror()` y perdió por completo el bloque XML-RPC saliente (los 4 Parámetros del Sistema `construtec_account_19.community_*`, las clases `_TimeoutTransport`/`_TimeoutSafeTransport`, el `xmlrpc.client.ServerProxy`) - ahora solo hace el upsert local (siempre lo hizo, sin cambios ahí). `sync_state`/`sync_error`/`sync_date` en `construtec.sat.product.catalog` (Enterprise) ahora reflejan solo esa copia local - ver el CLAUDE.md de ese módulo.
- **Verificado con `odoo-bin shell` en `construtec_test`** (2026-09-01): `-u` limpio de los 3 módulos (tras limpiar una vista huérfana preexistente, no relacionada con este cambio); sincronización deshabilitada por defecto (no-op limpio); habilitada sin credenciales falla limpio (`EnterpriseSyncError` capturado); la copia local de Enterprise (`_sat_sync_local_mirror()`) sigue funcionando igual que siempre; un pull simulado (mock de `fetch_materials_catalog()`) con una entrada Bien y una Servicio crea ambos espejos correctamente en Community, con `company_id` resolviendo a la compañía activa de Community (no a ningún id de Enterprise), y una segunda corrida con los mismos datos actualiza en vez de duplicar (upsert real, no create ciego).

## Qué llega aquí - se sincroniza TODO, el filtro vive en cada consumidor

Este modelo (`construtec.materials.catalog.mirror`) no filtra nada por sí mismo - recibe TODO lo que Enterprise sincroniza, bienes y servicios por igual, sin ningún gate en el origen (`construtec_account_19`, `_sat_sync_to_community()`). Decisión explícita del usuario, en dos pasadas: primero se descartó una curaduría manual por proveedor (`res.partner.materiales_catalogo_visible`); después, al construirse un filtro automático por `bien_o_servicio` en el origen, también se descartó eso - "se van a sincronizar todos los productos... en un futuro voy a necesitar los productos de tipo servicio también" (una sección futura, todavía no construida, va a consumir este mismo catálogo para Servicios).

- **`bien_o_servicio`** (Selection `B`/`S`, campo nuevo en este modelo) viaja en cada entrada, copiado de `construtec.sat.product.catalog.bien_o_servicio` (Enterprise) - dato real del propio Documento SAT, nunca recalculado aquí.
- **El filtro real vive en cada consumidor**, vía `domain=` sobre el campo Many2one que apunta a este modelo - hoy solo existe un consumidor: `account.payment.order.material.line.catalogo_id` (`construtec_account_payment_order_19`), con `domain="[('bien_o_servicio', '=', 'B')]"` porque la Solicitud de Materiales solo necesita Bienes. Un futuro consumidor de Servicios haría lo mismo con `'S'`, sin tocar nada de este módulo ni de la sincronización.

## `name_search()` con preferencia por proveedor, nunca restrictivo

Pedido explícito del usuario: al elegir un producto del catálogo desde una línea de materiales, si ya se escribió un proveedor sugerido, el buscador debe **preferir** mostrar primero lo de ese proveedor - pero sin ocultar el resto ("no es como que restringido... sino que pueda meter más productos"). `name_search()` (override, `models/sat_product_catalog_mirror.py`) lee `self.env.context.get('vendor_hint')`: si viene, busca normal (`name`/`codigo` ilike) y reordena para que los resultados con `partner_name` coincidente aparezcan primero - el resto del catálogo sigue ahí, solo después. Sin `vendor_hint` en el contexto, se comporta exactamente como el `name_search` nativo. El consumidor real (`account.payment.order.material.line.catalogo_id`, `construtec_account_payment_order_19`) pasa `context="{'vendor_hint': vendor_name}"` desde la vista, usando el `vendor_name` (Char) que el jefe de técnicos ya escribió en esa misma línea.

Verificado con `odoo-bin shell`: dos entradas de catálogo de proveedores distintos, `name_search` con `vendor_hint` del primero devuelve ambas, con la del proveedor preferido primero; sin `vendor_hint`, orden normal.

**Bug real encontrado en producción (Community, `erp.construtecasesores.com`, 2026-09-01)**: el override llamaba a `super().name_search(name=name, args=args, ...)` - Odoo 19 renombró ese parámetro de `args` a **`domain`** (`BaseModel.name_search()`, `..\odoo\orm\models.py`), así que la llamada tronaba con `TypeError: BaseModel.name_search() got an unexpected keyword argument 'args'` en cuanto el picker de `catalogo_id` se abría **sin** `vendor_hint` en el contexto (la rama que llama a `super()`). No se detectó localmente porque las pruebas por `odoo-bin shell` de este mismo archivo probaron ambos casos, pero aparentemente ninguna pasada real ejercitó la rama sin `vendor_hint` contra el `super()` real de un servidor vivo. **Fix**: el parámetro propio del método y la llamada a `super()` ahora usan `domain=`, no `args=`.

## `company_id` nuevo en el modelo

No existía cuando el modelo solo vivía en la Community de una sola compañía. Ahora que también vive en Enterprise (multi-compañía real), hace falta - se agregó al modelo y al payload de `sync_from_enterprise()`. Evolución seria del contrato porque ambos lados (emisor en Enterprise, receptor en ambas ediciones) se desplegaron juntos en la misma pasada - si no llega en `vals` (por ejemplo, una llamada RPC vieja sin el campo), cae en `self.env.company.id` como respaldo, nunca falla por su ausencia.

## Model technical name matches Enterprise's existing call exactly, on purpose

The model here is named `construtec.materials.catalog.mirror` (Python file is still `sat_product_catalog_mirror.py`, module folder is `construtec_sat_catalog_sync_19` - only the Odoo `_name` had to match) - **not** something under a `construtec.sat.*` namespace, even though that would read more consistently with this module's own name. Reason: Enterprise's `_sat_sync_to_community()` (`construtec_account_19/models/sat_product_catalog.py`, already deployed there) calls `execute_kw(..., 'construtec.materials.catalog.mirror', 'sync_from_enterprise', [vals])` (RPC path) or the equivalent local ORM call, with that exact string hardcoded. Matching it here means the sync works with zero changes needed on the caller's side. Do not rename this model without also changing (and redeploying) that caller.

## The contract (as documented in `construtec_account_19`'s CLAUDE.md)

`sync_from_enterprise()` se llama **localmente en ambos lados** (nunca por RPC entrante desde ahora - ver "Sincronización Community↔Enterprise: PULL, no push" arriba):

- **Enterprise**: `self.env['construtec.materials.catalog.mirror'].sudo().sync_from_enterprise(vals)` - llamada ORM directa, misma base de datos, con `vals` armado por `_sat_prepare_materials_catalog_vals()` (`construtec_account_19`).
- **Community**: también una llamada ORM directa, local - pero el `vals` para cada entrada viene de un `search_read` remoto propio (`tools/enterprise_sync_api.fetch_materials_catalog()`) sobre la copia local de Enterprise de este mismo modelo, no de una llamada que Enterprise inicia.

`vals` (mismo shape en ambos lados):
```python
{
    'origin_id': <int, the record's own id in Enterprise - the upsert key>,
    'name': <str>,
    'codigo': <str or False>,
    'partner_name': <str, plain text - NOT a res.partner id>,
    'partner_vat': <str or False>,
    'uom_name': <str or False>,
    'currency_name': <str>,
    'precio_referencia': <float>,
    'primera_fecha_compra': <'YYYY-MM-DD' str or False>,
    'ultima_fecha_compra': <'YYYY-MM-DD' str or False>,
    'company_id': <int, id de compañía - nuevo, ver sección de arriba>,
    'bien_o_servicio': <'B'/'S' str or False - ver "Qué llega aquí" arriba, nunca filtra el envío>,
}
```

`sync_from_enterprise(vals)` **upserts by `origin_id`** — unlike `helpdesk.material.requisition.mirror` (create-only, each requisition sent exactly once), this catalog changes over time (new price/last-purchase-date on every new invoice for the same product) and Enterprise resends the full row on every change, not just a diff. Deliberately **no `sudo()`** in this method — security here depends entirely on the calling user's own ACL (see below); a `sudo()` would let any authenticated Community user write to this catalog via RPC regardless of their real permissions, defeating the whole point of a minimally-privileged integration user. The Enterprise-local caller wraps the call in its OWN `sudo()` at the call site instead (see `construtec_account_19`'s CLAUDE.md) - the method itself stays sudo-free.

## Security

`group_sat_catalog_sync_integration` gets **read+write+create** (not unlink) on this one model only — read is required here (unlike the materials-requisition mirror's create-only pattern) because `sync_from_enterprise()` must search for an existing `origin_id` before deciding to create vs. update. `base.group_user` gets read-only (so any user can see what's in the catalog, on either edition). Only `base.group_system` can delete, for manual cleanup.

**Nota tras el cambio a pull (2026-09-01)**: este grupo quedó sin uso real en la práctica - ambos lados ahora llaman `sync_from_enterprise()` localmente con `sudo()` (Enterprise desde `_sat_sync_local_mirror()`, Community desde `res_company.py::_sync_materials_catalog_from_enterprise()`), nunca vía una llamada RPC entrante que dependa de este grupo. Se deja el grupo/permiso tal cual (no se eliminó) - sigue siendo el camino correcto si en el futuro alguien más necesita escribir en este modelo vía RPC con un usuario de permisos acotados.

## Setting this up (once code is deployed on both sides) — PULL, no push (ver sección de arriba)

1. En Enterprise: generar una API Key para cualquier usuario autenticado (Ajustes > Mi Perfil > Seguridad de la cuenta > Nueva clave API) - `base.group_user` ya tiene lectura sobre `construtec.materials.catalog.mirror` (security/ir.model.access.csv, este módulo), no hace falta ningún grupo/usuario de integración dedicado del lado Enterprise para esto.
2. En Community: Ajustes > Facturación > bloque **"Catálogo de Materiales"** (agregado por `construtec_account_payment_order_19`, ver su CLAUDE.md) - marcar "Sincronización Habilitada" y capturar la URL/base de datos/usuario/API Key de Enterprise (paso 1). **No configurado en ningún ambiente real todavía** - hasta que se configure, cada intento falla limpio (`EnterpriseSyncError` capturado, notificación de error, nunca bloquea nada más).
3. Disparar la sincronización con el botón **"Sincronizar ahora"** en ese mismo bloque, o esperar el cron horario (`ir_cron_materials_catalog_sync`) - confirmar que aparecen entradas en el propio menú "Catálogo de Materiales" de Community.

## Catálogo de Proveedores + `pendiente_verificar` (2026-09-02)

Pedido explícito del usuario para "Cargar Cotización" (`construtec_account_payment_order_19`): que el proveedor/material extraído por la IA se resuelva contra listas **conocidas** - si ya existe, se vincula; si no, se crea. Tres decisiones confirmadas vía `AskUserQuestion` antes de construir:

- **`construtec.materials.vendor.mirror`** (modelo nuevo, mismo módulo - el dueño de los catálogos derivados de SAT): `name`, `nit`, `origin_id` (Integer, **no** `required` - a diferencia de `catalog.mirror`, un proveedor creado desde una cotización nunca tiene id de origen real), `pendiente_verificar` (Boolean), `company_id`, `received_date`. Mismo `_origin_id_uniq` que `catalog.mirror` - Postgres nunca choca dos valores vacíos, así que las entradas creadas localmente (sin `origin_id`) conviven sin problema con las sincronizadas.
- **Fuente: TODOS los Documentos SAT recibidos**, no solo los que ya tienen materiales catalogados (decisión explícita, lista más amplia). **No hace falta ningún modelo/campo nuevo en Enterprise** - `construtec.sat.document.partner_id` (`construtec_account_19`, ya existe, ya resuelto) es la fuente directa. `tools/enterprise_sync_api.fetch_vendor_catalog()` (nuevo) hace `search_read` sobre `construtec.sat.document` (`direction='recibida'`, campo `partner_id`), deduplica, y `read()` sobre esos `res.partner` para `name`/`vat` - dos llamadas, mismo patrón que `fetch_employees()` en `construtec_account_payment_order_19` para la cuenta bancaria. **Requiere que el usuario de integración tenga `account.group_account_invoice` en Enterprise** (no solo `base.group_user`, que basta para `fetch_materials_catalog()`) - documentado en el propio docstring de la función, para no sorprender si algún día las credenciales usadas ahí son más limitadas.
- **Se cuelga del MISMO toggle/intervalo/cron/botón "Sincronizar ahora"** que ya existe para el Catálogo de Materiales (`materials_catalog_sync_enabled`) - no se agregó un segundo bloque de Ajustes ni un segundo cron, es el mismo concern ("mantener fresca mi copia de referencia SAT"). `res_company.py::_sync_vendor_catalog_from_enterprise()` (upsert directo por `origin_id`, sin pasar por ningún `sync_from_enterprise()` - este modelo nunca recibe RPC entrante, solo pull) se llama junto a `_sync_materials_catalog_from_enterprise()` desde `action_sync_materials_catalog_now()` y `_cron_sync_materials_catalog_from_enterprise()`.
- **`construtec.materials.catalog.mirror` gana `pendiente_verificar`** (mismo significado) y **`origin_id` deja de ser `required`** - mismo razonamiento, un material creado desde una cotización tampoco tiene id de origen. La resolución/creación real ocurre del lado de `construtec_account_payment_order_19` (ver su CLAUDE.md, sección "Cargar Cotización... catálogo de proveedores") - este módulo solo aporta el modelo y el filtro "Pendientes de Verificar" en ambas vistas (`sat_product_catalog_mirror_views.xml`/`sat_vendor_catalog_mirror_views.xml`).

Verificado con `odoo-bin shell` en `construtec_test`: `-u` limpio de ambos módulos; un proveedor/material creado localmente sin `origin_id` no choca con la restricción `unique` (confirmado con 3 entradas locales distintas, sin conflicto); el flujo completo de resolución/creación se verificó desde el propio wizard, ver el CLAUDE.md de `construtec_account_payment_order_19` para el detalle de esos escenarios.

### `create()` de `construtec.materials.vendor.mirror` marca `pendiente_verificar` por defecto (2026-09-02)

Extensión pedida al convertir "Proveedor Sugerido" (encabezado de `account.payment.order`, `construtec_account_payment_order_19`) de texto libre a un Many2one real contra este catálogo - un Many2one estándar permite "Crear" un registro nuevo directo desde el desplegable, no solo desde el wizard de IA. Para que ese camino manual también quede marcado para revisión (mismo criterio que ya usa "Cargar Cotización"), `create()` (override, nuevo) hace `vals.setdefault('pendiente_verificar', not vals.get('origin_id'))` en cada alta - cualquier alta sin `origin_id` (manual, o del wizard de IA) queda `pendiente_verificar=True` salvo que el propio llamador ya lo haya decidido explícitamente; el pull real desde Enterprise (`_sync_vendor_catalog_from_enterprise()`, que sí manda `origin_id`) sigue quedando `pendiente_verificar=False` automáticamente, sin cambios en ese método.

## Facturas de Proveedor (`construtec.sat.invoice.mirror`) - para Pago Directo desde Community (2026-09-28)

Tercer mirror de este módulo, mismo patrón exacto que `construtec.materials.catalog.mirror`:
copia de solo lectura de facturas de proveedor ya contabilizadas en Enterprise (`account.move`,
`move_type in (in_invoice, in_refund)`, `state=posted`), con `amount_residual`/`payment_state`/
`linked_order_name` (el `name` de la Orden que ya la tiene vinculada, si alguna - nunca un id).
Pedido explícito del usuario, ver `construtec_account_payment_order_19/CLAUDE.md` ("Pago Directo
ahora se puede crear/enviar desde Community") para el diseño completo del consumidor.

**La fuente de la búsqueda es `construtec.sat.document`** - posición explícita del usuario, que
corrigió un intento intermedio de esta misma pasada: "lo que existe es el Documento SAT - el
Documento SAT se convierte en una factura de Odoo". El saldo pendiente/estado de pago vive de
forma nativa en la factura, y se refleja hacia el Documento SAT vía los campos `related`
`move_amount_residual`/`move_payment_state` (`construtec_account_19/models/sat_document.py`) -
sin ningún cron ni sincronización propia, Odoo los recalcula solo en cuanto la factura cambia
(un pago nuevo, una reconciliación, etc.).

Historial real de esta misma pasada, documentado porque el error intermedio no era obvio:

1. **Primera versión**: leía `account.move` directo - funcionaba, pero `partner_name` salía de
   `nombre_emisor` de `construtec.sat.document` cuando había uno vinculado (bug, ver punto 3).
2. **Intento intermedio, descartado**: al notar que "solo aparecían 13 facturas", se asumió (sin
   confirmarlo con el usuario) que la causa era que algunas facturas no tenían Documento SAT
   detrás - así que se cambió la búsqueda a `account.move` directo, tratando al Documento SAT
   como un simple enriquecimiento opcional. **El usuario corrigió esto explícitamente**: en su
   modelo real no existen facturas sin Documento SAT - la premisa detrás del cambio era
   incorrecta. Revertido.
3. **Versión final (esta)**: la búsqueda es sobre `construtec.sat.document`
   (`state='convertido_factura'`, factura `posted`), con dos correcciones reales sobre el primer
   intento:
   - El domain original solo incluía `direction='recibida'` - excluía la **Factura Especial
     (FESP)**, que la emite la propia Construtec (`direction='emitida'` según la SAT, se usa al
     comprarle a alguien sin capacidad de facturar) pero económicamente sigue siendo una compra -
     mismo criterio que ya centraliza `construtec.sat.document._sat_es_compra()` en Enterprise.
     Domain corregido: `['|', ('direction','=','recibida'), ('tipo_dte','=','FESP'), ...]`.
   - `partner_name` pasa de `nombre_emisor` (el campo CRUDO de "quién emitió el DTE" - para una
     Factura Especial sería la propia Construtec) a `partner_id` (ya resuelto por NIT sin
     importar la dirección - "emisor si es Recibida, receptor si es Emitida" - siempre el
     contacto real de la otra parte).

- **`tools/enterprise_sync_api.fetch_vendor_invoices()`**: dos llamadas - (1) `search_read`
  sobre `construtec.sat.document` (trae en un solo lugar `numero_autorizacion`/`partner_id`/
  `nit_contacto`/`monto_total`/`move_amount_residual`/`move_payment_state`), (2) `read` sobre
  `account.move` (por los `move_id` recolectados) solo para `currency_id`/`payment_order_id`,
  que no se duplicaron en el Documento SAT.
- **Se cuelga del MISMO toggle/cron/botón "Sincronizar ahora"** ya existente para el Catálogo de
  Materiales - `res.company._sync_vendor_invoices_from_enterprise()`, llamado junto a los otros
  dos desde `action_sync_materials_catalog_now()`/`_cron_sync_materials_catalog_from_enterprise()`.
- **Deliberadamente sin filtro de `payment_state`** - se sincroniza TODA factura posted, incluidas
  las ya pagadas (se ven en el picker de Community, marcadas como no disponibles) - el candado
  real ("no se puede vincular") vive en `construtec_account_payment_order_19`, no aquí.

**Bug real de producción, encontrado de inmediato al probar**: `base.group_user` solo tenía
lectura (`perm_read=1, perm_write=0`) sobre `construtec.sat.invoice.mirror`
(`security/ir.model.access.csv`) - suficiente para los otros dos mirrors de este módulo
(consumidos vía Many2one, que solo necesita `read` en el comodel), pero **no** para
`factura_mirror_ids` (Many2many en `construtec_account_payment_order_19`) - escribir un
Many2many exige `write` en el comodel, no solo `read`, aunque solo se esté vinculando un
registro ya existente, nunca creándolo. Un Jefe de Técnicos real (solo `base.group_user`) recibía
"Error de acceso... Ningún grupo permite esta operación" al intentar guardar una Solicitud de
Pago con una factura elegida. Fix: `perm_write=1` para `base.group_user` (sigue sin
`create`/`unlink` - puede vincular/desvincular, nunca crear ni borrar una entrada del mirror
directamente). Verificado con un usuario creado solo con `base.group_user` (sin ningún grupo de
Contabilidad/Administrador) - vincular `factura_mirror_ids` ya no truena.

Verificado con `odoo-bin shell` en `construtec_test`, versión final (`construtec.sat.document`
como fuente): tres documentos mockeados (uno `direction='recibida'` normal, una Factura Especial
`tipo_dte='FESP'`, uno ya con `move_payment_state='paid'`) - los tres aparecen correctamente en
el resultado (incluida la ya pagada - visible, no oculta), con `numero_autorizacion`/
`partner_name`/`partner_vat` resueltos desde `partner_id`/`nit_contacto` del propio Documento
SAT, no desde `nombre_emisor`. Los campos `move_amount_residual`/`move_payment_state` en sí
(Enterprise, `construtec.sat.document`) se verificaron con su valor inicial correcto contra una
factura real recién creada - la reactividad tras una reconciliación real no se pudo confirmar de
punta a punta por un problema de datos/configuración de la propia base `construtec_test` de
Enterprise (un `account.payment` creado a mano ahí no generaba su `move_id` - no reproducido en
Community, donde el mismo patrón sí funciona correctamente, ver `construtec_account_payment_
order_19/CLAUDE.md`) - dado que son campos `related` estándar de Odoo sin ningún cálculo propio,
no se considera un riesgo alto, pero vale la pena confirmarlo visualmente la primera vez que se
use con datos reales.

## Rediseño: `origin_id` pasa a ser el Documento SAT, no la factura - soporte de Pendientes (2026-09-28/29)

Corrección real del usuario sobre la sección anterior: un Documento SAT no necesita estar ya
`convertido_factura` para que un jefe de técnicos pida su pago - el Contador puede convertirlo al
Aprobar la Solicitud (ver `construtec_account_payment_order_19/CLAUDE.md`, "Documentos SAT
Pendientes en Pago Directo", para el diseño completo del lado Enterprise). Esto obligó a un
cambio de fondo en `origin_id`: **ya no es el id del `account.move`** (que puede no existir
todavía) - **es siempre el id del propio `construtec.sat.document`**, la única identidad estable
sin importar el estado.

- **Campos nuevos en el mirror**: `move_origin_id` (Integer, vacío si el documento sigue
  pendiente) y `state` (`pendiente`/`convertido_factura`).
- **`fetch_vendor_invoices()`**: el domain ya no exige `move_id.state='posted'` (un documento
  pendiente no tiene `move_id`) - ahora es simplemente `state in ('pendiente',
  'convertido_factura')`, con el filtro de "factura no calza" (move_type/state/pagada al 100%)
  movido a Python, aplicado SOLO a los ya convertidos. **Cambio de comportamiento explícito,
  pedido por el usuario**: una factura ya pagada al 100% ahora se **excluye** del resultado (antes
  quedaba visible-pero-bloqueada) - "si la factura ya está pagada totalmente, ya no debería
  aparecer en Community".
- Para un documento `pendiente`, no hay ninguna factura de la que copiar saldo/estado - se
  reportan directamente como `amount_residual = monto_total` (nada pagado) y `payment_state =
  'not_paid'`, sin ningún campo adicional que sincronizar para ese caso.

Verificado con `odoo-bin shell` (Community, `construtec_test`): `fetch_vendor_invoices()`
mockeada con una entrada `convertido_factura` y una `pendiente` - ambas llegan con los campos
correctos (`move_origin_id`/`state`/`amount_residual`/`payment_state`); el upsert por `origin_id`
crea ambas filas correctamente en el mirror.

**Corrección posterior (2026-09-29)**: `move_origin_id` se ELIMINÓ del modelo - el usuario pidió
explícitamente "de Enterprise a Community solo deben copiarse los documentos SAT", y ese campo
guardaba el id real del `account.move` en Enterprise, aunque nunca se usara para nada visible. Ver
"Community nunca vuelve a conocer ningún id de account.move" en el CLAUDE.md de
`construtec_account_payment_order_19` para el detalle completo (`sat_document_ids` unificado,
reemplazando a `factura_origin_ids`/`sat_document_pendiente_ids`).

## Réplica completa de `construtec.sat.document` en Community (2026-09-29)

Pedido explícito del usuario, para dejar de investigar a ciegas la brecha entre Documentos SAT
reales en Enterprise y contactos sincronizados en Community: "el modelo Documento SAT de Odoo
Enterprise, replícalo tal cual en Odoo Community. Que se llame igual, que tenga los mismos
campos y que se sincronice a raíz de la última modificación o la fecha de creación de hoy, siete
días atrás."

- **`models/sat_document.py`** (nuevo) - modelo `construtec.sat.document` (mismo `_name` que
  Enterprise, `construtec_account_19`) con casi todos sus mismos campos (nombre y significado
  idénticos) - excluidos deliberadamente: adjuntos (`xml_attachment_id`/`pdf_attachment_id`),
  `cuenta_analitica_id`/`cuenta_contable_id`, `line_ids` (detalle), y cualquier id de
  `account.move`/`purchase.order`/`sale.order` (nunca cruzan a Community, ver CLAUDE.md de
  `construtec_account_payment_order_19`). `partner_id`/`currency_id` (Many2one en Enterprise) se
  resuelven a texto plano (`partner_name`/`currency_name`), mismo criterio que el resto de los
  mirrors de este módulo. `origin_id` (el id real en Enterprise) es la clave de upsert.
- **`tools/enterprise_sync_api.py::fetch_sat_documents(since_days=7)`** (nuevo) - domain:
  `direction='recibida' OR tipo_dte='FESP'` (documentos de compra) Y (`write_date >= cutoff` O
  `create_date >= cutoff`), `cutoff = hoy - since_days`. Deliberadamente NO trae todo el
  histórico en cada corrida (podrían ser miles) - corridas sucesivas (cron/botón) van completando
  el histórico real solas, sin que una corrida individual tenga que releer todo.
- **`res.company._sync_sat_documents_from_enterprise()`** (nuevo) - se cuelga del MISMO toggle
  (`materials_catalog_sync_enabled`) y credenciales que el resto de este módulo - mismo criterio
  ya usado para Proveedores/Facturas. Se agregó también al cron periódico existente
  (`_cron_sync_materials_catalog_from_enterprise()`).
- **Botón propio, no el genérico "Sincronizar ahora"** - pedido explícito del usuario: un botón
  nuevo, "Sincronizar Documentos SAT" (`action_sync_sat_documents_now()`), en Ajustes >
  Facturación > Catálogo de Materiales - vive en `construtec_account_payment_order_19` (la UI de
  configuración de este módulo siempre vivió ahí, nunca aquí - ver "Ajustes del pull del Catálogo
  de Materiales" en ese CLAUDE.md). **Bug real encontrado al instalar**: un botón de
  `res.config.settings` necesita su propio método proxy hacia `self.company_id` - llamar
  directo a un método de `res.company` desde ese botón revienta con "... is not a valid action on
  res.config.settings" (mismo patrón ya usado por `action_sync_materials_catalog_now`/
  `action_sync_employees_now`, replicado aquí para el nuevo botón).
- **Segundo bug real de vista, encontrado al instalar**: un `<group expand="0">` de "Agrupar Por"
  dentro de un `<search>` (patrón común en muchos módulos de Odoo) reventó la validación RNG del
  arch en este módulo - se quitó esa sección del `<search>` de este modelo (se quedó solo con
  filtros simples) en vez de perseguir la causa exacta; no era esencial para lo pedido.

Deliberadamente NO reemplaza a `construtec.sat.invoice.mirror` (el modelo ya usado por
`construtec_account_payment_order_19` para el picker de Pago Directo) - es una réplica informativa
más completa/fiel, sin conectar (todavía) a ningún flujo de Solicitud de Pago.

**Actualización el mismo día**: el usuario SÍ pidió conectar esta réplica al sync de Contactos -
ver "'Proveedor' ahora se resuelve contra la réplica LOCAL de Documentos SAT" en el CLAUDE.md de
`construtec_account_payment_order_19`. `_sync_partners_from_enterprise()` (ese módulo) ahora
fuerza una corrida de `_sync_sat_documents_from_enterprise()` (este método) antes de leer esta
réplica, así que aunque los dos toggles (`payment_order_sync_enabled`/
`materials_catalog_sync_enabled`) son independientes, la réplica siempre queda fresca justo antes
de usarse para resolver Proveedores.

**Bug real encontrado al verificar esa conexión**: `_sync_sat_documents_from_enterprise()` nunca
fijaba `company_id` en el upsert - el campo tiene una restricción `NOT NULL` a nivel de base de
datos (confirmado con `information_schema.columns`) aunque el campo Python no declara
`required=True` explícito. El primer `create()` real revienta con `psycopg2.errors.
NotNullViolation`. Fix: `company_id` cae en la compañía activa de quien sincroniza (`self.id`)
cuando Enterprise no la manda - mismo criterio que el resto de los mirrors de este módulo, nunca
se manda un id de compañía de Enterprise (no significa nada en Community).

Verificado con `odoo-bin shell` (Community, `construtec_test`, savepoint/rollback):
`fetch_sat_documents()` mockeada confirma el domain con `write_date`/`create_date`; el upsert por
`origin_id` crea el documento con TODOS los campos replicados correctamente (`numero_autorizacion`,
`partner_name`, `monto_total`, `move_amount_residual`, `move_payment_state`, `state`,
`currency_name`, `enterprise_write_date`); una segunda corrida actualiza sin duplicar.

## Status as of this writing (2026-09-01)

**Verificado con `odoo-bin shell` contra `construtec_test` (Enterprise), incluyendo el navegador real**: se sincroniza tanto una entrada tipo Bien como una tipo Servicio (ambas generan espejo local, `bien_o_servicio` viaja correctamente), la copia local en Enterprise (sin red, `company_id` incluido), el `name_search` con preferencia por proveedor (preferido primero, el resto sigue visible), y el autocompletado real en la pestaña Materiales de `construtec_account_payment_order_19` (elegir una entrada del catálogo llena Material/Proveedor Sugerido/Precio Estimado y recalcula los totales, y el picker de esa línea solo ofrece Bienes por su propio `domain=`) — todo funcionando de punta a punta en un solo Odoo (Enterprise).

**Lo que sigue sin poder probarse localmente, sin cambios respecto a antes**: el salto RPC real Enterprise→Community por red - Community y Enterprise comparten el mismo puerto/`data_dir` por defecto localmente y no corren a la vez en este entorno de desarrollo, y los 4 parámetros de sistema en Enterprise siguen sin configurarse en ningún ambiente real. Verificado que el intento de sync remoto falla limpio con el mensaje esperado (`sync_state='error'`, `sync_error` describiendo los parámetros faltantes) cuando no están configurados - comportamiento correcto, no un bug.

## Buscador de facturas por Número/Serie FEL, No. Autorización, Proveedor o NIT (2026-10-21)

Pedido del usuario: en las Requisiciones de Pago (Viáticos, Materiales y Pago Directo), al buscar un documento en el
selector de facturas ("Facturas de Gastos" / "Factura a Pagar", que usan este modelo), poder buscar escribiendo por
**Número FEL**, **Serie FEL**, **No. Autorización** o **Proveedor**.

- **Vista de búsqueda** de `construtec.sat.invoice.mirror`: campos `numero_documento` ("Número FEL", el primero, que
  es la búsqueda por defecto al escribir), `serie` ("Serie FEL"), `numero_autorizacion`, `partner_name` y
  `partner_vat` ("NIT del Proveedor"). El selector de la requisición (`widget="many2many"`, botón "Agregar") usa esta
  misma vista, así que al escribir ofrece "Buscar Número FEL por…", "Buscar Serie FEL por…", etc.
- **`_rec_names_search`** con esos mismos campos: la búsqueda rápida (escribir directo en un campo que apunte a
  este modelo) también encuentra por cualquiera de ellos.
- **`_compute_display_name`**: `Serie-Número · Proveedor` (ej. "FA77-123456 · Ferretería El Martillo"). Si falta
  serie o número usa el número, o el No. Autorización. Antes el modelo no tenía `name` y se mostraba como
  `construtec.sat.invoice.mirror,ID`, por ejemplo en las etiquetas de facturas pendientes de la Requisición.

Verificado con `odoo-bin shell` en `construtec_test`:
- `name_search` encuentra por número, serie, autorización, proveedor y NIT.
- El nombre se muestra bien.
- La vista de búsqueda trae los 5 campos.

Cambio idéntico en las tres copias. Enterprise carga limpio. **No verificado en el navegador.**

## `construtec.sat.invoice.mirror` retirado: la réplica es la única copia (2026-10-23)

Pedido del usuario: los Documentos SAT ya no se guardan dos veces. Se eliminaron el modelo
`construtec.sat.invoice.mirror`, su vista, sus permisos, `fetch_vendor_invoices()` y
`_sync_vendor_invoices_from_enterprise()`. Lo que se dice en este archivo sobre "Facturas de Proveedor"
es historia.

- **La réplica `construtec.sat.document` absorbe lo que daba la copia vieja**:
  - `move_amount_residual` y `move_payment_state` (ya existían);
  - `linked_order_name` ("Ya Vinculada A") y `disponible_pago` (índice), los dos nuevos;
  - búsqueda por número, serie, autorización, proveedor y NIT (`_rec_names_search`);
  - `display_name` legible;
  - columnas y filtro "Disponibles para Pago" en la vista.
- **`_sync_sat_documents_from_enterprise()`** (lo llaman el cron y "Sincronizar ahora"), en tres pasos:
  1. Trae completos los documentos de los últimos 7 días.
  2. Pide el estado de pago (`fetch_sat_document_status()`) de todo documento de compra pendiente o
     convertido, sin ventana de días, más los que Community tenía disponibles. Los que no tiene completos
     los trae por id (`fetch_sat_documents(..., ids=...)`).
  3. Actualiza el estado de los demás.

  Así el saldo ya no queda viejo por la ventana de 7 días, que era el riesgo de tener dos copias.
- **Disponible para pago**:
  - un documento pendiente cuenta como saldo = `monto_total`, sin pagar;
  - uno convertido, si su factura es de proveedor, está publicada y no está pagada.
- En Enterprise estos campos los calcula `construtec_account_19` sobre el modelo real.
- Versión 19.0.1.1.0. Los vínculos de las requisiciones los migra `construtec_account_payment_order_19`
  (19.0.1.20.0).

## Sincronizaciones desglosadas (2026-12-01, 19.0.1.2.0)

Cada dato que Community jala de Enterprise es ahora una **tarea** (`construtec.sync.task`, en `construtec_account_payment_order_19`), con su cron, su orden por dependencia y su cola de reintento (ver el CLAUDE.md de ese módulo). Lo que cambió aquí:

- **Sin cron propio.** `data/ir_cron_materials_catalog_sync.xml` y `_cron_sync_materials_catalog_from_enterprise()` se eliminaron (antes un solo cron corría catálogo + proveedores + Documentos SAT en cadena). Ahora son las tareas `catalogo_materiales` y `docs_sat` (nivel 0), cada una con su cron en `construtec_account_payment_order_19/data/sync_tasks.xml`. Los botones «Sincronizar ahora» de Ajustes pasaron a la lista «Sincronizaciones».
- **`construtec.materials.vendor.mirror` ya no se llena** (decisión del usuario, 2026-12-01). Se conserva todo lo que ya tiene, pero `_sync_vendor_catalog_from_enterprise()` es un stub que no consulta Enterprise, «Cargar Cotización» no crea filas ahí (un proveedor nuevo viaja solo como texto) y el campo «Proveedor Sugerido» no permite «Crear». Los proveedores viven en `res.partner` (etiqueta Proveedores), importados por la tarea `contactos`.
- **Documentos SAT por cursor.** `fetch_sat_documents(..., extra_domain, limit)` trae solo lo modificado desde el último cursor (`write_date`, paginación por `(write_date, id)`, lotes de `batch_size`) en lugar de la ventana de 7 días; primera corrida = todo, en lotes. Si el marco de tareas no está instalado, cae en la ventana de 7 días como antes (`'construtec.sync.task' in self.env`).
- **`partner_origin_id`** (Integer) en la réplica `construtec.sat.document`: el id del contacto en Enterprise de cada documento. La tarea `contactos` importa los proveedores por ese id y no por texto de NIT (los formatos de NIT no siempre coinciden). Solo es un número de referencia, nunca una relación.
- **En Enterprise** este módulo es idéntico, pero la réplica queda sustituida por el modelo real de `construtec_account_19` (mismo `_name`), así que `partner_origin_id` y `enterprise_write_date` no llegan a existir allá: es inofensivo y ya pasaba con otros campos de la réplica.
