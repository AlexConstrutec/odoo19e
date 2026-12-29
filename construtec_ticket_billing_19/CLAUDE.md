# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this module is

`construtec_ticket_billing_19` is the **receiving side** of a two-way integration with `construtec_helpdesk_field_service` (Community, `Odoo19C`): Community pushes a read-only-ish mirror of each Helpdesk Ticket (number, name, `costo_total`, stage, client) via Odoo's own built-in `/jsonrpc` API whenever the ticket's cost/stage changes, and this module lets the accountant link one or several of those mirrored tickets to a real Enterprise `account.move` (customer invoice). Community then pulls back the resulting `billing_state` (Sin Facturar/Facturado/Cobrado) periodically. `depends: ['account']` only — deliberately does **not** depend on `construtec_account_payment_order_19` or `construtec_account_19`; the invoice link is a plain `Many2one` to core `account.move`, no SAT/Documentos SAT involvement needed.

Part of the "Facturación de Tickets" feature — see `construtec_helpdesk_field_service/CLAUDE.md` (Community side) for the full push/pull design and the plan that was presented to and approved by the user before building either side.

## Why a separate mirror model, not a real business object

Community and Enterprise are **separate databases** with unrelated primary keys — a `partner_id` in Community's ticket means nothing here. `construtec.helpdesk.ticket.mirror` therefore stores `number`/`name`/`stage_name`/`partner_name` as **plain text**, not `Many2one`s (same discipline as `construtec.materials.catalog.mirror`/`helpdesk.material.requisition.mirror`). The one deliberate exception is `move_id` (`Many2one account.move`) — that IS a real local relation, because the accountant links it by hand, inside this same database, to a real invoice that also lives here.

## `sync_from_community(vals)`: upsert by `number`, not create-only

Unlike `helpdesk.material.requisition.mirror` (a pure create-only audit trail), this model needs **upsert**: Community re-pushes the whole ticket (including a growing `costo_total`) every time `payment_order_ids`/`stage_id` changes, and a ticket needs to keep the SAME mirror row so `move_id` (chosen once by the accountant) never gets orphaned by a duplicate. `number` (the ticket's own number in Community, e.g. `HT00094`) is the upsert key — never an id, since ids aren't shared between the two databases. Same pattern as `construtec.materials.catalog.mirror::sync_from_enterprise()` (`construtec_sat_catalog_sync_19`, Community): search-or-create by the stable key, deliberately **without `sudo()`** — see "Security" below for what group the calling integration user needs.

## `billing_state`: always derived from the real invoice, never written by hand

`billing_state` (`no_facturado`/`facturado`/`cobrado`) is `compute='_compute_billing_state', store=True`, `@api.depends('move_id.state', 'move_id.payment_state', 'move_id.reconciled_payment_ids')` — it can **never** drift from the actual invoice, because there is nothing else that writes to it:

- `move_id` empty, or `state != 'posted'` → `no_facturado`.
- Posted, `payment_state` not in `('paid', 'in_payment')` → `facturado`.
- Posted, `payment_state in ('paid', 'in_payment')` → `cobrado`, and `payment_id` (Many2one `account.payment`, also compute+store, same method) resolves to `move_id.reconciled_payment_ids[:1]` — **MVP**: if a factura has several partial payments reconciled, only the first is exposed. Revisit if partial-payment tracking per ticket is ever needed.

`account.move.reconciled_payment_ids` (Many2many, core field, confirmed by reading `..\odoo\addons\account\models\account_move.py` before using it — do not assume a field name here without checking, this model changes across Odoo versions) already resolves the real `account.payment`(s) reconciled against the invoice via `account.move.line`/`account.partial.reconcile` internally; no manual reconciliation-chain traversal needed.

## `account.move` gets a reverse `ticket_mirror_ids` + a smart button

`models/account_move.py` (`_inherit`) adds `ticket_mirror_ids` (One2many, `move_id`) so the accountant sees, right on the invoice form, every Community ticket already linked and their running `costo_total` (a new "Tickets (Community)" notebook page, `views/account_move_views.xml`, `invisible="move_type != 'out_invoice'"` — this is customer billing, not vendor bills) — plus a stat button (`ticket_mirror_count`) in the button box. The page's field uses `widget="many2many"` on the One2many (same deliberate trick already documented in `construtec_account_payment_order_19/CLAUDE.md` for `factura_ids`/`pago_ids`) so the accountant can search/attach *existing* mirror rows instead of trying to create new ones inline (`create="0"` on the nested list — mirrors are only ever created by `sync_from_community()`).

## Security: reutiliza `account.group_account_manager`, sin grupo dedicado (2026-09-04)

**Diseño original (retirado)**: un grupo dedicado de mínimo privilegio, `group_ticket_billing_sync_integration` (`security/ticket_billing_security.xml`), create+write+read SOLO sobre `construtec.helpdesk.ticket.mirror` — nada más. El usuario explícitamente pidió lo contrario ("reutiliza los grupos, no crea grupos nuevos") tras ver que el módulo nunca se había instalado en producción — el momento correcto para el cambio, sin datos/usuarios reales todavía dependiendo del grupo viejo.

**Diseño actual**: `security/ir.model.access.csv` tiene una sola fila de escritura, sobre **`account.group_account_manager`** ("Facturación: Administrador", grupo nativo ya usado en todo este proyecto para acciones privilegiadas de contabilidad) con **read+write+create+unlink completo** — el usuario de integración se agrega a ESE grupo, no a uno nuevo. `account.group_account_invoice` conserva su fila de solo read+write (sin create/unlink) para el personal normal de contabilidad, sin cambios.

**Trade-off aceptado explícitamente, no un descuido**: esto es más amplio que el grupo dedicado anterior — cualquier humano con "Facturación: Administrador" (no solo la integración) ya tenía create/unlink aquí, y la superficie de la API Key de integración crece de "solo este modelo" a "todo lo que ese grupo alcanza en Contabilidad" si llegara a filtrarse. Confirmado con el usuario vía `AskUserQuestion` antes de implementar (eligió expresamente el nivel Administrador, no el básico de Facturación) - prioriza simplicidad de Ajustes/menos grupos que administrar sobre superficie de ataque mínima.

**Deliberadamente reutiliza la MISMA integración ya provisionada para `construtec_account_payment_order_19`** (confirmado con el usuario 2026-09-03) — sin usuario dedicado aparte para facturación de tickets. Consistente con la reutilización de credenciales ya en el lado Community (`construtec_helpdesk_field_service/tools/enterprise_sync_api.py` lee `company.payment_order_sync_url/_db/_login/_api_key` directo, los mismos 4 campos ya configurados para Órdenes de Pago). El único paso en Enterprise es **agregar `account.group_account_manager` a ese usuario ya existente** (Ajustes > Usuarios y Compañías > Usuarios > ese usuario > pestaña *Access Rights*, o directo en la ficha del usuario el campo "Facturación" = Administrador) — nunca crear un segundo usuario de integración solo para esto.

## Menu placement

`account.menu_finance_receivables` ("Customers", not "Vendors" — this is billing tickets to clients) — a standalone "Tickets (Community)" list/form, filtered to "Listos para Facturar" by default (`context: {'search_default_listos_para_facturar': 1}` — Hecho + Sin Facturar combined, see below), so the accountant opens straight into what's actually ready to invoice.

## `is_closed`: no se puede facturar un ticket que no está hecho (2026-09-04)

Requisito explícito del usuario, confirmado vía `AskUserQuestion` (eligió el filtro **duro**, no solo visual): un ticket todavía abierto en Community no debe poder vincularse a una Factura en Enterprise, aunque el contable lo busque a propósito.

- **`is_closed`** (Boolean, nuevo, este modelo) — espejo de `helpdesk.ticket.closed` (Community, `related="stage_id.closed"`) al momento del último empuje. `_prepare_ticket_sync_vals()` (Community, `construtec_helpdesk_field_service/models/helpdesk_ticket.py`) ahora manda `is_closed: self.closed` — no hizo falta ningún disparador nuevo, un cambio de etapa ya dispara `_sync_ticket_to_enterprise()` vía el `write()` existente (`'stage_id' in vals`).
- **Filtro duro en el selector de la Factura** (`account.move.ticket_mirror_ids`, `views/account_move_views.xml`): en vez de poner `domain=` directo sobre `ticket_mirror_ids` (revienta exactamente igual que el bug real ya documentado en `construtec_account_payment_order_19/CLAUDE.md` para `factura_ids`/`pago_ids` - un domain sobre un One2many se aplica también al LEER, no solo al buscar candidatos, así que un ticket ya vinculado desaparecería de la factura en cuanto cambiara de estado, ej. al postear), se usa el mismo patrón ya probado ahí (`anticipos_disponibles_ids`/`available_payment_method_line_ids`): un campo Many2many auxiliar **`available_ticket_mirror_ids`** (`account_move.py`, compute no-stored) calcula `Mirror.search([('billing_state','=','no_facturado'), ('is_closed','=',True)])` **más los ya vinculados a esta misma factura** (`| move.ticket_mirror_ids` — así uno que deja de calificar después, ej. al postear, nunca desaparece de su propia factura). La vista pone `domain="[('id', 'in', available_ticket_mirror_ids)]"` sobre `ticket_mirror_ids`, con el auxiliar oculto (`invisible="1"`) en la misma página.
- **Lista/búsqueda de "Tickets (Community)"**: nuevo filtro combinado "Listos para Facturar" (`billing_state='no_facturado' AND is_closed=True`) — es el nuevo default de la acción, reemplazando al antiguo "Sin Facturar" solo. "Sin Facturar"/"Hecho" siguen existiendo como filtros individuales, por si el contable quiere ver todo lo que llega sin importar si ya está listo. Columna `is_closed` ("Hecho") agregada a la lista y al formulario.

Verificado con `odoo-bin shell` en `construtec_test`: un ticket abierto (`is_closed=False`) y uno ya facturado (`billing_state='facturado'`, tras postear su propia factura) **no** aparecen en `available_ticket_mirror_ids` de una factura nueva; uno hecho y sin facturar sí aparece. Vinculado ese último a la factura y posteada (pasa a `billing_state='facturado'`), **sigue** apareciendo en `ticket_mirror_ids` de esa misma factura pese a ya no calificar para el domain — confirma que no se reabrió el bug de "desaparición" ya documentado en el otro módulo. `-u` limpio en `construtec_test`, sin `ERROR`/`CRITICAL` nuevos.

## `ticket_label`: evita mostrar `number`/`name` como dos columnas casi siempre idénticas (2026-09-04)

Reportado por el usuario en el selector de tickets de una Factura: "No. Ticket" y "Ticket" mostraban el mismo texto lado a lado. Causa: en Community, `helpdesk.ticket.name` se autocompleta con el propio `number` cuando el ticket nunca tuvo un título real (`create()`, `construtec_helpdesk_mgmt`) - así que en el caso normal, `number`/`name` llegan idénticos a este espejo.

**Fix**: `ticket_label` (Char, compute+store, `@api.depends('number', 'name')`) - mismo criterio exacto que `helpdesk.ticket._compute_display_name()` (Community): `number` a secas si `name` está vacío o es igual a `number`; `"{number} - {name}"` solo cuando de verdad difieren (un título real). Reemplaza las columnas separadas `number`/`name` por una sola (`ticket_label`, string "Ticket") en la lista standalone y en la lista anidada dentro de la Factura (`ticket_mirror_ids`) - `number`/`name` quedan como columnas `optional="hide"` en la lista standalone, por si hace falta buscar/ver el dato crudo. El formulario (`h1`/`h3`) también oculta el `h3` de `name` cuando coincide con `number` (`invisible="not name or name == number"`).

**Nota de UI real, no asumida**: el diálogo "Agregar" del widget `many2many` sobre `ticket_mirror_ids` (Factura → pestaña Tickets) usa la vista de LISTA STANDALONE del modelo (`construtec_helpdesk_ticket_mirror_view_list`), no la lista anidada definida dentro de `account_move_views.xml` - confirmado por captura real del usuario, que mostraba columnas (`Hecho`, `Factura`) que solo existen en la lista standalone. Por eso el fix se aplicó en AMBOS lugares para quedar consistente en toda la UI, aunque solo uno de los dos alimenta ese diálogo específico.

Verificado con `odoo-bin shell`: `number == name` → `ticket_label == number`; `number != name` (título real) → `ticket_label == "number - name"`; sin `name` → `ticket_label == number`. `-u` limpio en `construtec_test`, sin `ERROR`/`CRITICAL` nuevos.

## Bug real: `community_url` nunca llegaba a poblarse - Community no mandaba `origin_record_id`/`origin_base_url` (2026-09-04)

Reportado por el usuario: quería un link visible, justo en el momento de vincular un ticket a una Factura, para poder consultar el ticket real en Community sin salir de Enterprise. El campo `community_url` (compute, `@api.depends('origin_record_id', 'origin_base_url')`) y el grupo "Vínculo Community / Enterprise" en el formulario **ya existían** desde el diseño original de este módulo - mismo patrón exacto que `account.payment.order.community_url` (`construtec_account_payment_order_19`) - pero **nunca se veía nada** porque `origin_record_id`/`origin_base_url` se quedaban vacíos para siempre.

**Causa real**: `_prepare_ticket_sync_vals()` (`construtec_helpdesk_field_service/models/helpdesk_ticket.py`, Community) nunca mandaba esos dos campos en el payload del push - a diferencia de `account.payment.order._prepare_sync_vals()`, que sí los manda desde que se construyó ese mecanismo. Un descuido real al construir el push de tickets, no un cambio de diseño.

**El fix**: `_prepare_ticket_sync_vals()` ahora también manda `origin_record_id: self.id` y `origin_base_url: self.get_base_url()` - mismo criterio exacto que el otro módulo. `sync_from_community()` (este módulo) no necesitó ningún cambio - ya escribía cualquier clave del payload tal cual, incluidas estas dos, solo que nunca las recibía.

**Además, se agregó `community_url` (`widget="url"`) como columna visible en los dos lugares donde de verdad se "está vinculando"** (antes solo se veía dentro del formulario individual de un ticket, un lugar al que nadie entra durante el flujo real de facturación):
- La lista standalone (`construtec_helpdesk_ticket_mirror_view_list`) - es la que alimenta el diálogo "Agregar" del selector `ticket_mirror_ids` en la Factura (confirmado en la sesión anterior: ese diálogo usa esta vista, no la lista anidada del formulario de la Factura).
- La lista anidada dentro de la pestaña "Tickets (Community)" de la propia Factura (`account_move_views.xml`) - para revisar un ticket ya vinculado sin salir de ahí.

Verificado con `odoo-bin shell`: `sync_from_community()` con un payload que incluye `origin_record_id`/`origin_base_url` (simulando el push ya corregido de Community) arma correctamente `community_url = '<origin_base_url>/web#id=<origin_record_id>&model=helpdesk.ticket&view_type=form'`. `-u` limpio en ambos lados (`construtec_helpdesk_field_service` en Community, `construtec_ticket_billing_19` en Enterprise), sin `ERROR`/`CRITICAL` nuevos.

## `analytic_account_id` + distribución analítica automática de la Factura (2026-09-04)

Pedido explícito del usuario, con ejemplo numérico propio: la Cuenta Analítica (Ubicación) de cada Ticket debe viajar hasta este espejo, y cuando la Factura tiene varios Tickets vinculados de distintas Cuentas Analíticas, la `analytic_distribution` de la(s) línea(s) de la Factura debe repartirse proporcionalmente sola - "si son quince tickets, siete de una cuenta analítica, tres de otra, cuatro de otra y uno de otra, que sea el porcentaje. Es en automático."

- **`construtec.helpdesk.ticket.mirror.analytic_account_id`** (Many2one `account.analytic.account`, nuevo) - relación REAL, no texto - resuelta al sincronizar vía `analytic_enterprise_ref` (`_resolve_analytic_enterprise_ref()`, este modelo), **mismo patrón exacto** que `account.payment.order._resolve_analytic_enterprise_ref()` (`construtec_account_payment_order_19`): el ref YA es el id real en Enterprise (Community solo espejea esa cuenta, nunca la crea), así que un `browse()` directo alcanza. **Diferencia deliberada con ese otro método**: aquí Community manda `analytic_enterprise_ref` en CADA push (incluso `False`), así que la clave, cuando está presente, es la fuente de verdad completa - se sobreescribe siempre (nunca solo agrega), para que quitar la Ubicación en Community también la limpie aquí, no se quede pegada.
- **Lado Community** (`construtec_helpdesk_field_service/models/helpdesk_ticket.py`): `_prepare_ticket_sync_vals()` ahora manda `analytic_enterprise_ref: self.analytic_account_id.enterprise_analytic_ref or False`. `write()` gana `analytic_account_id` a la lista de campos que disparan el push (antes solo `stage_id`) - la Ubicación normalmente se fija ANTES de que el ticket llegue a Hecho, no tenía sentido esperar a ese momento para que viajara.
- **`account.move._compute_ticket_analytic_distribution()`**: cuenta los Tickets vinculados (`ticket_mirror_ids`) **por CANTIDAD**, no por `costo_total` ponderado - así lo describió el usuario con su propio ejemplo, no se asumió lo contrario. Tickets sin `analytic_account_id` (todavía sin Ubicación en Community) quedan **fuera del reparto por completo** - ni cuentan en el denominador ni reciben porcentaje. Redondeo a la precisión nativa `decimal.precision` "Percentage Analytic" (la misma que usa internamente `analytic.mixin._sanitize_values()`) con el remanente de redondeo absorbido por la Cuenta con más tickets (empate → mayor id), para que la suma cierre siempre en exactamente 100.00 - verificado con el propio ejemplo del usuario (15 tickets, 7/3/4/1) → `46.66/20.0/26.67/6.67`, suma exacta 100.0 (el grupo de 7 absorbe el `-0.01` de arrastre).
- **`_apply_ticket_analytic_distribution()`**: aplica ese reparto **solo a las líneas de factura que todavía NO tienen su propia `analytic_distribution`** - mismo criterio "rellena vacíos, nunca pisa una decisión manual" usado en todo este proyecto (ej. `cuenta_contable_id` en `construtec_account_19`). Excluye líneas de sección/nota (`display_type`), que no tienen efecto contable real.
- **Disparo automático, sin botón** (pedido explícito - "es en automático"): `@api.onchange('ticket_mirror_ids', 'invoice_line_ids')` para el formulario en vivo, más `create()`/`write()` sobrescritos (cuando `'ticket_mirror_ids'`/`'invoice_line_ids'` viene en los vals) para que también funcione desde una llamada por API/script, no solo desde el formulario web.
- **Vista**: `analytic_account_id` visible (solo lectura) en el formulario y como columna en ambas listas (`construtec_helpdesk_ticket_mirror_view_list` y la lista anidada en `account_move_views.xml`) - visibilidad simple, sin domain nuevo (a diferencia de `is_closed`/`billing_state`, esto es puramente informativo, no filtra nada).

Verificado con `odoo-bin shell`, replicando el ejemplo exacto del usuario (15 tickets: 7/3/4/1 entre 4 Cuentas Analíticas distintas) - la línea de la Factura queda con `{A1: 46.66, A2: 20.0, A3: 26.67, A4: 6.67}`, suma exacta 100.0; una línea con `analytic_distribution` ya puesta a mano nunca se sobreescribe al vincular tickets después; tickets sin Cuenta Analítica quedan correctamente fuera del reparto (no distorsionan el porcentaje de los demás). Por separado, `sync_from_community()` con `analytic_enterprise_ref` resuelve la relación real al primer push, y la limpia correctamente si Community la quita en un push posterior. `-u` limpio en ambos lados (`construtec_helpdesk_field_service` en Community, `construtec_ticket_billing_19` en Enterprise), sin `ERROR`/`CRITICAL` nuevos.

**Pendiente real, no construido todavía**: si una misma Factura tiene VARIAS líneas de producto/servicio (no solo una consolidada), hoy el mismo reparto se aplica IGUAL a cada línea en blanco - no hay forma de decir "esta línea específica es solo del Ticket X". Suficiente para el caso descrito por el usuario (una línea de servicio consolidada por Factura); si se necesita reparto por línea a futuro, sería una pasada aparte.

## Verified

`odoo-bin shell` against `construtec_test` (`Odoo19E`): `sync_from_community()` creates on first call, upserts (same id, updated `costo_total`) on a second call with the same `number` — never duplicates; linking `move_id` to a draft invoice keeps `billing_state='no_facturado'`; posting the invoice (unpaid) flips it to `facturado`; two different mirror tickets sharing the same `move_id` both read `facturado`/`cobrado` together and `account.move.ticket_mirror_count == 2`; registering full payment via `account.payment.register` flips both to `cobrado` with `payment_id` resolved; `action_view_ticket_mirrors()` builds the correct domain. `-u`/`-i` clean on `construtec_test`, no new `ERROR`/`CRITICAL` in `odoo.log` (only pre-existing, differently-dated noise already documented in the top-level `Odoo19E\server\odoo19e\CLAUDE.md`).

## Dual-repo deployment

Installed verbatim in both `odoo19e` and `odoo19enterprise` (same convention as `construtec_account_payment_order_19`, `construtec_materials_sync_19`, etc.) — any change here must be copied to both and committed/pushed in both.

## Tres costos por ticket (2026-10-19)

El espejo (`construtec.helpdesk.ticket.mirror`) ahora recibe y muestra **tres** costos que Community calcula y envía en cada empuje (`sync_from_community()`
es un upsert genérico, no necesitó cambios): `costo_plan` ("Costo por Plan": tickets consumidos con recargos × precio por ticket del cliente),
`costo_total` ("Costo por Requisiciones de Pago": el nombre se conserva por compatibilidad, antes era el único costo) y `costo_general` ("Costo Total" =
plan + requisiciones). Están en el formulario y la lista del espejo y en la pestaña "Tickets (Community)" de la factura (con totales). Migración `19.0.1.1.0`:
las filas ya recibidas quedan con `costo_general = costo_total` (el plan no existía) hasta que Community reenvíe el ticket. Un empuje del formato anterior
(solo `costo_total`) sigue siendo válido. **Desplegar este módulo antes que Community**: el upsert escribe las claves tal cual y fallaría con un campo
inexistente. Probado en `construtec_test` (instalación, upsert, formato anterior, vistas y migración).

## Requisiciones de Pago vinculadas al Ticket (2026-10-24, versión 19.0.1.2.0)

Pedido del usuario: en Enterprise debe saberse qué ticket originó cada requisición (no solo la cuenta analítica).
El módulo ahora depende de `construtec_account_payment_order_19`.

- `account.payment.order.ticket_mirror_id` (Many2one al espejo, solo lectura) y `construtec.helpdesk.ticket.mirror.
  payment_order_ids` (One2many). Se ve en el formulario, la lista y la búsqueda de requisiciones (agrupar por Ticket),
  y como lista dentro del formulario del espejo.
- Llega por **número de ticket**, por dos caminos (cubre cualquier orden de llegada):
  - la requisición trae `ticket_number` (`create()` lo saca de vals; si el espejo no existe aún, crea uno solo con el
    número - `_get_or_create_by_number()` - que el siguiente envío del ticket completa);
  - el ticket trae `payment_order_refs` (nombres en Community = `external_ref`): `_link_payment_orders()` vincula las que
    ya existen y suelta las que ya no le pertenecen. Un envío sin esa clave no toca los vínculos.
- `sudo()` al escribir las requisiciones: el usuario de integración no necesita permiso de escritura sobre ellas.

Verificado en `construtec_test` (11 casos, rollback). **No verificado en el navegador.**


## Costeo real del ticket según sus requisiciones (2026-10-27)

El espejo calcula, desde `payment_order_ids` (requisiciones vinculadas, En Compras/Aprobadas/Aplicadas/Liquidadas): **Viáticos**,
**Materiales** y **Pagos Directos** (su `monto`, lo pedido), **Facturas Vinculadas** y **Traslados de Bodega** (lo real, ver
`construtec_account_payment_order_19`) y **Costo Real** = facturas + traslados. No se empujan desde Community: se recalculan aquí
(`_compute_costeo_real`) cada vez que cambia una requisición, así quien factura ve siempre el costo real actual.
Se muestran en el formulario del ticket (grupo "Costeo Real"), en la lista (columna Costo Real) y en el selector de tickets de la
factura. Versión 19.0.1.3.0.

## Área de Negocio en la distribución analítica (2026-11-05, versión 19.0.1.4.0)

- Reutiliza el plan **"Área de Negocio"** que ya creó `construtec_account_19` (no se creó un plan "Área" aparte). El espejo del ticket y la requisición guardan `area_analytic_account_id`, resuelto desde `area_analytic_enterprise_ref` (Community lo manda en cada push del ticket; la requisición lo manda al crearse, es una foto).
- Factura de venta: `_compute_ticket_analytic_distribution()` reparte por combinación (ubicación, área): llaves `"id1,id2"`, `"id2"` o `"id1"` según lo que tenga cada ticket. Las ubicaciones ya viven en planes distintos al de área, así que Odoo acepta ambas cuentas en un renglón sin mover ninguna cuenta de plan.
- Orden de Compra desde la requisición: `action_generar_orden_compra()` (override aquí, el módulo compartido no se tocó) agrega el área a las líneas cuyo reparto sigue siendo el original.
- Probado en `enterprise_test_4_noviembre` (shell, rollback): resolución del ref, reparto `{'18,301': 50, '301': 25, '18': 25}` en la factura, requisición con área. La generación real de la OC no se probó.

## Costos directos del ticket (antes "Intervenciones") (2026-11-05, versión 19.0.1.5.0)

- Community manda `costo_intervenciones` y `intervention_lines` (origin_id/fecha/tecnico/observacion/monto) en cada empuje del ticket. El espejo guarda el total y reemplaza sus líneas (`construtec.helpdesk.ticket.mirror.intervention`, solo lectura) por el conjunto recibido. Se muestran en el formulario del espejo. El total ya viene dentro de `costo_general`. Desplegar Enterprise antes que Community (si no, el write de `costo_intervenciones` falla).
- Probado en `enterprise_test_4_noviembre` (shell, rollback): upsert y reemplazo de líneas.

## Ticket padre / proyecto (2026-11-09, versión 19.0.1.6.0)

- Community manda `parent_number` en cada empuje. El espejo guarda `parent_id` (resuelto por número; si el padre no ha llegado se crea un espejo con solo el número; un ticket nunca es su propio padre) y `child_ids`. `costo_proyecto` / `costo_real_proyecto` (stored) = costo del padre + el de sus hijos, **calculados aquí** a partir de los espejos. Formulario: grupo "Tickets del proyecto"; lista: columnas opcionales. Probado en `enterprise_test_4_noviembre` (shell).

## Costos directos: estado de comunicación (2026-11-09, versión 19.0.1.7.0)

- Cada línea espejo (`construtec.helpdesk.ticket.mirror.intervention`) trae `comunicado` y `comunicado_fecha` (si Community ya se lo comunicó al cliente). Se ve en la lista de "Costos directos" del espejo. Probado en `enterprise_test_4_noviembre` (actualización limpia).

## Renombre (2026-11-09, 19.0.1.7.1)

"Costos directos" se llama ahora "Trabajos realizados con costos" (solo etiquetas del espejo y de su vista).

## Distribución analítica Ubicación + Área en pagos y facturas de proveedor (2026-11-16, versión 19.0.1.8.0)

Pedido del usuario: la cuenta analítica del ticket (Ubicación) y la del equipo (Área) llevan 100 % cada una en los asientos de
pagos y facturas: un renglón con llave `"ubicación,área": 100`. Ya existían la factura de venta y la Orden de Compra; se agregó:
- `account.payment.order._ticket_analytic_distribution()` / `_apply_ticket_analytic_to_lines()`: ubicación = la de la requisición (o la del
  espejo), área = foto del equipo (o la del espejo). Solo líneas sin distribución propia.
- Se aplica a facturas de proveedor ligadas a la requisición (`account.move` create/write), pagos (`account.payment.action_post`) y el
  asiento de conciliación (`action_conciliar`). La migración `19.0.1.8.0` lo aplica a lo ya existente.
- Sin Área solo viaja la Ubicación; el Área exige que el equipo tenga su cuenta de área en Community y que el ticket se reenvíe.
- Límite: pagos de clientes a facturas de venta no se tocan.
- Probado en `enterprise_test_4_noviembre` (shell, rollback). Sin probar en navegador.

### Ajuste 19.0.1.8.1 (2026-11-16): ampliar "solo Ubicación" a Ubicación + Área
`_apply_ticket_analytic_to_lines()` ya no solo llena líneas vacías: también cambia las que tienen exactamente `{ubicación: 100}` a
`{"ubicación,área": 100}` (una distribución distinta, fijada a mano, no se toca). `_apply_ticket_analytic_to_documents()` aplica a facturas
de proveedor, pagos y asiento de la requisición; se llama al reenviar el ticket si cambió la Ubicación o el Área (`sync_from_community`) y en
la migración `19.0.1.8.1`. Hallazgo en producción (2026-11-16): el plan de áreas se llama "AREAS CONSTRUTEC" (9 cuentas); solo TKT-0157 tenía área.

### 19.0.1.9.0 (2026-11-16): notas de crédito/débito y pagos desde la factura
- `_apply_requisicion_analytic_distribution()` cubre `in_invoice` (incluye notas de débito) e `in_refund` (notas de crédito) ligados a una requisición.
- `account.partial.reconcile.create()` (`models/account_partial_reconcile.py`): un pago conciliado con una factura/nota de proveedor de requisición toma la
  distribución de la requisición; un pago de cliente conciliado con una factura de venta con tickets toma la de la factura. Solo líneas sin distribución propia.
- `_apply_ticket_analytic_to_documents()` y la migración `19.0.1.9.0` aplican lo mismo a lo ya existente.
- **Pendiente (decisión del usuario)**: Documento SAT (`construtec.sat.document`, `construtec_account_19`) no hereda aún Ubicación/Área de la requisición: su campo
  `area_negocio_id` apunta al plan "Área de Negocio" (módulo, sin desplegar) y producción usa el plan "AREAS CONSTRUTEC"; hay que unificar el plan.

### 19.0.1.9.1 (2026-11-16): documentos SAT
`_apply_ticket_analytic_to_documents()` también llama `construtec.sat.document._heredar_analitica_de_requisicion()` (si el modelo existe). La migración de
`construtec_account_19` 1.15.0 corría antes de cargar los campos de este módulo (`ticket_mirror_id`, `area_analytic_account_id`) y dejó 61 documentos sin área: esta
migración lo repite ya con todo cargado. Lección: una migración que lee campos de otro módulo posterior en el orden de carga no los ve.


## 19.0.1.9.2 (2026-11-16): `_link_payment_orders` no suelta requisiciones creadas en Enterprise
Al reenviar un ticket, Community manda sus requisiciones (`refs`) y Enterprise soltaba toda requisicion ligada al espejo que no viniera en la lista. Una creada en Enterprise (origin local, sin `external_ref`) y ligada a mano a un ticket se perdia en cada reenvio. Ahora solo se sueltan las `origin = synced`.

## Ciclo del ticket en la factura de cliente (2026-11-16)
- La factura solo ofrece tickets **Hechos** y sin facturar (`is_closed` + `billing_state='no_facturado'`); Community envía los tickets en cualquier etapa.
- Hecho → vincular a la factura → **Facturado** al postearla → **Cobrado** al pagarse (`billing_state` calculado, nunca a mano).
- Factura **cancelada**: `account.move.write()` suelta los tickets (`move_id=False`) y vuelven a Hecho, libres para otra factura.
  Factura **borrada**: el Many2one sin `ondelete` hace `set null`. Factura reabierta a borrador: el ticket sigue vinculado pero Sin Facturar.
- Community lo lee en su pull (`billing_state`/`move_id`), así que su ticket también regresa a Sin Facturar.

## Ticket de la requisición, visible siempre y editable en las creadas aquí (2026-11-17)
- El campo **Ticket** (`ticket_mirror_id`) se ve siempre en la requisición de Enterprise. Es de solo lectura salvo en las creadas en Enterprise (`origin = 'local'`) que no estén Liquidadas, Canceladas ni Rechazadas: ahí se elige a mano (sin "Crear"). Las sincronizadas siguen dependiendo de Community.
- Al elegirlo en una requisición local, `write()` toma la Ubicación del ticket si la requisición no tenía una y reparte la distribución analítica en lo ya contabilizado (solo líneas vacías o con solo la Ubicación). El Área sale del espejo del ticket cuando la requisición no tiene una propia.

## Costeo F1 en el espejo del ticket (2026-11-17, v19.0.1.10.0)
- `costo_total` y `costo_general` **dejan de ser valores empujados** desde Community y se calculan aquí: `costo_real` = suma del `costo_real` de cada requisición vigente (facturas sin IVA o pagos, más traslados); `costo_general` = costo por plan + costo real + costos directos. `sync_from_community()` ignora lo que Community mande en esos dos campos.
- Bloques nuevos: `costo_pagos` y `costo_por_justificar`. `costo_facturas` es la base sin IVA.
- Solo cuentan requisiciones En compras, Aprobadas, Aplicadas o Liquidadas.

## Aviso al elegir un ticket en Hecho (2026-11-17, F2)
Un ticket en Hecho ya no debería recibir requisiciones nuevas, pero **solo se avisa, no se bloquea**: al elegir el ticket sale un aviso emergente y, mientras la requisición esté en Borrador, una franja amarilla en el formulario (`ticket_cerrado`). Las requisiciones ya en curso siguen recibiendo pagos, facturas y traslados. Community usa `ticket_id.closed`; Enterprise (solo requisiciones creadas allá) usa `ticket_mirror_id.is_closed`.

## F4: margen, IVA y precio de venta del ticket (2026-11-17, field_service v19.0.1.17.0 / espejo v19.0.1.11.0)
- Campos del ticket (`helpdesk.ticket`): `margen_porcentaje` (%), `margen_monto`, `precio_sin_iva` (= costo total + margen), `iva_monto` (**se digita**, no se calcula) y `precio_total` (= costo total + margen + IVA, campo aparte).
- **Manda el porcentaje**: con `margen_porcentaje` el monto = `costo_general` x % y sigue al costo cuando este cambia; el campo monto sale de solo lectura y, si alguien escribe uno por código/API, `write()` lo corrige. Sin porcentaje, `margen_monto` es un monto fijo que no sigue al costo. Márgenes e IVA no pueden ser negativos.
- Editan margen e IVA Jefe de equipo o superior (`can_edit_service_metrics`); se ven donde se ve el costo total.
- **Enterprise**: Community empuja `margen_porcentaje`, `margen_monto` e `iva_monto`; el espejo calcula `margen_monto` (si hay %), `precio_sin_iva` y `precio_total` con **su propio** costo (ignora el monto empujado cuando hay %), así el precio nunca queda desfasado de las facturas y pagos. Orden de despliegue: Enterprise primero.
- Pendiente: precio total del proyecto (padre + hijos) y F5, aviso de costos cerrados al facturar.

## v1.12.0: espejo del Pedido de Venta de Community (2026-11-27)
Modelo `construtec.sale.order.mirror` (Facturación > Clientes > Pedidos (Community)). Lo llena `sync_from_community()` desde el botón "Enviar a Enterprise" del pedido (`construtec_sale_tickets_19`, Community): upsert por `number` (SOxxxxx), vincula los tickets del pedido (`construtec.helpdesk.ticket.mirror.sale_mirror_id`) y suelta los que ya no pertenecen. Enterprise NO tiene el módulo de Ventas: es referencia plana + factura real.
- "Crear factura borrador" (`action_crear_factura`): factura de cliente con una línea "Pedido SOxxxxx" por `monto_a_facturar` (sin IVA; Finanzas pone impuesto y cuenta) y distribución analítica si todos los tickets comparten Ubicación; amarra **todos** los tickets del pedido a la factura (`move_id`), de modo que su Sin facturar/Facturado/Cobrado se deriva de ella. Un ticket que llega después también queda en la factura.
- `monto_a_facturar` llega igual al total de la cotización y es editable aquí; si se editó (`monto_editado`) o ya hay factura, un reenvío de Community no lo pisa.
- `billing_state`/`payment_id` derivados de la factura (igual que el espejo de tickets); Community los trae con su cron de pull. URL cruzada: `community_url`.
- Permisos: mismos grupos que el espejo de tickets (usuario de integración en "Facturación: Administrador"). Probado por shell en `enterprise_test_4_noviembre` (15/15). Publicar este módulo antes que `construtec_sale_tickets_19` 1.3.0.
- **Costo de vehículo (Flota fase 4, 2026-12-02):** Community manda `costo_vehiculo` y `vehiculo_lines` (origin_id/fecha/tecnico/vehiculo/km/tickets_n/cargo_km/monto/sin_cargo) en cada empuje; el espejo guarda el total y reemplaza sus líneas (`construtec.helpdesk.ticket.mirror.vehiculo`, solo lectura), y `costo_general` lo suma. Desplegar Enterprise antes que Community. Una versión vieja de Community sin esas claves no borra lo recibido.

- **Padre hereda por columna (2026-12-04):** el espejo calcula `plan_proyecto`, `intervenciones_proyecto`, `vehiculo_proyecto`, `viaticos_proyecto`, `materiales_proyecto`, `pago_directo_proyecto`, `pagos_proyecto`, `facturas_proyecto`, `traslados_proyecto`,
  `costo_proyecto` y `costo_real_proyecto` (propio + hijos, un nivel) y muestra la tabla `costos_proyecto_html` (Propio / Hijos / Total) en el formulario del padre.

## Tablas de costos amigables (2026-12-04)
- En lugar de la lista plana de campos, la pestaña Otra Información muestra tablas HTML (`costos_desglose_html`): Costo del ticket (plan, requisiciones con sus tipos como sub-filas, trabajos, vehículo, total y %), Precio de venta
  y "Cómo se formó el costo de las requisiciones" (facturas, pagos, traslados). Margen %, margen monto e IVA siguen siendo campos editables debajo (solo Finanzas/Comercial).
- Por tipo (`costo_viaticos`, `costo_materiales`, `costo_pago_directo`) ahora se guarda el **costo real** (facturado o pagado) de las requisiciones de ese tipo, no el monto pedido: las sub-filas suman las Requisiciones de pago;
  si hubiera otro tipo, aparece "Otros tipos". Migración `19.0.1.22.0` recalcula esos campos y los del proyecto.


## El Costo Total llega de Community (19.0.1.16.0, 2026-12-29)
- `sync_from_community` guarda el `costo_general` de Community (`costo_community`) y ese es el Costo Total: la regla de qué cobra cada plan vive solo en Community. Tickets sin ese dato se calculan como antes.
