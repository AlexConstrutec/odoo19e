# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this module is

Company-level fiscal/legal fields for Guatemala: `res.company.regimen_iva` (VAT regime before the SAT), `nombre_legal` (legal name), `codigo_establecimiento` (SAT establishment code). Added via `views/res_company_views.xml` (inherits `base.view_company_form`), right before `company_registry`.

## Decimal precision: "Cantidad" (quantities) at 4 digits, system-wide

Explicit user request while reviewing real invoices with the accountant ("configure Odoo para que las cantidades tengan 4 decimales") - deliberately a **global** Odoo setting, not scoped to this module. `data/decimal_precision_data.xml` overrides the EXISTING `decimal.precision` record `uom.decimal_product_uom` (module `uom`, internal name `"Product Unit"`) from `digits=2` to `digits=4` - not a new record, the same external ID the `uom` module itself defines, referenced by id so it updates in place. This is the precision Odoo uses for every field declared `digits='Product Unit'` across the whole system - `account.move.line.quantity`, `sale.order.line.product_uom_qty`, `purchase.order.line.product_qty`, stock move quantities, etc. - not something this module could scope down to "just SAT documents" even if it wanted to, since it's the same shared record everywhere. `construtec.sat.document.line.cantidad` was also given `digits='Product Unit'` explicitly (previously undeclared, using Odoo's default float precision) so it displays/rounds consistently with the same 4-digit precision before it ever reaches an invoice line. `uom` added as an explicit manifest dependency (was previously only pulled in transitively via `account`/`sale`/`purchase_stock`) since this module now references one of its records directly by external ID.

## `currency_id` resolved from the DTE's own `moneda_codigo`, not always the company currency

Real bug found by the accountant reviewing a real rental invoice: `CodigoMoneda="USD"` in the XML (a real vendor billing in dollars, with the vendor's own manually-typed exchange-rate note baked into the line description — `"TC 7.62872 Q 20,978.98"`, confirmed `2750 × 7.62872 = 20,978.98`), but `currency_id` was silently staying at the company's own currency (GTQ, via its plain `default=` lambda) — `moneda_codigo` was already captured as a Char field, but purely informational, never used to actually set `currency_id`. Since `monto_total`/`monto_iva`/etc. are `Monetary` fields keyed off `currency_id`, the real USD amounts from the XML (2750.00, 294.64...) were displaying with a **Q** (Quetzal) symbol — the numbers themselves were always correct (nothing here recomputes or converts anything), only their currency label was wrong.

- **`_sat_resolve_currency(moneda_codigo)`** searches `res.currency` by `name` (the ISO code, e.g. `'USD'`, IS `res.currency.name` in Odoo) - falls back to the company's own currency if the code is missing, matches it already, or doesn't resolve to any currency (not found, or found but deactivated in Ajustes > Contabilidad > Monedas) - same "never guess a substitute" rule as the rest of this module; it does **not** activate an inactive currency on its own.
- Wired into both places `currency_id` gets set from parsed data: `create_from_dte()`'s create vals, and both branches of `action_rectificar_desde_xml()`'s `vals` dict (pendiente, and already-`convertido_factura`) - so an existing document with the wrong currency gets corrected by clicking "Rectificar desde XML" like everything else that button refreshes.
- **Deliberately does NOT touch an already-created `move_id`'s own `currency_id`** even in the already-converted branch of `action_rectificar_desde_xml()` - only the `construtec.sat.document`'s own field gets corrected there (informational fix). Changing the currency on an `account.move` that may already have journal items is a much riskier operation that Odoo itself restricts once posted; out of scope for an automated "rectify" pass. `action_convertir_a_factura()` was already reading `self.currency_id.id` into `move_vals['currency_id']` (no change needed there) - so a document rectified to the correct currency **before** conversion flows through correctly on its own.
- **Deliberately out of scope, per explicit user request ("por el momento")**: actually booking the GTQ-equivalent accounting entry (exchange difference, if any) for a foreign-currency invoice. Once `currency_id` is correctly USD, Odoo's own built-in multi-currency accounting engine handles that automatically when the invoice is posted, **provided a same-day (or close) exchange rate exists** for USD→GTQ at Ajustes > Contabilidad > Monedas > USD > Tasas de Cambio - this module doesn't create/maintain that rate, and the user said they'd research the accounting side (a dedicated exchange-difference account, etc.) separately.

## Why this exists instead of installing `l10n_gt_edi`

Stock Odoo already ships a Guatemala electronic-invoicing module (`l10n_gt_edi`) with an equivalent field (`res.company.l10n_gt_edi_vat_affiliation`, same 8 selection values) — but that module is **hardcoded to INFILE, S.A.** as the certifier (see `l10n_gt_edi/models/res_company.py`: field labels literally say "Infile Web Service Provider", "Infile Key (LlaveAPI)", and the invoice report prints "Certificador: INFILE, S.A." as static text). Since the client's actual FEL certifier wasn't confirmed at the time this was built, this module replicates just the 3 non-certifier-specific fields (regime + legal name + establishment code) so reports/payroll can reference them now, without committing to Infile.

## Known gap (by design, not by accident)

**No electronic-invoicing (FEL) integration yet.** `l10n_gt_edi`'s certifier-specific fields (`l10n_gt_edi_service_provider`, `l10n_gt_edi_infile_key`, `l10n_gt_edi_infile_token`, `l10n_gt_edi_ws_prefix`, `l10n_gt_edi_phrase_ids`) were deliberately **not** replicated — "las funciones de certificación las haremos después" (per the user). When that scope is picked up, first confirm which certifier Construtec actually uses before building against it (don't assume Infile).

## SAT document import (n8n → bandeja de revisión → factura)

A second, unrelated scope: an n8n workflow logs into the SAT Agencia Virtual portal (browser automation — no public API for this exists), downloads DTEs (both `recibidas`/compras and `emitidas`/ventas, since Construtec issues its sales invoices **outside** Odoo), and writes them into Odoo via the standard external API (XML-RPC/JSON-RPC) as a **staging record**, not directly as an `account.move`. This is deliberately a different scope from the FEL gap above — it's about *archiving/booking documents already certified by SAT*, not about *certifying/sending* invoices from Odoo.

- **`construtec.sat.document`** (`models/sat_document.py`) — one row per DTE: `direction` (recibida/emitida), `numero_autorizacion` (SAT's UUID, unique via `models.Constraint` so retries can't duplicate a document), `tipo_dte` (Selection: `FACT`/`FCAM`/`FESP`/`FPEQ`/`FCAP`/`NABN`/`NCRE`/`NDEB`/`RECI`/`CIVA`/`FAPE` — each verified against a real DTE XML that actually failed and got fixed (`FAPE` = Factura de Pequeño Contribuyente Especial, per the emisor's real `AfiliacionIVA="PEE"` and Decreto 31-2024's Régimen de Pequeño Contribuyente Especial) — plus `FEXP`/`RDON`/`RSP`/`NENV`/`RECC`/`REPA`/`CRET`, added preemptively from the SAT's public DTE catalog (not yet seen in a real document) to reduce how often this list gets caught short. Selection fields reject anything not in the list with `ValueError: Wrong value for ... tipo_dte`, which has already broken a real import three times (`RECI`, `CIVA`, `FAPE`) — the SAT keeps adding DTE types over time (e.g. Decreto 31-2024), so treat any future occurrence of this exact error as "add the missing code here", not a real bug), `serie`/`numero_documento`, `fecha_certificacion`, raw `nit_emisor`/`nombre_emisor`/`nit_receptor`/`nombre_receptor` from the DTE, a resolved `partner_id` (resolved/created by NIT — mirrors how `l10n_gt_edi` itself identifies parties, no custom NIT field on `res.partner`), `xml_attachment_id`/`pdf_attachment_id` (real `ir.attachment` records, same pattern `l10n_gt_edi_document.py` uses — not `Binary` fields), and `line_ids`. Also carries every other header field the DTE XML/Excel export exposes (see below) — `moneda_codigo`, `nombre_comercial_emisor`, `direccion_emisor`, `codigo_establecimiento`, `nit_certificador`/`nombre_certificador`, plus 11 non-IVA tax amount fields (`monto_petroleo`, `monto_turismo_hospedaje`, etc. — almost always zero, only populated for specific industries) and the Excel-only fields below. The user explicitly asked for "toda la información posible" rather than just the minimum needed for accounting.
- **`create_from_dte(vals)`** (`@api.model` on `construtec.sat.document`) is the single external-API entrypoint — the one method an outside caller (the Python bot, n8n, whatever) invokes via `execute_kw`/JSON-RPC instead of orchestrating `search_read`/`create`/`ir.attachment.create` itself. Takes header fields (same names as the model fields) plus `lines` (list of dicts matching `construtec.sat.document.line` fields) and optional `xml_filename`/`xml_base64`/`pdf_filename`/`pdf_base64`. In one transaction: checks the duplicate + NIT filter (see below), resolves/creates the `res.partner` by NIT (emisor if `direction='recibida'`, receptor if `'emitida'`, via private helpers `_sat_find_or_create_partner`/`_sat_create_attachment`), creates the header + lines + attachments, and writes a `construtec.sat.import.log` row. Idempotent on `numero_autorizacion`: a repeat call returns `{'state': 'skipped_duplicate', 'document_id': <existing>}` without creating anything — verified via `odoo-bin shell` against a real downloaded DTE XML (see the SAT bot doc below), including that a second call with the same `numero_autorizacion` is a no-op. On any exception it logs `state='error'` with the message and re-raises, so the external caller sees the RPC fault.
- **NIT filter** (`_sat_nits_permitidos()`): the real outbox on disk mixes documents from more than one SAT account (the company's own NIT plus the user's personal NIT, downloaded into the same folder structure) — `create_from_dte` rejects anything whose "own side" NIT (`nit_receptor` for `direction='recibida'`, `nit_emisor` for `'emitida'`) doesn't match `res.company.vat` of the active company, returning `state='nit_no_permitido'` (no document created, just a `construtec.sat.import.log` row) instead of a separate config parameter to maintain — deliberately reuses the NIT Odoo already has for the company (Ajustes > Compañías) rather than introducing a second place to keep it in sync. If the company has no NIT configured, nothing is filtered. Verified via `odoo-bin shell`: a document with a matching NIT is created normally, one with a different NIT is rejected with no record created and the correct log entry, and cleanup leaves the DB untouched.
- **`construtec.sat.document.line`** — one row per DTE line item (`numero_linea`, `bien_o_servicio` B/S, `descripcion`, `cantidad`, `precio_unitario`, `monto_iva`, `monto_total`). `product_id`/`account_id`/`tax_ids` are **left blank by n8n on purpose** — the user explicitly chose manual mapping over auto-matching by product code/description ("menos casos raros que depurar"). `monto_descuento`/`otro_descuento` (DTE's `Descuento`/`OtrosDescuento`) are captured but **not** translated into Odoo's percentage-based line `discount` field — informational only. Also `_inherit`s `analytic.mixin` (already a transitive dependency via `account`, no manifest change needed) purely for its `analytic_distribution` Json field + widget, matching the widget options `account.move.line` uses **inside an invoice form** (`product_field`/`account_field`/`force_applicability: optional`) — lets the user assign analytic accounts per line before converting, same manual-mapping philosophy as `account_id`/`tax_ids`.
  - **Real bug found and fixed**: the widget options originally also included `'multi_edit': true`, copied from the wrong stock reference — that option is exclusive to `account.move.line`'s *standalone* "Apuntes Contables"/Journal Items list (`account.move.line.list`, which sets `<list multi_edit="1">` at the list level for genuine multi-record batch editing), not to a plain `editable="bottom"` one2many list embedded in a form like this one. With `multi_edit: true` set but no real multi-record selection ever happening, `analytic_distribution.js` always emits an empty `__update__` mask on save (the per-plan "update this column" checkboxes it relies on only render in a true multi-edit context) and keeps resetting its own editing rows to empty on every load/save cycle — in practice, entering 2+ analytic accounts with percentages and saving (or moving off the field) silently discarded what was just typed. Fixed by removing `'multi_edit': true` from the options in `views/sat_document_views.xml`, matching how stock Odoo itself configures this same widget on `account.move.line` everywhere **except** that one standalone multi-select list (`account_move_views.xml`, invoice line tabs at ~L1203/L1400 both omit `multi_edit` too). Passed through verbatim into all three conversion targets' lines (`invoice_line_ids`, `purchase.order.line`, `sale.order.line` — all three natively support it too) — verified via `odoo-bin shell` for all three paths.
- **`cuenta_analitica_id`/`cuenta_contable_id`** on the header (`account.analytic.account`/`account.account`) are a bulk shortcut for the exact case where reviewing hundreds of purchase invoices one line at a time is too slow: pick **one** cost account for the whole document (costos directos/indirectos/gastos) instead of touching every line. `cuenta_contable_id` cascades to `line_ids.account_id`, but **the line's own value always wins if already set** — the header only fills lines where `account_id` is still blank (explicit user correction: a line-level `account_id`, whether set manually or by an earlier cascade, is never overwritten by a later header change). This runs in two places: `_onchange_cuenta_contable_id` for instant feedback in the form before saving, and on `write()` so it also fires from an API call or the list view's multi-edit (which onchange alone wouldn't catch) — both filter to `not line.account_id` before applying. `construtec.sat.document.line.create()` separately defaults a **new** line's `account_id` from the header's `cuenta_contable_id` when the line is added without an explicit `account_id` of its own (e.g. splitting a line after the header account is already set) — same "only when blank" rule. Practical implication: to change the cost account across a whole document after lines already got one, clear the lines' `account_id` first (or use the list view's multi-edit to blank them), then set the header again. Verified via `odoo-bin shell`: setting the header fills all-blank pre-existing lines; a line added afterward without `account_id` inherits it; a line added with an explicit `account_id` keeps it; changing the header to a different account afterward does **not** touch that line's already-set value, only still-blank ones.
  - `cuenta_analitica_id` is a single Many2one, deliberately simpler than the line-level `analytic_distribution` Json/widget above — no auto-cascade to lines, it's just a header-level reference field (no propagation logic requested for it). **It holds the client's LOCATION** (analytic accounts synced from Community), not the business area — confirmed by the user 2026-11-04.
  - **`area_negocio_id` (2026-11-04, v19.0.1.15.0)** — the business area (Infraestructura/Care/Energy/IT/Forniture/Backoffice) is a SEPARATE Many2one to an account of a dedicated analytic plan "Área de Negocio" (`data/analytic_area_negocio_data.xml`, `noupdate="1"`, plan xmlid `analytic_plan_area_negocio`, accounts `analytic_area_<area>`, `company_id=False` so Construtec and MYR share them). Domain via `_sat_area_negocio_domain()` (`plan_id` = that plan). Explicit user decision: it only classifies the SAT document — **no conversion to journal entries, no propagation to invoices**; the cost/margin-by-area report reads this field directly. Kept as an analytic plan (not a plain selection) so that, if invoices are ever generated, the same account can go into `analytic_distribution` alongside the location and show up in the native Balance/P&L/GL analytic grouping. Form, list (`optional="show"`), search (field, filter "Sin Área de Negocio", group-by). Verified in local DB `enterprise_test_4_noviembre` (copy of production 2026-11-04): upgrade clean via `odoo-bin shell` + `button_immediate_upgrade()`, 9,030 documents classified, `cuenta_analitica_id` untouched (108 with location remained), no `account.move` created. Initial classification came from a one-off script (OCs from Yamileth/Karla + keywords) — not part of the module.
  - **Plan oficial de áreas = "AREAS CONSTRUTEC" (decisión del usuario 2026-11-16)** — `area_negocio_id` usa ese plan (el mismo de los equipos y tickets, buscado por nombre en `_sat_area_negocio_domain()`); el plan "Área de Negocio" con su `data/analytic_area_negocio_data.xml` se descartó (el archivo ya no está en el manifest y no se despliega). Un Documento SAT vinculado a una Requisición con ticket hereda Ubicación y Área del ticket cuando están vacías (`models/sat_document_ticket_analytic.py`, migración `19.0.1.15.0` para los ya vinculados). La factura que genera el documento toma la distribución de la requisición (construtec_ticket_billing_19).
  - **Not yet built, and deliberately out of scope for now**: reflecting the non-IVA tax amount fields (`monto_petroleo`, `monto_timbre_prensa`, etc.) as `account.tax` records or as separate GL lines. None of Guatemala's specific/selective taxes (IDP combustibles, timbre de prensa, bebidas alcohólicas/no alcohólicas, tabaco, cemento, tasa municipal, bomberos, turismo hospedaje/pasajes, tarifa portuaria) are creditable for a company that isn't the direct taxpayer of that specific tax — they're already embedded in the vendor's price, so forcing them through Odoo's tax engine would create fictitious fiscal credits or rounding mismatches against SAT's own (often fixed-quetzales-per-unit, not percentage) calculation. The header fields already capture the exact amounts for traceability; only **IVA 12%** (`impuestos_plantilla_iva_por_cobrar` in stock `l10n_gt`, if that chart is applied) and the two retention taxes (`tax_vat_withhold` -12%, `tax_isr_withhold` -5%, also in `l10n_gt`) are real `account.tax` candidates — and retentions specifically can never be inferred from the DTE itself (they depend on the vendor's own tax regime, not on anything in the document), so they stay a manual `tax_ids` pick like today.
- **Factura Especial (FESP) es una compra aunque llegue como `direction='emitida'`** — real case confirmed with the accountant. Guatemalan law requires the ALREADY-REGISTERED buyer (Construtec) to generate/certify the DTE themselves when buying from someone without a NIT/not registered as a taxpayer (the actual seller can't legally issue their own invoice) — so Construtec is `nit_emisor` and the document correctly lands under `direction='emitida'` via `_sat_nits_permitidos` (which filters `'emitida'` by `nit_emisor`), and `partner_id` still correctly resolves from `nit_receptor` (the real vendor) — **neither of those changed**. What was wrong: `action_convertir_a_factura()` and `_sat_get_default_iva_tax()` both picked customer-side behavior (`out_invoice`, `type_tax_use='sale'`) purely from `direction`, producing a customer invoice with a sale-side tax for what the accountant needs as a vendor bill. Fixed via `_sat_es_compra()` (`self.direction == 'recibida' or self.tipo_dte in TIPOS_DTE_FACTURA_ESPECIAL`), used by both methods — FESP now converts to `in_invoice`/`in_refund` (accounts payable side falls out of Odoo's own `move_type` handling, no extra code needed for "las cuentas deben ser como proveedor") and its IVA auto-default searches a `type_tax_use='purchase'` 12% tax instead of `sale`. **Also blocked**: "Convertir a Pedido de Venta" (button + `action_convertir_a_pedido_venta()`) now explicitly rejects `tipo_dte in TIPOS_DTE_FACTURA_ESPECIAL` — that button was otherwise visible for any `direction='emitida'` document regardless of `tipo_dte`, which would have let a FESP become a wrongly-created Sales Order. **Requires manual setup, not code**: a `purchase`-type 12% IVA tax must exist in Odoo (Ajustes > Contabilidad > Impuestos) for the auto-default to find anything — same "search by type+rate+company, never guess a substitute" rule as the existing sale-side default; if none exists, `tax_ids` is left empty on those lines like always. **Known, deliberately unhandled edge case**: a Nota de Crédito/Débito referencing a FESP-derived invoice still resolves `move_type` from its OWN `direction`/`tipo_dte` (`NCRE`/`NDEB`, never `FESP` itself), not from the referenced document's effective compra/venta side — hasn't been seen in real data yet, so not guessed at; if it comes up, thread `_sat_es_compra()` through the `documento_referencia` lookup the same way `tax_ids_default` already is.
- **Campos heredados en la factura de Odoo + botón "Sincronizar a Factura"** — real request from the accountant, motivated directly by the FESP work above: they need `account.move`/`account.move.line` to carry some of the SAT document's own classification fields, and a way to push LATER edits (made on the `construtec.sat.document` after it's already been converted) into the already-created invoice, instead of those edits only living on the now-historical staging record.
  - **New fields**: `account.move.sat_tipo_dte` (mirrors `tipo_dte`, `TIPO_DTE_SELECTION`) and `account.move.sat_tipo_compra` (mirrors the new `construtec.sat.document.tipo_compra` header field, see below) — shown read-only next to `partida_numero` in the invoice form, `invisible="not sat_document_id"` (meaningless on a manually-created invoice). `account.move.line.sat_bien_o_servicio` (mirrors `construtec.sat.document.line.bien_o_servicio`, `BIEN_O_SERVICIO_SELECTION`) — shown as an `optional="hide"` column in the Invoice Lines list. **Editable on the invoice itself (2026-09-04, explicit user decision)** — originally `readonly="1"` in the view (the Python field itself never had `readonly=`), on the assumption it should only ever be a one-way mirror; the user confirmed it's fine to hand-correct on the invoice ("aquí la factura puede ser editable... más adelante servirá para un reporte y no impacta que sea editable aquí"), since today nothing downstream reads this field except future reporting — removed the view-level `readonly="1"`, no model change needed. All 3 are plain **independent, stored, `copy=False`** fields (not `related`) — deliberately, since the whole point is a controlled one-way push (via conversion or the sync button below), not a live mirror that could silently change the invoice's own data whenever someone edits the SAT document.
  - **`construtec.sat.document.tipo_compra`** (`TIPO_COMPRA_SELECTION`, `local`/`importacion`, default `local`) — for the Libro de Compras y Servicios Recibidos that gets filed with the SAT (Reglamento de la Ley del IVA, Acuerdo Gubernativo 5-2013): the regulation requires separating "compras o importaciones" in that book, and per public SAT documentation (Asiste Libros 2 / Libro Electrónico Tributario), a **compra local** is backed by a DTE (factura, factura especial, etc. — everything this module imports), while an **importación** is backed by a **Declaración Aduanera de Importación** (DAI/póliza), a customs document that is NOT a DTE and never appears in Agencia Virtual's document query — this module/bot has no path to download one. Hence the default of `local` (true for virtually everything that reaches this screen) with the field left manually editable for whatever edge case the accountant needs to flag differently for their own Libro de Compras report. **Not a 100%-confirmed literal SAT field name** — researched via SAT's public portal/manuals but couldn't pin an exact official column label; if a real Libro de Compras filing surfaces a different expected value/label, adjust `TIPO_COMPRA_SELECTION` then, same "don't guess further than the evidence supports" rule as everywhere else in this module.
  - **`account.move.line.sat_document_line_id`** (Many2one to `construtec.sat.document.line`, `readonly=True, copy=False`) — set once, at `action_convertir_a_factura()` time, in the same vals dict as the rest of the invoice line (`invoice_line_ids`). This is the actual mechanism the sync button below uses to know which invoice line corresponds to which SAT document line — **matching by this explicit FK, never by position or description** (a line could be reordered, split, or reworded after conversion; a fragile positional/text match would silently mismatch).
  - **`action_sincronizar_a_factura()`** (button "Sincronizar a Factura" on `construtec.sat.document`, visible only when `state == 'convertido_factura'`) — re-copies `tipo_dte`/`tipo_compra` onto the already-created `move_id`, and per line (matched via `sat_document_line_id`) re-copies `bien_o_servicio` **and `analytic_distribution`** onto the corresponding invoice line — directly answers "si cambio la cuenta analítica en el Documento SAT después de convertir, que se refleje en la factura ya creada." Deliberately does **not** touch `account_id`/`tax_ids` on the invoice lines — those are accounting decisions already made on the real ledger that a later SAT-side edit has no business silently overriding (same principle as `action_rectificar_desde_xml`'s own header-only scope). Uses the same `soft_reload` notification pattern as the rest of this module's utility actions.
  - **Originally kept as a separate button from `action_rectificar_desde_xml` — reversed after explicit user feedback** ("espero que el botón rectificar xml pase datos hasta la factura de Odoo desde documentos SAT"): the user expects ONE button to be the single entry point that gets XML-sourced data all the way into the Odoo invoice, not two buttons whose scopes weren't obvious from the UI alone. `action_rectificar_desde_xml()` (see its own entry below) now ALSO calls `action_sincronizar_a_factura()` (and `action_aplicar_retenciones_fesp()` when applicable) itself whenever the document is already `convertido_factura` — this method's own standalone button/menu action still exist too (for a narrower manual re-push without re-reading the XML, e.g. right after hand-editing `cuenta_analitica_id`), just no longer the *only* path to get there.
  - **Retenciones de Factura Especial - CONFIRMADO contra un XML real, ya construido**: a real FESP XML (`6999EAFE-1D8A-4F8E-92CA-7C5FCAF4AB65.xml`, factura de Q589.48) revealed the complement `<dte:Complemento IDComplemento="FESP" NombreComplemento="RetencionesFacturaEspecial">` with a `cfe:RetencionesFacturaEspecial` element (namespace `http://www.sat.gob.gt/face2/ComplementoFacturaEspecial/0.1.0`) carrying `RetencionISR`/`RetencionIVA`/`TotalMenosRetenciones`. Verified against the real numbers: `RetencionIVA` (63.158571) is **exactly** the document's own total IVA — the buyer retains 100% of it, since the unregistered seller can't collect/remit IVA themselves; `RetencionISR` (26.316071) is **exactly** 5.000% of the taxable base (526.321429); `TotalMenosRetenciones` (500.005358) is **exactly** `GranTotal - RetencionISR - RetencionIVA` — all three law-mandated, not vendor-regime-dependent, so unlike a Constancia de Retención (which genuinely can't be inferred from the document), a FESP's retention is safe to read straight from the XML and auto-apply.
    - **`_extraer_retencion_fesp(root)`** (`sat_document_import.py`) finds `cfe:RetencionesFacturaEspecial` by namespace anywhere in the tree (same "don't gate on the parent Complemento's exact IDComplemento" lesson as `_extraer_referencia_nota`), feeding 3 new header fields: `monto_retencion_isr_fesp`, `monto_retencion_iva_fesp`, `monto_neto_pagado_fesp` — added to `_CAMPOS_RECTIFICABLES_DESDE_XML` so `action_rectificar_desde_xml()` backfills them on documents imported before this existed, and to `create_from_dte()`'s explicit vals whitelist (that method doesn't blanket-copy `vals`, each header field has to be listed there by hand).
    - **`_sat_get_retencion_taxes_fesp()`** searches `account.tax` by `type_tax_use='purchase'`, `amount_type='percent'`, `amount in (-5.0, -12.0)` — the exact shape of stock `l10n_gt`'s `tax_isr_withhold` (-5%) and `tax_vat_withhold` (-12%, confirmed reading `l10n_gt/data/template/account.tax-gt.csv`) — same "search by type+rate+company, chart-template taxes get a different ID per company" reasoning as `_sat_get_default_iva_tax()`. Returns empty (no guessing a substitute) if the document's own retention amounts are zero, or if those two taxes aren't configured.
    - **`action_convertir_a_factura()`** now appends `_sat_get_retencion_taxes_fesp()` on top of the normal 12% IVA default, but only inside the SAME "line has no manual `tax_ids` yet" branch as the IVA default — never overrides a manually-picked combination. Because these are plain percentage taxes with `repartition_type: base`, Odoo's own tax engine naturally prorates each across however many lines a document has (no manual per-line splitting logic needed) — the per-line retention amounts sum back to the document's own totals automatically, verified by construction (linear percentage math), not by testing every possible line-count.
    - **`action_aplicar_retenciones_fesp()`** (button "Aplicar Retenciones FESP", visible only when `tipo_dte == 'FESP'`, `state == 'convertido_factura'`, and the document actually carries a non-zero retention amount) is the retrofit path for FESP invoices converted **before** this feature existed — adds the missing retention tax(es) to each product line that doesn't already have them (`retenciones - move_line.tax_ids`, fills-blanks-only, same convention as `construtec.sat.categorization.rule`), never removes/replaces existing `tax_ids`. Deliberately a **third** button, separate from `action_sincronizar_a_factura()` (which on principle never touches `tax_ids` — adding a tax IS an accounting decision, just one Guatemalan law fixes the same way every time for a FESP, which is why a dedicated action is justified here specifically).
    - View: 3 new fields under "Detalle SAT" → new group "Retenciones (Factura Especial)", `invisible="tipo_dte != 'FESP'"`.
- **Excel-only header fields** (`estado_sat`, `anulado`, `fecha_anulacion`, `clasificacion_emisor`, `exportacion`, `nombre_establecimiento`): the DTE XML is certified once and never changes, so it can never reflect a *later* cancellation — Agencia Virtual's own Excel export (one row per DTE, downloaded alongside XML/PDF, see the SAT bot section below) is the only source for whether a document was subsequently anulado. `anulado`/`fecha_anulacion` specifically exist because the user asked for this explicitly once told the XML can't carry it. These fields are populated by a **separate pass** (`update_from_excel_row`, see below) that only writes onto a document that already exists — it never creates one on its own.
- **Real bug found and fixed via a real production XML (a fuel invoice)**: `_parse_dte_xml()`'s header total-tax lookup only ever queried `<Totales><TotalImpuestos><TotalImpuesto NombreCorto='IVA'>` and silently discarded every *other* `TotalImpuesto` in that same block — including `NombreCorto='PETROLEO'`, which a real Puma Energy fuel invoice **does** carry there (`TotalMontoImpuesto="1212.94"` in the reported case). Documents imported before this fix have `monto_petroleo` stuck at `0.00` even though the source XML always had the real number. Fixed generically via `_NOMBRE_CORTO_A_CAMPO` (currently `{'IVA': 'monto_iva', 'PETROLEO': 'monto_petroleo'}`) and `_extraer_totales_impuestos()` — add more entries here the moment a real document confirms another `NombreCorto` (e.g. for `monto_timbre_prensa`), same incremental-verification convention as `TIPO_DTE_SELECTION`. A **second, related bug** in the same area: the **line-level** `monto_iva` was summing *every* `<Item><Impuestos><Impuesto>` regardless of `NombreCorto` — a fuel line item carries both an `IVA` and a `PETROLEO` sub-impuesto in the same `<Impuestos>` block, so a line's `monto_iva` was silently inflated by the petroleo amount too (in the reported case, `150.53 + 186.05 = 336.58` stored instead of `150.53`). Fixed by filtering that sum to `NombreCorto == 'IVA'` only — there's no per-line field for the specific taxes (they're document-level totals by design), so a non-IVA per-item impuesto is now correctly discarded at the line level rather than misfiled as IVA.
- **`action_rectificar_desde_xml()`** (form button "Rectificar desde XML", visible when `xml_attachment_id` is set and either `state == 'pendiente'` or `tipo_dte` is `NCRE`/`NDEB`, plus the same bulk-selection `ir.actions.server` binding as the other document actions) is the recovery tool for documents that were imported **before** a parser fix like the one above — it re-decodes the document's own already-stored `xml_attachment_id`, re-runs the current `_parse_dte_xml()`, and rewrites exactly the header fields in `_CAMPOS_RECTIFICABLES_DESDE_XML` (the same set `create_from_dte()` writes at creation time) with whatever the parser produces today. Deliberately does **not** touch `numero_autorizacion` (the search key), `direction`, `partner_id`, `state`, or `line_ids`/their `account_id`/`tax_ids` — those represent decisions already made (partner resolution, manual account/tax review) that a data-rectification pass has no business overriding. After rewriting the header, it re-runs `_sat_apply_to_line()` on every line (in case a previously-zero condition field like `monto_petroleo` now satisfies a categorization rule). Each document's rectification runs in its own `self.env.cr.savepoint()` so one failure (e.g. a genuinely missing/corrupted attachment blob — hit for real during development, from a `filestore` entry that no longer existed for a years-old test record) doesn't poison the rest of a bulk selection. Verified via `odoo-bin shell` against the real Puma Energy XML that surfaced the bug above: a document manually reset to the old-buggy state (`monto_petroleo=0`) was correctly restored to `1212.94` (and `monto_iva` back to `2210.05`) after clicking; a second click is idempotent (no error, same result); a document with a genuinely unreadable attachment correctly reported 1 error without crashing the whole batch; a document with no `xml_attachment_id` at all was correctly skipped as "omitido", not an error.
  - **Extended to push into the invoice too, once already converted** — real user feedback: they expected this ONE button to carry XML-sourced updates all the way to the Odoo invoice, not stop at the (now-historical) staging record. Button visibility widened from "`pendiente` or NCRE/NDEB" to "`pendiente` or `convertido_factura`" (`invisible="not xml_attachment_id or state in ('convertido_orden_compra', 'convertido_pedido_venta')"` — those two states have no `move_id` to push anything into). For a document that's `convertido_factura` (any `tipo_dte`), the method now: re-parses the XML and rewrites the SAME `_CAMPOS_RECTIFICABLES_DESDE_XML` header fields as always (still informational-only at this point, no direct accounting effect from the header rewrite itself) — **then** calls `action_sincronizar_a_factura()` on itself (pushes `tipo_dte`/`tipo_compra`/`bien_o_servicio`/`analytic_distribution` onto the already-created `move_id`, same scope/guarantees as that method's own entry above) and, if `tipo_dte in TIPOS_DTE_FACTURA_ESPECIAL` and `_sat_get_retencion_taxes_fesp()` finds something to apply, also `action_aplicar_retenciones_fesp()` (adds the missing retention tax(es), never removes/replaces existing ones). NCRE/NDEB's own `_sat_verificar_enlace_nota()` check now runs inside this same branch too (previously the *only* thing that ran for an already-converted nota) — so a converted NCRE/NDEB gets both the invoice-line push AND the reference-linking check in one click. Still never touches `account_id`/`tax_ids` beyond the FESP-retention addition — same boundary as `action_sincronizar_a_factura()`.
  - **For an already-converted NCRE/NDEB** (`state != 'pendiente'`), the header-refresh path doesn't apply (rewriting header fields on a document whose `account.move` already exists has no accounting effect) — instead `_sat_verificar_enlace_nota()` runs: if `numero_autorizacion_referencia` is set, the referenced document now has its own `move_id`, and this note's own move is still missing `reversed_entry_id`/`debit_origin_id` (the exact situation the user asked to be checked — the reference wasn't available yet when this note was *originally* converted, per the reference-linking feature above), it links the two moves now. For NCRE specifically, if **both** moves already happen to be posted, it also calls `original_move._reconcile_reversed_moves(note_move, False)` directly — the same reconciliation Odoo normally runs automatically inside `_post()`, called by hand here because that posting already happened in the past, before the link existed. Posts a chatter note on the note's `account.move` (not on `construtec.sat.document` — that model has no `mail.thread`, an actual `AttributeError` hit and fixed during development) documenting the retroactive fix. A second run against an already-linked note is a correct no-op (tallied as "omitido", not "corregido"). The notification message reports 4 buckets: `Encabezados corregidos` (pendiente path) / `Enlaces de nota corregidos` (this path) / `Omitidos` / `Errores`. Verified via `odoo-bin shell`: an NCRE converted before its original existed (unlinked, as expected) → the original gets imported and posted afterward → rectify finds and links it, and posting the NCRE afterward shows the original's `amount_residual` dropped by exactly the NCRE's amount (real reconciliation, not just a cosmetic field) → a second rectify call correctly does nothing.
- **The `soft_reload` UI bug, found from a real screenshot report**: every "utility" action in this module that mutates records and returns only a `display_notification` (`action_convertir_a_factura_masivo`, `action_aplicar_reglas_categorizacion`, `action_rectificar_desde_xml`, `action_fix_mangled_accents`, `action_extraer_codigo`, `action_retry_pending_sync_notify`, `action_retry_sync`) **did update the database correctly**, but when triggered from an **already-open form view** of the affected record, that form kept showing stale field values — a plain `display_notification` action does not make the Odoo web client re-read the record; only a manual page refresh did. Confirmed against a real case: the user clicked "Aplicar Reglas de Categorización" on an open document, the notification presumably fired, but the visible `account_id`/`tax_ids` never appeared to change, read as "nothing happened." Fixed by chaining `'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}` inside every one of those `params` dicts (`action_retry_sync`, which returned nothing at all, now returns the bare `soft_reload` action) — same pattern stock Odoo itself uses for this exact situation (e.g. `account/models/account_account.py`, `account_online_payment/models/account_online_link.py`). Any *new* notification-returning action added to this module going forward should include this from the start.
- **`state`** is `pendiente` / `convertido_factura` / `convertido_orden_compra` — a document can only go down **one** of those two conversion paths, never both (both action methods raise `UserError` once `state != 'pendiente'`). This was a 2-value field (`pendiente`/`convertido`) before the Orden de Compra path was added; renamed instead of adding a separate boolean, since the two outcomes are mutually exclusive by design.
- **`action_convertir_a_factura()`** on the header builds `invoice_line_ids` from the lines (requires every line to have `account_id` set, raises `UserError` otherwise), picks `move_type` from `direction` + `tipo_dte`, and **re-parents** the two attachments (`ir.attachment.write({'res_model': 'account.move', 'res_id': move.id})`) so they show up in the invoice's own chatter instead of staying attached to the now-historical staging record. Sets `move.sat_document_id` back-reference and `move.message_main_attachment_id` to the PDF. `invoice_date` and `date` are always set to `fecha_certificacion`. **`invoice_date_due`** defaults to `fecha_certificacion` too (explicitly chosen over letting Odoo compute the due date from the partner's payment term, since a plain DTE doesn't carry a real due date at all and defaulting to "today" — Odoo's own fallback when there's nothing better — would silently be wrong for anything imported after the fact, e.g. a backfill of old documents) — **unless `fecha_vencimiento` is set on the header**, in which case that wins (`self.fecha_vencimiento or fecha`). `invoice_date_due` is technically a stored computed field (`depends('needed_terms')`, so in principle a payment term could re-trigger its own computation and override an explicit value) — verified via `odoo-bin shell` with a vendor that has a real 30-day payment term configured that the explicit value still sticks (`invoice_date_due == fecha_certificacion`, not `+30 días`).
  - **`fecha_vencimiento`** (real accountant request, reviewing a Factura Cambiaria with the DTE open side-by-side): only Factura Cambiaria (FCAM/FCAP) carries a real payment due date, via the `Cambiaria` complement — confirmed against stock Odoo's OWN emission template (`server/odoo/addons/l10n_gt_edi/data/templates.xml`, `dte_complemento_cambiaria`, since a real downloaded Cambiaria XML wasn't available at the time this was written): `<dte:Complemento IDComplemento="Cambiaria">` wraps `<cfc:AbonosFacturaCambiaria>`, one or more `<cfc:Abono>` each with its own `NumeroAbono`/`FechaVencimiento`/`MontoAbono` (namespace `http://www.sat.gob.gt/dte/fel/CompCambiaria/0.1.0`). `_extraer_fecha_vencimiento_cambiaria()` (`sat_document_import.py`) finds every `Abono/FechaVencimiento` by namespace (same "don't gate on the parent Complemento's exact IDComplemento" lesson as `_extraer_referencia_nota`/`_extraer_retencion_fesp`) and takes the **latest** date if there's more than one installment — **not yet confirmed against a real multi-abono XML**, so if a real document shows this should instead be the *nearest* upcoming installment, or a per-installment `date_maturity` split across invoice lines instead of one single `invoice_date_due`, adjust here (same "verify before trusting further" rule as everywhere else in this module). Added to `_CAMPOS_RECTIFICABLES_DESDE_XML` and `create_from_dte()`'s vals whitelist like every other parsed field. Manually editable on the header regardless (a document with no Cambiaria complement, or the rare document where it needs correcting by hand).
- **`etiquetas_no_reconocidas`** (real accountant request — "que me diga que hay algún dato que no se está almacenando... una etiqueta nueva, una etiqueta extraña"): a plain `Char` field, deliberately (per explicit user choice) instead of a button/notification, so it can be **filtered on** in the list/search view ("Con Etiquetas No Reconocidas" filter, domain `!= False`) to find every document with something potentially unexploited, rather than having to check one at a time. `_detectar_etiquetas_no_reconocidas(root)` (`sat_document_import.py`) walks the ENTIRE XML tree via `root.iter()` and collects every distinct element **local tag name** (namespace prefix stripped — deliberate simplification: easier to maintain as one flat set than namespace-qualified pairs, accepting the theoretical risk that two different complements reuse the same local name for something different), excluding the digital-signature subtree (`ds:Signature`/`xades:...`, namespaces `_NS_IGNORAR_FIRMA` — pure crypto/certification metadata, present identically in every document, would be 100% noise). Whatever's left after subtracting `_ETIQUETAS_CONOCIDAS` (a hand-maintained set of every tag this parser's `_extraer_*` functions + the main header/line loop already read, plus structural wrappers like `GTDocumento`/`SAT`/`DTE`/`DatosEmision` that carry no data of their own) becomes the comma-joined field value, or `None` if nothing's left over. Same incremental-discovery convention as `TIPO_DTE_SELECTION`/`_NOMBRE_CORTO_A_CAMPO` elsewhere in this module: when a flagged tag is deliberately decided worth capturing, add a real field + parser for it AND add its name to `_ETIQUETAS_CONOCIDAS` so it stops being flagged. **Verified against the real FESP XML already used for the retention/fecha_vencimiento work above**: correctly flags `Precio` (a second, IVA-inclusive amount alongside the already-captured `PrecioUnitario` — not captured), `DireccionReceptor` (only the Emisor's own address is read today), `CodigoUnidadGravable`/`MontoGravable` (inside each line's `Impuesto`, not captured), and `CodigoPostal`/`Municipio`/`Departamento`/`Pais` (sub-elements of `DireccionEmisor` already folded into the single `direccion_emisor` text field) — zero false positives among the ~36 tags this parser does read. Shown as a warning-style alert banner at the top of the document form (same pattern as the existing `anulado` alert) when non-empty, an `optional="hide"` list column, and a search filter. Added to `_CAMPOS_RECTIFICABLES_DESDE_XML` and `create_from_dte()`'s vals whitelist — re-running "Rectificar desde XML" re-evaluates it against the CURRENT `_ETIQUETAS_CONOCIDAS`, so a document stops being flagged automatically once its previously-unknown tag gets a real field added for it.
  - `move_type` selection: only `tipo_dte == 'NCRE'` (Nota de Crédito) maps to `in_refund`/`out_refund`. `NDEB` (Nota de Débito) maps to a **normal** `in_invoice`/`out_invoice` — a debit note *increases* what's owed, it is not a refund; this mirrors how Odoo's own "Debit Note" wizard works (creates a new regular invoice/bill, not a credit note). Getting this wrong was an actual bug caught and fixed here — don't re-collapse `NCRE`/`NDEB` into one bucket. See `TIPOS_DTE_NOTA_CREDITO` (only `('NCRE',)`).
  - **NCRE/NDEB reference linking, so the note actually gets the right accounting effect (not just the right `move_type`)**: the DTE carries which original document a note corrects, via a `cno:ReferenciasNota` element — `NumeroAutorizacionDocumentoOrigen` specifically. `_extraer_referencia_nota()` (`sat_document_import.py`) parses this into two header fields, `numero_autorizacion_referencia`/`motivo_ajuste_nota`, threaded through `_parse_dte_xml()` → `create_from_dte()` same as every other field. **Real bug, found from a real XML that this field was silently coming back empty for**: this was first written matching stock Odoo's own `l10n_gt_edi` *emission* template (`server\odoo\addons\l10n_gt_edi\data\templates.xml`, `dte_complemento_referencias`), which wraps `cno:ReferenciasNota` in a parent `<dte:Complemento IDComplemento="Notas">` — but a real DTE actually certified by INFILE for a real credit note used `IDComplemento="ReferenciasNota"` instead, and the parser was filtering strictly on `IDComplemento == 'Notas'`, so it never found the element and both fields stayed `None`/blank on every real note. What Odoo *emits* and what a third-party certifier actually *produces* for the same complement aren't guaranteed to agree on that attribute's exact string. Fixed by finding `cno:ReferenciasNota` directly, by its namespace, anywhere in the tree — not gating on the parent `Complemento`'s `IDComplemento` value at all, since the namespace on the child element is the only part actually guaranteed stable. Also applied `_fix_mangled_accents()` to `motivo_ajuste_nota` (it has the same `?`-for-accented-vowel corruption as everything else from this certifier) and added `ANULACION` to the dictionary, confirmed from a real value ("Anulaci?n, Por error se agregó un ítem...") — the rest of that field is free-form text typed by whoever issued the note, so most of a real sentence stays with unresolved `?`s on purpose (same "don't guess" rule; this field is purely informational and never feeds accounting logic). Verified via `odoo-bin shell` against the real complement fragment reported: `numero_autorizacion_referencia` now correctly extracted, `motivo_ajuste_nota` correctly recovers "Anulación" while leaving the rest of the sentence's unmatched `?`s alone.
  - In `action_convertir_a_factura()`: if `tipo_dte` is `NCRE`/`NDEB` and `numero_autorizacion_referencia` is set, look up a `construtec.sat.document` with that `numero_autorizacion` that already has a `move_id` (i.e., already converted). If found: **NCRE** gets `reversed_entry_id` set to that move (Odoo's own reversal-linking field) — this makes the credit note **auto-reconcile against the original invoice's specific open balance when posted** (`account.move._post()`'s own `_reconcile_reversed_moves` logic, triggered automatically — nothing custom needed here, just setting the field correctly). **NDEB** gets `debit_origin_id` instead (from the `account_debit_note` module, now a manifest dependency) — informational/traceability only, debit notes don't auto-reconcile the way credit notes do, since they're a *new* charge, not a correction being netted against something.
  - **Deliberately does NOT use Odoo's `account.move._reverse_moves()`** (the mechanism the "Credit Note" wizard uses, which fully copies the original invoice's lines and negates them) — that assumes the note reverses the *entire* original invoice, which isn't always true (a SAT Nota de Crédito can be partial — correcting only some lines/quantities). Building the move from the **note's own lines** (as before) stays correct for both full and partial notes; only the *linking* (`reversed_entry_id`) is new. Verified via `odoo-bin shell`: a partial NCRE (30 of an original 100) correctly left the original invoice's residual at exactly `115 - 34.5 = 80.5` (both including the same 15% tax) after posting both moves — a real partial reconciliation, not a full write-off.
  - **Tax default from the referenced invoice**: if the referenced move's product lines all share exactly one `tax_ids` combination, that combination becomes the default for any note line that doesn't already have its own `tax_ids` set (never overrides one already set) — directly addresses "cómo garantizo que la nota tenga los mismos impuestos que la factura original" without needing the user to re-pick them, while still not guessing when the original itself used mixed tax rates per line (same "don't guess" rule as `_fix_mangled_accents`/`action_extraer_codigo`).
  - **Graceful fallback when no reference is found** (original not yet imported, outside the tracked range, or the DTE simply didn't carry the complement): conversion proceeds exactly as before — no link, no tax default — but a chatter message is posted on the resulting move naming the missing reference number, so it's visibly flagged for manual review/reconciliation instead of silently looking "done." Verified via `odoo-bin shell` for all 4 combinations: NCRE found (linked + tax defaulted + partially reconciled on posting), NCRE not found (no link, chatter warning posted, no crash), and NDEB found (`debit_origin_id` set, still a normal `in_invoice`).
  - **Form UI**: the single "Convertir a Factura" button is now 3 mutually-exclusive buttons sharing the same `action_convertir_a_factura()` method, labeled by `tipo_dte` — "Convertir a Factura" (anything else), "Convertir a Nota de Crédito" (`NCRE`), "Convertir a Nota de Débito" (`NDEB`) — directly addresses the confusion of the button always saying "Factura" even when converting a note. The "Detalle SAT" tab shows `numero_autorizacion_referencia`/`motivo_ajuste_nota` only when `tipo_dte` is `NCRE`/`NDEB`.
- **`action_convertir_a_factura_masivo()`** is the bulk counterpart, for selecting many documents at once in the list view (compras, ventas, notas de crédito/débito, any mix) and converting them all from the **Acciones** (⚙) menu — bound via `ir.actions.server` with `binding_model_id`/`binding_view_types = 'list,form'` (Odoo's standard way to add a contextual action to a model's selection menu; the action's own `code` calls `records.action_convertir_a_factura_masivo()`, `records` being the selected recordset — same idiom stock Odoo itself uses, e.g. `account.move`'s own "Share" binding in `account_data.xml`). It's a thin loop around the existing single-document `action_convertir_a_factura()` — no duplicated conversion logic, so a bulk conversion behaves identically per-document to converting one at a time (same `move_type` rules, same NCRE/NDEB reference linking, same IVA auto-tax). Already-converted documents in the selection are silently skipped (tallied separately, not an error) and a document that fails validation (e.g. missing `account_id`) does **not** stop the rest — each attempt runs inside its own `self.env.cr.savepoint()` so a DB-level failure (not just an early `UserError`) can't poison the whole batch's transaction for the remaining documents. Returns a summary notification: `Convertidos: X | Ya convertidos (omitidos): Y | Errores: Z`, with per-document error detail only in the server log (`_logger.exception`), not the notification body. Verified via `odoo-bin shell` with a mixed batch of 5 (recibida FACT, emitida FACT, NCRE, one with a missing `account_id`, one already converted beforehand) — exactly 3 converted, 1 skipped, 1 errored, and the 4 that should have succeeded all did, independent of the one that failed.
- **Automatic IVA tax on ANY conversion, not just notes** (`_sat_get_default_iva_tax()`): the DTE already tells you exactly which lines carry IVA (`construtec.sat.document.line.monto_iva`), but `tax_ids` was otherwise 100% manual — meaning the accounting entry got the right `account_id` but no tax "label" unless someone remembered to set it on every line. `action_convertir_a_factura()` now assigns a tax automatically **only as a last-resort default**, in this order per line: (1) the line's own `tax_ids` if already set — never touched; (2) the reference-note default from above, if this is a note with a match; (3) **new**: if `monto_iva` on the line is non-zero, search for a `12%` `percent` tax with `type_tax_use` matching the direction (`purchase` for `recibida`, `sale` for `emitida`) on the active company, and use that; (4) otherwise leave `tax_ids` empty, same as always. Looked up by **type + rate + company**, deliberately not by a fixed external ID — chart-template-generated taxes (e.g. from `l10n_gt`) get a different real ID per company, there's no single portable ID to hardcode. If no matching 12% tax exists (chart not applied, or none configured), it silently stays empty — no guessing with a different tax. Only IVA is auto-assigned this way, consistent with the tax-configuration guidance elsewhere in this file: the non-creditable specific taxes (petróleo, timbre, etc.) are deliberately never turned into `account.tax`. Verified via `odoo-bin shell`: a line with `monto_iva > 0` and no `tax_ids` gets the 12% tax; a line with `monto_iva == 0` gets none; a line with `monto_iva > 0` but an explicit different `tax_ids` already set keeps it untouched; and `emitida` correctly picks the `sale`-type 12% tax instead of `purchase`.
- **`construtec.sat.categorization.rule`** (`models/sat_categorization_rule.py`, menu "Documentos SAT" → "Reglas de Categorización") is a **user-maintained** suggestion engine for `account_id`/`tax_ids` on `construtec.sat.document.line`, editable entirely from an Odoo screen (list/form, explicit user request — not a Python-config-only feature). Real motivating case: the same supplier can sell both construction materials and electrical supplies on different invoices, so "pick the account by supplier" doesn't work — the description text is the only per-line signal available. Fields: `palabras_clave` (comma-separated, matched as "line description contains ANY of these", case/accent-insensitive via the same `_strip_accents_upper()` `_fix_mangled_accents()` already uses), an optional `campo_condicion` (Selection of the 11 non-IVA header tax amount fields — `monto_petroleo`, etc. — requiring that amount to be non-zero on top of the keyword match), an optional `partner_ids` (Many2many `res.partner`, blank = any contact — narrows a rule to only the suppliers it's actually expected from, e.g. restricting a fuel rule to known gas stations so an unrelated vendor's line that happens to mention "diesel" — a rented generator, say — doesn't false-positive), `account_id`/`tax_ids` to suggest, `sequence` (first match wins when more than one rule matches), `direction` filter (blank = both), and `company_id`.
  - **Applied automatically, but only fills blanks** (`_sat_apply_to_line()`) — never overwrites an `account_id`/`tax_ids` a line already has, same "suggestion, not a silent lock-in" rule as every other default in this module. Called from two places: `create_from_dte()` right alongside the product-catalog registration loop (for keyword-only rules, no `campo_condicion`), and `update_from_excel_row()` (for rules **with** a `campo_condicion`) — `monto_petroleo`/`monto_iva` are now confirmed to also arrive via the XML itself (see below), but the other 9 non-IVA tax amounts are still Excel-only, so a condition on one of *those* can only become true once the matching Excel row has been processed; at `create_from_dte()` time they're always still zero. Re-running `_sat_apply_to_line()` a second time is harmless (idempotent, fills-blanks-only) — it's the same method both call sites use, just at different moments in the document's life. Skipped entirely if the document is no longer `pendiente` (already converted, so touching `line_ids` wouldn't change anything real anymore).
  - Verified via `odoo-bin shell`: a "Combustible Diésel" rule (`palabras_clave='diesel, gasoil'`, `campo_condicion='monto_petroleo'`, suggesting an IDP tax + IVA together) correctly did **not** apply right after `create_from_dte()` (monto_petroleo still 0 at that point), then correctly applied once `update_from_excel_row()` supplied a non-zero `monto_petroleo`; a "Materiales de Construcción" rule and a "Suministros Eléctricos" rule (no condition, same supplier) each picked their own distinct account immediately at import time; a line matching no rule stayed blank; a line with an account already set (manually) was left untouched by a matching rule; and with two rules matching the same line, the lower-`sequence` one won. Separately verified `partner_ids`: a rule scoped to one specific supplier applied for that supplier's "diesel" line but correctly did **not** apply to an unrelated supplier's line that also mentioned "diesel" (a rented generator) — while an unscoped rule (`partner_ids` empty) still matched that same unrelated supplier's line normally.
  - **`action_aplicar_reglas_categorizacion()`** (form button "Aplicar Reglas de Categorización" on `pendiente` documents, plus the same bulk-selection binding pattern as `action_convertir_a_factura_masivo` — `ir.actions.server` with `binding_model_id`/`binding_view_types`) is the retroactive/backfill path: for documents already imported **before** a matching rule existed (or before its Excel row arrived), re-running this calls `_sat_apply_to_line()` again for every line — harmless since that method is fills-blanks-only. Skips documents no longer `pendiente` (editing `line_ids` on an already-converted document wouldn't do anything real). Returns `Documentos revisados: X | Líneas actualizadas: Y`. Verified via `odoo-bin shell`: a document imported with no matching rule yet, then a rule created afterward, then the button correctly filled the line on retry; a second call afterward correctly reported 0 lines updated (nothing left to fill); and an already-converted document in the same selection was correctly excluded from both the revised count and any line changes.
  - **Real bug hit in production, fixed here**: clicking this button (or `action_convertir_a_factura_masivo`, or the analogous `action_fix_mangled_accents`/`action_extraer_codigo`/`action_retry_sync`/`action_retry_pending_sync_notify` elsewhere in this module) from an **already-open form view** updated the database correctly but left that form showing stale field values — a plain `display_notification` action does **not** make the web client re-read the record, so nothing visibly changed until a manual page refresh. Confirmed via a real screenshot: the user clicked "Aplicar Reglas de Categorización" on a document with 3 configured rules that should have matched, saw no visible change, and reported "no pasó nada." Fix: every one of these six actions now chains `'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}` inside the notification `params` (same pattern stock Odoo itself uses, e.g. `account/models/account_account.py`, `account_online_payment/models/account_online_link.py`) — the client shows the toast, then immediately reloads the current view. `action_retry_sync` (`sat_product_catalog.py`) had it worse: it returned nothing at all, not even a notification, despite actually retrying the sync — now returns the bare `soft_reload` action.
  - **Separate, still-open question for that same production case**: even after this UI fix, if the notification still reports `Líneas actualizadas: 0` for a document whose lines visibly match a rule's keywords, the real cause is a **non-match in `_sat_find_matching_rule()`'s domain**, not the UI — the two most likely culprits, given `campo_condicion`/keywords looked correct in the reported case: (1) **`company_id` mismatch** — if whoever created the rule had a different active company selected (relevant only if multi-company is enabled) than the document's own `company_id`, the rule is invisible to the search regardless of anything else matching; (2) **duplicate `res.partner` record** — the rule's `partner_ids` might reference a *different* "Puma Energy Guatemala, S.A." contact record than the one actually set on the document's own `partner_id` (same display name, different id) — `_sat_find_or_create_partner()` resolves/creates partners by NIT automatically, so if the rule's contact was picked manually and doesn't happen to be that same auto-resolved record, they silently never match. Not yet reproduced/confirmed against real data — pending the user retrying after this fix and reporting the exact notification text.
- **Conversion rule is symmetric by direction, three options each**: `recibida` (purchases) → factura de proveedor / factura rectificativa (both via `action_convertir_a_factura()`, see `move_type` logic above) / **Orden de Compra** (`action_convertir_a_orden_compra()`). `emitida` (sales) → factura de cliente / factura rectificativa (same `action_convertir_a_factura()`) / **Pedido de Venta** (`action_convertir_a_pedido_venta()`). Each of the two order-conversion actions raises `UserError` if called on the wrong `direction` — `action_convertir_a_orden_compra()` requires `recibida`, `action_convertir_a_pedido_venta()` requires `emitida` — verified via `odoo-bin shell` in both directions (right-direction succeeds, wrong-direction raises). This replaced an earlier, incorrect assumption in this doc that `emitida` documents had no order-conversion path at all ("Construtec's sales are handled outside Odoo") — the user explicitly asked for the sales-order path once emitted documents started actually flowing into this module.
- **`_sat_revertir_a_pendiente()`** (on the header) puts a document back to `pendiente` (and clears `move_id`/`purchase_order_id`/`sale_order_id`) if the accounting record generated from it gets deleted — otherwise a document would stay stuck showing `convertido_factura`/etc. forever pointing at a record that no longer exists, with no way to re-convert it (the conversion buttons are `invisible` unless `state == 'pendiente'`). Wired via `unlink()` overrides on `account.move`/`purchase.order`/`sale.order` in this module (`models/account_move.py`/`purchase_order.py`/`sale_order.py`) — each already has its own `sat_document_id` back-reference (used by the existing smart button), so the override just captures that recordset before calling `super().unlink()`, then calls `_sat_revertir_a_pendiente()` on it. Deliberately only on **delete**, not on cancel (`button_cancel()`) — the user asked specifically for "si se borra", and reverting on cancel would be a different, not-yet-requested behavior (a cancelled move/order still exists as a record, just in a non-active state). If `super().unlink()` raises (e.g. Odoo refuses to delete a posted/locked move without `button_draft()` first), the revert never runs — atomic by construction, no explicit guard needed. Verified via `odoo-bin shell` for all three conversion paths: delete the factura/orden de compra/pedido de venta → document reverts to `pendiente` with its FK cleared, and the factura case was also re-converted successfully afterward to confirm the button actually works again, not just that the state field changed.
- **`action_convertir_a_orden_compra()`** — builds `purchase.order.line` records from `line_ids` (needs `product_id` per line, unlike the factura path which only needs `account_id`) and re-parents the attachments the same way. Confirming/receiving/billing from there on is 100% native Odoo (`purchase_stock`) — nothing custom: confirm the PO → a Receipt (`stock.picking`) is auto-created → validate it to actually move stock → "Create Bill" from the PO for the vendor bill. This is why the module depends on `purchase_stock` (not just `purchase` — plain `purchase` has no stock/receipt integration at all, that glue lives specifically in `purchase_stock`).
- **`action_convertir_a_pedido_venta()`** — same shape as the purchase-order path but builds `sale.order.line` records (`product_uom_qty` instead of `product_qty`, `client_order_ref` instead of `partner_ref`) on a plain `sale.order` (module only depends on `sale`, not `sale_management` — no quotation templates/online signing needed for this). Note `sale.order.line.tax_ids` is a `store=True, readonly=False, precompute=True` computed field in stock Odoo (auto-defaults from product/fiscal position) — passing it explicitly in the `create()` vals still wins over the computed default, same as any precompute field, so setting it from the DTE line's `tax_ids` works as expected.
  - Both conversion paths share `_sat_get_or_create_generic_product()`: line `product_id` is optional in `construtec.sat.document.line` (manual mapping, see above), but both `purchase.order.line.product_id` and `sale.order.line.product_id` are required. This helper searches `product.product` by exact name match on the DTE line description, or creates a new **storable** product (`product.template` with `type='consu'`, `is_storable=True`, `purchase_ok=True`, `sale_ok=True` — `is_storable` lives on `product.template`, not `product.product`, so the generic-product path creates a template and takes its `product_variant_id`, it can't `product.product.create()` directly with that field) so it actually counts for inventory control and is usable from either conversion path, since the same generic product (matched by description) could get reused by a later document of the opposite direction.
- **`account.move.sat_document_id`** (`models/account_move.py`), **`purchase.order.sat_document_id`** (`models/purchase_order.py`), and **`sale.order.sat_document_id`** (`models/sale_order.py`) are the only changes to those three existing models — a readonly back-reference plus an `action_view_sat_document()` smart-button opener on each. Nothing else about invoicing/partida_numero logic changed.
- **`construtec.sat.import.log`** (`models/sat_import_log.py`) is a separate, complementary audit trail written on *every* `create_from_dte` attempt (success/error/`skipped_duplicate`), including ones that never produced a `construtec.sat.document` (e.g. a duplicate `numero_autorizacion`) — the header's own `state` only tracks what happens *after* creation (factura vs. orden de compra vs. still pending), not the import attempt itself.
- Menu: new top-level "Documentos SAT" under Accounting (`account.menu_finance`), listing the bandeja (default-filtered to `pendientes`), a **"Detalle de Facturas SAT"** list (`construtec.sat.document.line`, read-only, one row per line item — `numero_autorizacion`/`partner_id`/`nit_contacto`/`fecha_certificacion` flattened onto the line via `related` fields so it works as a flat reporting view without leaving the line model), and the log. The main document list is ordered contact → NIT → fecha first (`partner_id`, `nit_contacto`, `fecha_certificacion`, then `direction`/`tipo_dte`/`numero_autorizacion`/`monto_total`) per explicit user request, with a red `decoration-danger` row style when `anulado`.
- **XML viewer on the document form** (explicit user request — "quisiera poder visualizar el dato desde dentro de Odoo... la estructura del XML"): `xml_content` (`fields.Text`, `compute='_compute_xml_content'`) reads `xml_attachment_id.raw` (actual bytes, resolved by Odoo whether the attachment lives in the filestore or the DB — no manual base64 decode needed, unlike `datas`) and reformats it with `xml.dom.minidom.toprettyxml()` so the SAT's un-indented single-line certified XML becomes readable; falls back to the raw decoded text if pretty-printing ever fails (malformed XML, not expected since it's the same file already parsed successfully at import). Shown in a new "XML" notebook page. Page itself is `invisible="not xml_attachment_id"` (nothing to show on a document with no XML, e.g. one created via `create_from_dte_xml` variants that never got one — though in practice `xml_attachment_id` is always set for anything imported through the real pipeline).
  - **Real bug, widget swapped**: first built with `widget="ace" options="{'mode': 'xml'}"` (Odoo's built-in Monaco-based code-editor field) - reported in production as showing only a byte-count placeholder ("71.00 bytes") instead of the actual content, even though `_compute_xml_content()` itself was verified correct in isolation (produces the full pretty-printed text from a real downloaded XML). Root cause not fully confirmed (no direct access to inspect the live JS console), but the `ace` field is a heavier component (loads the Monaco editor bundle) that isn't used anywhere else in this module/the accounting app, unlike the plain `text` widget which is a basic textarea with zero extra JS dependencies. Swapped to `widget="text"` (`class="font-monospace"` for readability) - same underlying field/compute, just a simpler, more robust renderer. If a future need justifies syntax highlighting again, re-verify `ace` actually renders correctly in this specific Odoo Enterprise deployment before reintroducing it.
  - **`store=True`, added later — real backup requirement**: the user found at least one real document that had already lost its `xml_attachment_id` (the attachment itself gone/deleted, whether by manual cleanup or an `ir.attachment` garbage-collection pass) — with the field non-stored, that document's XML was unrecoverable, and any OTHER document was one accidental attachment deletion away from the same fate. Making the field `store=True` turns it into a real, independent copy of the certified text living in this row of the database, immune to the attachment being deleted later — and as a side benefit, updating the module automatically backfills `xml_content` for every existing document that still has its attachment (Odoo recomputes a newly-`store=True` field for all existing rows on `-u`), no manual migration script needed. The compute method was changed to `continue` (skip, leaving the stored value untouched) instead of setting `xml_content = False` when `xml_attachment_id` is empty — critical, since `@api.depends('xml_attachment_id')` means the compute re-runs the moment the attachment disappears, and the original code would have wiped the very backup it exists to protect at exactly the moment it's needed. **Real limitation, not fixed by this change**: a document that had ALREADY lost its attachment before this feature existed has no recoverable text - this only protects documents that still have their attachment at the time the module is updated, and prevents future loss going forward.

**Current state of the pieces outside this module**: the portal-login/download side is no longer n8n browser-automation nodes — it turned out Agencia Virtual blocks/rate-limits CDP-controlled browsers, so downloading now happens via an adapted Selenium bot (`C:\Users\Alex\Documents\n8n\sat-bot\run_sat_download_only.py`, isolated from its original source project, stripped of its own API-upload/WhatsApp features) invoked by an n8n **Execute Command** node (installed as an always-on Windows service via NSSM, `NODES_EXCLUDE=[]` to keep that node enabled — it's blocked by default since n8n v2.0). That part downloads real XML/PDF to a local `outbox` folder and is verified working end-to-end. Still true: no line-level auto-mapping (see above).

**`action_import_from_outbox()`** (`@api.model` on `construtec.sat.document`, `models/sat_document_import.py`) closes the loop from that `outbox` folder into this module — deliberately implemented as Odoo-side code that reads the local filesystem directly, **not** an external script calling the API over XML-RPC. Since Odoo and the SAT bot run on the same machine, there's no RPC hop needed: the button calls `create_from_dte()` as a plain in-process ORM call. What it does:
- Reads the outbox root from system parameter `construtec_account_19.sat_outbox_path` (default `C:\Users\Alex\Documents\n8n\sat-bot\data\outbox`), globs `*/section_*/xml/*.xml` under it, and maps `section_1` → `direction='recibida'`, `section_2` → `'emitida'` (confirmed against real downloads: `section_1` is where the DTE's `Receptor` is the account's own NIT, i.e. purchases).
- Parses each DTE (`xml.etree.ElementTree`, namespace `http://www.sat.gob.gt/dte/fel/0.2.0`) into the same shape `create_from_dte` expects — header fields, `lines`, base64 of the XML plus its matching PDF if one exists alongside it (`<section>/pdf/<same-stem>.pdf`). `fecha_certificacion` comes off the XML as a local ISO datetime with a `-06:00`-style offset and gets converted to naive UTC before being handed to the `Datetime` field.
- Calls `self.env['construtec.sat.document'].create_from_dte(vals)` per file and tallies `success`/`skipped_duplicate`/`error`, returning an `ir.actions.client` `display_notification` with the summary.
- **File lifecycle per XML+PDF pair** (explicit user request — the original `botSat` project just deleted everything on any non-error HTTP response, see `insert.py`'s `upload_files_batch`/`send_xml_files_one_by_one`; this improves on that by never silently destroying a file that wasn't actually a true duplicate): `success` → both files deleted (already safe as `ir.attachment`s on the new document); `skipped_duplicate` → both files **moved**, not deleted, to `data/duplicados/<empresa>/<section>/{xml,pdf}/` (mirrors the outbox's own folder structure) so there's a local trail of what got re-downloaded; `error` → left untouched in outbox for the next run to retry.
- **Excel pass**: after all XML in a run, separately globs `*/section_*/excel/*.xls*` and, for each row (matched to an existing document by `numero_autorizacion` via `update_from_excel_row()`), writes the Excel-only fields listed above. The Excel file itself is deleted after processing regardless of how many/few rows matched — it's a multi-invoice summary, not a per-invoice artifact, so it doesn't get a "duplicados" concept of its own; reprocessing the same Excel later is harmless since `update_from_excel_row` is a plain idempotent `write()`. Uses `xlrd` (ships with Odoo) because the portal's export is legacy `.xls`, not `.xlsx` — `xlrd` 2.x can *only* read `.xls` (dropped `.xlsx` support), which happens to be exactly right here.
- **Verified against real data** at every stage: 35 downloaded XML with several re-downloaded copies of the same DTE (17 truly-unique created, 18 correctly flagged as duplicate on the first run, 0/35 created and all 35 duplicate on a second run over the same files); a real XML+Excel pair for the same `numero_autorizacion` (all new header fields, including `estado_sat='Vigente'`/`anulado=False`, populated correctly); and the duplicate file-move path (re-supplying an already-imported XML+PDF correctly moved them to `duplicados/`, left the DB at exactly one record, and did not touch the originals' data). Safe to re-run any time, including from a future scheduled action — nothing here is exposed over XML-RPC/JSON-RPC, it's purely internal.
- Reachable from Accounting → Documentos SAT → **"Importar desde SAT"** (an `ir.actions.server` menu item, not a form button, since it isn't scoped to one record). This is the manual/on-demand path, meant for testing or a human-triggered re-scan of the outbox.

**Known real-data caveat, not yet acted on**: at the time this was built, the actual outbox on disk (`C:\Users\Alex\Documents\n8n\sat-bot\data\outbox\`) contains **856 XML+PDF pairs** for a company folder named `120360268_-_CONSTRUTEC_ASESORES__SOCIEDAD_AN_NIMA` (NIT 120360268) — evidently downloaded against the real Construtec Asesores SAT account at some point outside this conversation's tracked runs, not just the ~110 from the personal-account (66209951) testing done throughout this file's history. The first real "Importar desde SAT" run against the live Odoo will attempt all 856+110 in one pass — worth being deliberate about when that first run happens (e.g. confirm the Odoo API/database connection is the intended one first) rather than triggering it incidentally.

**`create_from_dte_xml(xml_base64, direction)`** (`@api.model`, same file) is the path meant for n8n (or any external orchestrator) to call **directly over XML-RPC/JSON-RPC** — the design settled on n8n owning *when* to upload (it already knows what it just downloaded and doesn't need to re-scan a folder), while Odoo keeps owning *all* the parsing and the anti-duplicate logic (n8n doesn't need to track "what did I already upload" itself — it can resend the same XML any time and Odoo silently no-ops via `numero_autorizacion`, read from the XML content itself, not trusted from the caller). Takes only the XML in base64 plus `direction` — **no PDF, by explicit choice** (`pdf_attachment_id`/`pdf_base64` stay empty on documents created this way). Internally it's a thin wrapper: parse with the same `_parse_dte_xml()` used by `action_import_from_outbox()`, then call `create_from_dte()` — verified against 3 real downloaded XML (created successfully, no `pdf_attachment_id`, and a resend of the same XML correctly returned `skipped_duplicate` without creating a second record).

**`action_fix_mangled_accents()`** (`@api.model`, `models/sat_document_import.py`, menu "Documentos SAT" → "Corregir Acentos Dañados") is a one-time-per-occurrence maintenance action for the same mangled-accent bug `_fix_mangled_accents()` guards against on import (see the comment above `_ACCENT_LOWER`), for data that predates the fix, or for words the dictionary didn't know yet at import time — e.g. `res.partner`/`product.template` names, which never go through the DTE parser at all (a product's name comes from the catalog, not from a SAT document). Scans `res.partner.name`, `product.template.name`, the header text fields (`nombre_emisor`/`nombre_receptor`/`nombre_comercial_emisor`/`direccion_emisor`/`nombre_certificador`/`nombre_establecimiento`), and `construtec.sat.document.line.descripcion` for a literal `?`, and applies `_fix_mangled_accents()` — same "don't guess" rule as at import time: only writes on a confident dictionary match, everything else is left untouched and logged (server log, not the UI) for manual review. Verified via `odoo-bin shell` with synthetic records reproducing the real reported cases (`Avi?n Company, S.A.` → `Avión Company, S.A.`, `[C2X-2] COMBO 2 C?MARAS...` → `...CÁMARAS...`, plus a `GARC?A`/`AN?NIMA` partner and a document/line pair) — all fixed correctly, an unresolvable synthetic word was correctly left alone, and cleanup confirmed. Caught two real dictionary gaps in the process: `CAMARA`/`CAMARAS` and `LOPEZ` (the exact surname from the real FAPE document earlier in this file) were missing from `_KNOWN_WORDS_RAW` — added both. Note for future `odoo-bin shell` runs with Spanish accented literals piped via stdin on Windows: set `PYTHONIOENCODING=utf-8`/`PYTHONUTF8=1` first, otherwise `sys.stdin.read()` raises `UnicodeEncodeError: ... surrogates not allowed` on the accented bytes.

## Catálogo de Productos de Proveedor (referencia de precio, no `product.product`)

`construtec.sat.product.catalog` (`models/sat_product_catalog.py`) answers a real gap: `construtec.sat.document.line` accumulates products from many different suppliers (materials, hardware, whatever a `recibida` DTE lists), but creating a real `product.product` per line item is the wrong level of detail for accounting — too many one-off items, no purchasing/inventory value at that granularity. What técnicos *do* want is a quick lookup of "what did we last pay this supplier for this item, and when" without any of that becoming part of the accounting product master. This model is that lookup table — deliberately **not** a `product.product`.

- **Fields**: `name` (from the DTE line's `descripcion`), `codigo` (see extraction rule below), `partner_id` (proveedor — only makes sense for `direction='recibida'`, an `emitida` document has no "proveedor"), `uom_id` (Many2one `uom.uom`, **always blank on auto-creation** — the SAT DTE has no unit-of-measure field at all, so this is filled in by hand by whoever knows the actual unit), `precio_referencia` (unit price from the most recent matching line), `primera_fecha_compra`/`ultima_fecha_compra` (both `Date`, readonly), `sync_state` (`pendiente`/`sincronizado`/`error`) + `sync_error`/`sync_date` for the Community sync below.
- **Dedup key**: `(company_id, partner_id, name_normalized)` unique constraint, where `name_normalized` is `name.strip().upper()` (computed, stored). No fuzzy matching — a supplier that writes the same product two slightly different ways on two invoices gets two catalog rows, on purpose (matches this module's existing "don't guess" philosophy, see `_fix_mangled_accents`).
- **`codigo` extraction** (`_sat_extract_codigo(name)`, module-level function): the SAT DTE has no separate product-code field, so if a supplier includes one it's embedded in `descripcion` in one of three shapes, tried in this order — bracketed (`"[C2X-2] COMBO 2 CAMARAS..."` → `C2X-2`), before a pipe (`"8471.30.00 | LAPTOP DELL..."` → `8471.30.00`), or a leading digit run of 4+ followed by whitespace (`"784512 CABLE UTP CAT6..."` → `784512` — the 4-digit floor is deliberate, so a leading quantity like `"2 CAJAS DE CLAVOS"` isn't misread as a code). No match → `False`, same "leave it blank rather than guess" rule as everywhere else in this module. Computed **once, at catalog-entry creation** (`_sat_register_from_line`) — never recomputed on the update path, since `name` itself never changes after creation (only `precio_referencia`/`ultima_fecha_compra` do). Editable by hand afterward; a manually-set or already-populated `codigo` is never overwritten automatically.
- **`action_extraer_codigo()`** (menu "Documentos SAT" → "Extraer Código de Producto") is the one-time backfill for entries created before this field existed — same "only touch what's empty" rule as `action_fix_mangled_accents`. Verified via `odoo-bin shell`: all 3 extraction shapes plus 2 negative cases (free-text description, and a short leading quantity that must NOT be read as a code) all matched expectations; the backfill action recovered a cleared `codigo` without touching an entry that already had one.
- **Populated automatically from `create_from_dte()`** (see `sat_document.py`, right after `line_ids`/attachments are created): loops `document.line_ids` and calls `ConstructecSatProductCatalog._sat_register_from_line(document, line)` for each — skipped entirely for `direction='emitida'`. Each call is wrapped in its own `try/except` (logged, not re-raised) so a problem here can never prevent the SAT document/factura itself from being saved — that's the actually-important record.
- **Date logic handles backfill, not just chronological imports**: `primera_fecha_compra` only moves *earlier*, `ultima_fecha_compra`/`precio_referencia` only move *later-or-equal* (by the document's `fecha_certificacion`, not import order) — importing an old historical range *after* recent documents were already imported won't stomp `ultima_fecha_compra`/`precio_referencia` with stale data, and re-importing the same range twice is a no-op (no spurious sync). Verified via `odoo-bin shell`: 3 synthetic documents for the same supplier+product created out of chronological order (recent, then an older backfill, then an even-more-recent one) — `primera_fecha_compra` correctly tracked the oldest, `ultima_fecha_compra`/`precio_referencia` correctly tracked the newest at each step, and the catalog never duplicated the row (`search_count` stayed at 1).

### Sync hacia el Catálogo de Materiales (`construtec_sat_catalog_sync_19`, ahora instalado también en Enterprise)

**Actualizado 2026-09-01 - ya no es solo un contrato documentado, está construido e instalado en ambos lados.** `construtec_sat_catalog_sync_19` (originalmente Community-only) ahora también vive en este árbol de Enterprise - mismo modelo `construtec.materials.catalog.mirror`, mismo `_name`. Este módulo pasó a ser una dependencia real de `construtec_account_19` (manifest).

- **Se sincroniza TODO (bienes y servicios) - el filtro vive en el consumidor, no en el origen** (segunda corrección del usuario sobre el diseño de esta sección - primero se descartó curar por proveedor a mano, luego se descartó también filtrar por `bien_o_servicio` en el origen: "creo que sí se van a sincronizar todos los productos... aunque ahorita para esta solicitud de materiales solo vamos a filtrarlos del tipo bien... en un futuro voy a necesitar los productos de tipo servicio también"). `construtec.sat.product.catalog` gana `bien_o_servicio` (Selection, copiado de `construtec.sat.document.line.bien_o_servicio` - dato real del propio DTE - al crearse la entrada, nunca recalculado después, mismo patrón que `codigo`) - pero **no se usa como filtro de sincronización**, solo viaja en el payload (`_sat_prepare_materials_catalog_vals()`) para que cada consumidor decida. El motivo del cambio: un futuro consumidor de este mismo catálogo (otra sección todavía no construida) sí va a necesitar Servicios - filtrar en el origen habría dejado esos datos sin sincronizar y sin forma de recuperarlos después sin re-importar todo. El filtro real hoy vive en `account.payment.order.material.line.catalogo_id` (`construtec_account_payment_order_19`, `domain="[('bien_o_servicio','=','B')]"`), no aquí.
- **Un solo destino: copia local en Enterprise** (misma base, sin red) - `self.env['construtec.materials.catalog.mirror'].sudo().sync_from_enterprise(vals)`, llamada ORM directa vía `_sat_sync_local_mirror()`. El `sudo()` va aquí, en el llamador de confianza (este método construye `vals` desde sus propios campos, no de input externo) - `sync_from_enterprise()` en sí sigue sin `sudo()`, para que la vía RPC (el pull que hace Community, ver más abajo) siga dependiendo del ACL real del usuario de integración.
- **Cambio de diseño (2026-09-01): ya no empuja hacia Community.** Antes de esta fecha, `_sat_sync_to_community()` también intentaba un segundo destino - una copia remota en Community vía XML-RPC saliente (4 Parámetros del Sistema `construtec_account_19.community_*`, timeout de 10s con `_TimeoutTransport`/`_TimeoutSafeTransport`). Pedido explícito del usuario, comparando contra el patrón "pull" que ya usa `construtec_account_payment_order_19` para empleados/cuentas analíticas: *"¿no sería mejor que Community jale la información de Enterprise?"* - se retiró por completo ese bloque (el método se renombró a `_sat_sync_local_mirror()`). Ahora Community jala directamente esta misma copia local (`construtec.materials.catalog.mirror`, ya poblada aquí) por su cuenta - ver el CLAUDE.md de `construtec_sat_catalog_sync_19`, sección "Sincronización Community↔Enterprise: PULL, no push".
- **`_sat_prepare_materials_catalog_vals()`** (`sat_product_catalog.py`) sigue siendo el único lugar que arma el payload para la copia local - incluye `company_id` (campo del modelo, no existía cuando solo vivía en la Community de una sola compañía).
- **Trigger**: `_sat_sync_local_mirror()` corre síncrono, justo después de que `_sat_register_from_line()` realmente crea una fila nueva del catálogo o cambia `primera_fecha_compra`/`ultima_fecha_compra`/`precio_referencia` en una existente - no en cada llamada (una importación que no cambia nada no re-sincroniza).
- **`sync_state`/`sync_error`/`sync_date` ahora reflejan solo la copia local** - un fallo real (poco probable, sería un problema de escritura en la propia base de datos) se registra igual para revisión/reintento (botón "Reintentar Sincronización", acción masiva "Reintentar Sincronizaciones Pendientes", cron horario `data/ir_cron_sat_product_catalog.xml`/`_cron_retry_pending_sync`) - la red de seguridad se mantiene, solo cambió qué hace cada reintento por debajo.
- **What gets sent** (`_sat_prepare_materials_catalog_vals()`):
  ```
  {
      'origin_id': <int, this record's own id in Enterprise - the upsert key>,
      'name': <str>,
      'codigo': <str or False, see the codigo extraction rule above>,
      'partner_name': <str, partner_id.display_name - plain text, NOT an id: Community's res.partner ids mean nothing here>,
      'partner_vat': <str or False>,
      'uom_name': <str or False, uom_id.display_name>,
      'currency_name': <str, e.g. 'GTQ'>,
      'precio_referencia': <float>,
      'primera_fecha_compra': <'YYYY-MM-DD' str or False>,
      'ultima_fecha_compra': <'YYYY-MM-DD' str or False>,
      'company_id': <int>,
      'bien_o_servicio': <'B'/'S' str or False>,
  }
  ```
- **Verificado con `odoo-bin shell` contra `construtec_test`** (2026-09-01): línea con `bien_o_servicio='S'` → espejo local creado igual que una con `'B'` (ambas se sincronizan, sin filtro aquí), `bien_o_servicio` viaja correctamente en el payload de las dos; intento remoto falla limpio en ambos casos (parámetros no configurados en este entorno, comportamiento esperado, no depende del tipo). El filtro real (solo "Bien" para la Solicitud de Materiales) se verificó del lado consumidor - ver el CLAUDE.md de `construtec_account_payment_order_19` (sección "Catálogo SAT en la Solicitud de Materiales"). Ver también el CLAUDE.md de `construtec_sat_catalog_sync_19` para el detalle completo del modelo/`name_search`/seguridad.

## Constancias de Retención de IVA (modelo separado de construtec.sat.document)

A user request to also archive "Constancias de Retención del IVA e ISR Recibidas" (a
different Agencia Virtual screen: Servicios Tributarios > Constancias de Retenciones y
Exenciones > Constancias de Retención del IVA e ISR Recibidas) — **deliberately a
separate model**, not part of `construtec.sat.document`, per explicit user request ("no
lo podemos trabajar en documento SAT"). A Constancia certifies that a client withheld
part of the IVA when paying Construtec for a sale — since this screen is "Retenciones
**Recibidas**", it always relates to `direction='emitida'` documents (Construtec's own
sales), never `recibida`.

- **`construtec.sat.retention`** (`models/sat_retention.py`) — header: `numero_constancia`
  (unique, the PDF's own "Número de Constancia"), `fecha_emision`, `nit_agente_retenedor`/
  `nombre_agente_retenedor` (the client who withheld), `agente_retenedor_partner_id`
  (resolved by NIT via **search only, no create** — deliberately different from
  `construtec.sat.document._sat_find_or_create_partner`, since this field is informational/
  reporting only, not the source of a real accounting record), `tipo_agente_retencion`
  (e.g. "CONTRIBUYENTES ESPECIALES"), `cantidad_facturas`, `monto_retencion_pdf` (the PDF's
  own "TOTAL" row, kept separate from `monto_retencion_total`/`monto_importe_neto_total`
  — both `compute='...', store=True` sums over `line_ids` — specifically so a
  parsing mismatch between the two is visible instead of silently trusted), `pdf_attachment_id`,
  `requiere_revision_manual` (see multi-invoice caveat below), and `state`
  (`pendiente`/`parcial`/`vinculada`, computed from how many lines have `sat_document_id` set).
- **`construtec.sat.retention.line`** — one row per invoice the constancia covers: `serie`/
  `numero_factura` (from the PDF), `concepto`/`tarifa`/`monto_importe_neto`/`monto_retencion`
  (from the PDF's "DETALLE DE CONSTANCIA" table), and `sat_document_id` (Many2one
  `construtec.sat.document`, domain `direction='emitida'`) — **resolved automatically on
  `create()`** by searching `construtec.sat.document` for a matching `serie` +
  `numero_documento` (confirmed from the real PDF: a Constancia references the original
  invoice via **Serie + Número de Factura**, NOT the DTE's `numero_autorizacion` UUID — those
  are exactly the existing `construtec.sat.document.serie`/`.numero_documento` fields, no new
  matching key needed). `move_id`/`partner_id` are `related` fields off `sat_document_id` for
  quick access. If no matching document exists yet (e.g. the constancia was imported before
  the corresponding sales invoice), the line is created unlinked and the header's
  **"Vincular Facturas"** button (`action_vincular_facturas`, fills-blanks-only, same
  "suggestion, not a silent lock-in" convention as `construtec.sat.categorization.rule`)
  retries the search later.
- **`create_from_pdf(pdf_base64, pdf_filename=None)`** (`@api.model`, `models/sat_retention.py`)
  is the entry point, idempotent on `numero_constancia` (returns `state='skipped_duplicate'`
  on a repeat, same pattern as `construtec.sat.document.create_from_dte`). Parses via
  `_parse_constancia_pdf` (`models/sat_retention_import.py`), creates the header + lines +
  `ir.attachment` in one transaction, and resolves `agente_retenedor_partner_id`. Reachable
  from the UI via **`construtec.sat.retention.import.wizard`** (menu "Documentos SAT" >
  "Importar Constancia (PDF)") — a simple upload-a-PDF-and-click-Importar wizard, since
  there's no automated download path from the bot yet for this screen (see below).
- **PDF parsing** (`_parse_constancia_pdf`, `models/sat_retention_import.py`) uses
  `pdfminer.six` (`extract_text`), **not** `PyPDF2` — both are already available in Odoo's
  bundled Python (no new dependency). `PyPDF2.extract_text()` was tried first and discarded:
  besides the same accent corruption described below, its table-cell reading order is
  unreliable for this form (date and Serie code came out concatenated with no separator,
  DETALLE DE CONSTANCIA columns out of visual order). `pdfminer.six` puts each value on its
  own line, which is reliable enough to anchor on fixed label text with regex (the form is a
  fixed SAT layout, "SAT-2229"). Fields extracted: `numero_constancia`, `nit_contribuyente`/
  `nombre_contribuyente` (should match Construtec's own NIT, since this is "Recibidas"),
  `fecha_emision` (from separate Día/Mes/Año labels), `cantidad_facturas` + a list of
  Serie/Número-de-Factura pairs, the DETALLE DE CONSTANCIA rows (concepto/tarifa/importe/
  retención — matched by regex on the `Q[\d,]+\.\d{2}`/`\d+%` value shapes, not by position,
  since concepto is free text), the PDF's own "TOTAL" retention amount, and
  `nit_agente_retenedor`/`nombre_agente_retenedor`/`tipo_agente_retencion`. Verified against
  the one real PDF available (`1771521747491.pdf`, `construtec_test`): every field extracted
  correctly, and the line's `serie`/`numero_factura` (`0E34E0C2`/`2323663424`) correctly
  auto-matched a REAL `construtec.sat.document` already present in `construtec_test`
  (`direction='emitida'`, same serie/numero, `nombre_receptor` matching the PDF's own agente
  retenedor name) — a genuine end-to-end match against real data, not just a parsing test.
  Also verified: re-importing the same PDF returns `skipped_duplicate`; `action_vincular_facturas`
  is a no-op both when already linked and when no matching document exists yet (correctly
  stays `pendiente`, never guesses a wrong match).
- **A second, DIFFERENT accent-corruption bug from the one `_fix_mangled_accents` was built
  for**: the DTE XML corruption (see below) replaces an accented character with a literal
  `?`; this PDF's corruption (a font-encoding issue inside the PDF itself, from
  `pdfminer.six`'s extraction) replaces it with the Unicode replacement character `�`
  (U+FFFD) instead — confirmed on real fixed form labels ("RETENCIÓN" → "RETENCI�N",
  "AÑO"/"DÍA" → "A�O"/"D�A"). `_fix_pdf_accents()` (`sat_retention_import.py`) reuses the
  *same* `_KNOWN_WORDS_RAW` dictionary from `sat_document_import.py` by replacing `�` with
  `?` before calling `_fix_mangled_accents()` — avoids maintaining two separate word lists
  for what is, once normalized, the same "recover an accented character by dictionary match,
  never guess" problem. Only applied to free-text fields (contact/agent names, `concepto`,
  `tipo_agente_retencion`) — never needed for the numeric/code fields that actually drive the
  invoice-matching logic.
- **Multi-invoice case (`cantidad_facturas > 1`) — CONFIRMED against a real 7-invoice PDF**.
  Turns out the form uses two genuinely different layouts, not just "more rows in the same
  table": for exactly 1 invoice, the Serie/Número pair sits directly on the single page next
  to a 1-row "DETALLE DE CONSTANCIA"; for more than 1, that page carries only an **aggregated**
  total (no per-invoice data at all) and a **second page** appears with a completely different
  table, "DETALLE DE RETENCIONES" — one row per invoice, columns Serie/Factura/Fecha, followed
  by **3 repeated groups** of Tarifa/Importe/Retención (only one of the three is non-zero per
  row in both real examples seen — the other two read `0%`/`Q0.00`, seemingly reserved slots for
  other retention-rate categories that didn't apply to Construtec's own retentions). Parsing:
  detect this second layout by anchoring on the "Serie Factura Fecha Tarifa Importe Retención
  Tarifa Importe Retención Tarifa Importe Retención" header (case-insensitive — this header
  prints as "Retención", title case, unlike "DETALLE DE CONSTANCIA"'s all-caps "RETENCIÓN"
  column, a real formatting difference between the two tables); a per-invoice `tarifa`/
  `monto_importe_neto`/`monto_retencion` is computed by summing the 3 buckets (naturally
  `0 + 0 + X = X`) and taking whichever bucket's tarifa is non-zero. `cantidad_facturas` is
  derived from `len(lines)` in both layouts (**not** from a "Cantidad de Facturas" label
  position — that value's exact position in the extracted text differs between the 1-invoice
  and multi-invoice layouts, confirmed real and not worth chasing positionally once the line
  count itself is authoritative). `construtec.sat.retention.line.fecha_factura` (new field) only
  gets populated in the multi-invoice layout — the per-invoice date the DETALLE DE RETENCIONES
  table happens to expose that the single-invoice layout doesn't repeat. Verified via
  `odoo-bin shell` against the real 7-invoice PDF: all 7 Serie/Número pairs correctly parsed
  and **every one auto-matched a real `construtec.sat.document` already in `construtec_test`**
  (`state` went straight to `vinculada`), and the sum of the 7 lines' `monto_retencion` matched
  the PDF's own page-1 aggregated total exactly (`594.54`) — a real, non-coincidental
  cross-check. `nit_agente_retenedor`/`nit_contribuyente` regexes were also widened to accept a
  trailing `K` (Guatemalan NIT check digit — the 7-invoice PDF's own agent NIT is `543386K`,
  the first NIT seen in this module with that suffix). If a future PDF matches **neither**
  layout, the parser still falls back to `requiere_revision_manual=True` rather than guessing.
- **Bot automation — VERIFIED end-to-end against the real portal**:
  `C:\Users\Alex\Documents\n8n\sat-bot\run_sat_download_retenciones.py` (same
  `SAT_ENV_FILE`/env-loading pattern as the other 3 wrapper scripts) logs in, opens
  Servicios Tributarios > Constancias de Retenciones y Exenciones > Constancias de
  Retención del IVA e ISR Recibidas (`open_retenciones_iva_menu()`, mirroring the
  already-confirmed menu pattern in `run_sat_download_only.py::open_dte_menu_cuenta_personal`),
  fills the "PARÁMETROS DE BÚSQUEDA" panel (real PrimeFaces form: `formContent:itDel_input`/
  `formContent:itAl_input` for the date range, `formContent:itNumConstancia` for a specific
  constancia number, `formContent:btnBuscar`), and downloads the PDF for every row in the
  results table (`formContent:tblRetenedor`, one `<a id="...{n}:linkPDF">` commandLink per
  row — a plain form submit, not AJAX, so Chrome just downloads it like any file). Verified
  end-to-end (2026-08-17): searched 19/02/2026–19/02/2026, got 9 real results, downloaded all
  9 PDFs (`data/retenciones/<numero_constancia>.pdf` — confirmed the filename SAT serves
  *is* the número de constancia, no extra mapping needed), and one of them
  (`1771521747491.pdf`) is byte-for-byte the same document already parsed and linked in
  `construtec_test` earlier — closing the loop between the bot and the Odoo model with a real
  shared record, not just two things that happened to look similar.
  - **Real bug found and fixed, not a portal limitation as first suspected**: the date
    inputs are `readonly` (can't `send_keys` into them directly — confirmed, does nothing
    silently) so the calendar popup has to be driven by clicks. The popup's
    `.ui-datepicker-title` looked like it should be plain text ("Agosto 2026"), so the first
    version parsed it as such and drove Prev/Next buttons to step month-by-month — but this
    particular calendar instance has `changeMonth`/`changeYear` enabled, so
    `.ui-datepicker-title` actually contains **two `<select>` elements** (month, year), and
    reading `.text` off it concatenates every option from both ("Ene Feb Mar...2016
    2017...2026"). The month/year comparison silently never matched, so Prev/Next never
    actually moved past the current month — and the specific day being targeted (19 for
    Feb, 21 for Jul) just happened to also exist as a *future* day within the *current*
    month (August), which really is disabled (can't search a date that hasn't happened yet).
    That's what looked exactly like "the portal only allows searching the current month" —
    a real dead end that turned out to be a self-inflicted parsing bug, not a server-side
    restriction. Confirmed by testing the exact wide range (01/01/2026–17/08/2026) a human
    successfully used in the live portal (screenshot evidence, 100+ real rows) — the bug
    reproduced with narrower single-day ranges but the wide range coincidentally never hit
    a "day not yet in this month" collision, which is what made it look date-range-related
    at first. Fixed by using Selenium's `Select` on `.ui-datepicker-month`/`.ui-datepicker-year`
    directly instead of parsing title text or clicking Prev/Next at all — no
    per-month iteration needed, any date is reachable in 2 selects + 1 day click.
  - **`RETENCIONES_FECHA_DESDE`/`RETENCIONES_FECHA_HASTA`** (env vars, `DD/MM/YYYY`) drive the
    search range; `RETENCIONES_NUMERO_CONSTANCIA` narrows to one specific constancia (combines
    with the date range — confirmed it does **not** override/ignore the date filter, both must
    match). `RETENCIONES_DOWNLOAD_DIR` (default `sat-bot/data/retenciones`) is wired directly
    into Chrome's own download directory (`config.download_dir`), same mechanism the other
    bot scripts use — no separate move/rename step needed since SAT already names the file by
    número de constancia. `RETENCIONES_SOLO_DIAGNOSTICO=1` walks every page and logs counts
    without downloading anything — meant for sizing up a search before committing to a real
    pull against production.
  - **Pagination — a second real bug, found and fixed the same session**: `formContent:tblRetenedor`
    is a standard PrimeFaces paginated datatable (confirmed: a 106-row result only rendered
    100 `<tr>` in the DOM for page 1, with a `"Página 1 de 2"` `.ui-paginator-current` label) —
    an initial version that only read `//tbody/tr` once would have silently downloaded just
    the first page and looked complete. Fixed by looping: collect+download the current page's
    rows, then click `a.ui-paginator-next` (PrimeFaces standard; gains `ui-state-disabled` on
    the last page — that's the loop's exit condition) and wait for `.ui-paginator-current`'s
    text to change before continuing. Verified end-to-end (2026-08-17) with the exact wide
    range a human had successfully used manually (01/01/2026–17/08/2026, screenshot evidence):
    **106 real constancias found across 2 pages, all 106 PDFs downloaded** — including
    `1786455043496.pdf`, the same 7-invoice constancia already parsed and linked in
    `construtec_test` earlier this session (another real shared record between the bot and
    the Odoo model, this time the multi-invoice case). 9 of the 106 initially landed as
    `<numero> (1).pdf` — Chrome's own collision-rename, since those 9 were already on disk
    from an earlier narrower test — confirmed byte-identical to the originals and removed;
    this only happens when re-running an overlapping range against files already downloaded,
    not a bug in the search/download logic itself.
  - **Default search window: last 45 days.** Guatemala's IVA law (Decreto 20-2006 / Acuerdo
    Gubernativo 5-2013) requires the withholding agent to issue the constancia within 5
    business days of payment, but gives them until the first 15 business days of the
    *following* month to file their sworn withholding declaration with SAT — likely the actual
    trigger for a constancia becoming visible in Agencia Virtual, not the issuance date. Measured
    against the real 106-constancia backfill (111 invoice↔retention pairs spanning all of 2026
    to date): observed delay ranges 0–28 days, median 6, p95 19, p99/max 28, **0% past 30 days**.
    `RETENCIONES_FECHA_DESDE`/`_HASTA` default to `hoy - 45 días` / `hoy` when not set via env
    var (computed in `main()`, not a CLI arg — so a bare Schedule Trigger call always searches
    the right rolling window with no wiring needed), giving margin over the observed max plus
    the legal declaration-filing window.
  - **`run_sat_upload_retenciones_to_odoo.py`** — built, same shape as `run_sat_upload_to_odoo.py`:
    reads every PDF in `data/retenciones/`, calls `construtec.sat.retention.create_from_pdf` over
    XML-RPC, deletes the local file on success, moves it to `data/retenciones_duplicados/` on
    `skipped_duplicate`, leaves it in place on error for the next run to retry. Verified for real
    against a local Odoo instance serving `construtec_test` (not production — Odoo.sh still
    needs the module upgrade first, see the module's parent `CLAUDE.md`): all 106 backfilled PDFs
    uploaded successfully (0 errors, 0 duplicates) via actual XML-RPC calls, not just
    `odoo-bin shell`.
  - **Two more real parsing bugs found and fixed from the 106-PDF backfill** (18/106 — 17% —
    initially landed with `requiere_revision_manual=True`, down to 3/106 after these fixes):
    1. **Single-invoice constancias where the DETALLE DE CONSTANCIA row only prints ONE peso
       amount** (missing the "RETENCIÓN" figure right after "IMPORTE NETO DEL BIEN" in that
       position) **and** "TOTAL" isn't immediately followed by its own amount either — the real
       total instead only appears once, near the "Cantidad en letras" (amount-in-words) section
       at the very end of the document. Fixed with two changes: (a) `monto_retencion_pdf` falls
       back to a `Cantidad en letras:.*?Q([\d,]+\.\d{2})` regex when the primary
       `TOTAL\s+Q(...)` anchor doesn't match (that informational section is present in every
       constancia seen so far); (b) when exactly 1 Serie/Número pair is found but the DETALLE
       row's 2-amount pattern fails, the single line's `monto_retencion` is set to
       `monto_retencion_pdf` directly — **not a guess**: with exactly 1 invoice, that line's
       retention is mathematically forced to equal the constancia's own total, the same
       "only when there's exactly one logical value" reasoning already used for the automatic
       IVA tax default in `sat_document.py`. `monto_importe_neto`/`tarifa`/`concepto` are
       recovered from a looser single-amount variant of the row regex.
    2. **Anulada (voided) constancias** carry an "Anulada el DD-MM-YYYY" stamp that scrambles
       pdfminer.six's reading order across the *entire* rest of the document (Serie, Concepto,
       Tarifa, and the importe end up on disconnected lines, sometimes appearing before their
       own section headers) — confirmed real on 3 of the 106. Rather than chasing a positional
       fix for a layout this disordered (and for a retention that has zero real accounting
       effect anyway, since it's void), the parser now just detects the stamp
       (`Anulada el (\d{2})-(\d{2})-(\d{4})`) and sets the new `anulado`/`fecha_anulacion`
       fields — `requiere_revision_manual` stays `True` for these (the line amounts genuinely
       aren't recoverable from text alone), but now the form/list clearly explain *why*
       instead of leaving it an unexplained parsing failure. Verified: re-parsing all 106 stored
       PDF attachments with the fixed parser gives 103/106 fully resolved automatically and
       exactly the 3 real anuladas flagged for manual review, all 3 correctly carrying
       `anulado=True` — confirmed by deleting and recreating all 106 records from their stored
       attachments and getting the same clean split.
  - **Odoo.sh not yet updated**: none of this session's commits (including this whole retention
    feature) have reached production yet — `run_sat_upload_retenciones_to_odoo.py` will fail
    with a missing-method/model XML-RPC fault against Odoo.sh until Ajustes > Apps > Construtec
    Contabilidad > Actualizar is run there (same standing reminder as the rest of this file).
  - **n8n workflow built**: "SAT - Descargar Retenciones de IVA" (Schedule Trigger, same 8am/6pm
    cadence as the other 3 SAT workflows, duplicated from "SAT - Descargar documentos recientes")
    → Execute Command running `run_sat_download_retenciones.py` (no args, uses its own 45-day
    default) → Execute Workflow node calling **"SAT - Subir Retenciones a Odoo"** (duplicated from
    "SAT - Subir XML/PDF descargados a Odoo", Execute Command running
    `run_sat_upload_retenciones_to_odoo.py`). Both published/active in the local n8n instance.

**Bug real en producción, encontrado y corregido**: la vista de formulario de
`construtec.sat.retention` incluye `<chatter/>`, pero el modelo no heredaba `mail.thread` -
al abrir cualquier constancia ya creada, el controlador `mail/data` del cliente web fallaba con
`AttributeError: 'construtec.sat.retention' object has no attribute '_get_thread_with_access'`
(RPC_ERROR visible para el usuario, reportado real contra producción tras subir las primeras 106
constancias). A diferencia de `construtec.sat.document` (que deliberadamente no tiene
`mail.thread` y por eso los mensajes de auditoría se postean en `move_id.message_post()`, ver más
abajo), aquí sí vale la pena un chatter real - es un buen lugar para dejar rastro de cuándo se
aplicó una retención o por qué falló. Arreglado agregando
`_inherit = ['mail.thread', 'mail.activity.mixin']` al modelo. Verificado llamando directamente
`_get_thread_with_access()`/`message_post()` contra un registro real en `construtec_test` (no se
pudo probar contra el cliente web mismo sin iniciar sesión con contraseña real, algo que no se
hace por este medio) - ambos métodos ya existen y funcionan tras el fix.

### Conciliación contable de la retención contra la factura (NO automática por defecto)

Hasta aquí, todo lo anterior (`create_from_pdf`, `_sat_buscar_documento`, `action_vincular_facturas`)
solo **archiva y vincula** la constancia con la factura — no toca la contabilidad ni el saldo
pendiente de la factura. Eso es un hueco real (detectado por el usuario, no contemplado en el
diseño original): sin esto, una factura con retención se queda mostrando saldo pendiente por el
monto retenido para siempre, aunque en la práctica el cliente nunca la va a pagar en efectivo -
la SAT reconoce esos Q como ya cobrados vía la retención (un crédito fiscal a favor de Construtec,
aplicable contra su propio IVA por pagar).

- **Cuenta `110705 "IVA Retenido a Favor"` (activo corriente)** — ya existe en el plan de cuentas
  real de producción (creada a mano por el contador, espejo de la `110702 "ISR Retenido a Favor"`
  que ya existía para el caso de ISR - confirmado que **no** hay ninguna cuenta/impuesto para IVA
  retenido en ventas en el `l10n_gt` stock de Odoo: ese módulo solo modela retenciones cuando
  Construtec es quien retiene a un proveedor, `type_tax_use='purchase'`, nunca el caso inverso).
  `_sat_get_retencion_iva_account()` la busca por **código**, no por ID fijo (mismo criterio que
  `_sat_get_default_iva_tax` en `sat_document.py`) - y **deliberadamente no la auto-crea**: el
  usuario confirmó que ya existe en producción, así que si no aparece es una señal real de
  configuración faltante, no algo que adivinar.
- **Diario dedicado `"Retenciones IVA"` (código `RETIVA`, tipo `cash`)** — a diferencia de la
  cuenta de arriba, este SÍ se auto-crea la primera vez que hace falta
  (`_sat_get_or_create_retencion_journal()`), porque no hay ninguna razón para que exista de
  antemano en ninguna instalación. Es el mismo patrón usado en varias localizaciones
  latinoamericanas de Odoo para modelar retenciones: un diario tipo banco/caja cuya cuenta de
  contrapartida no es una cuenta bancaria real, sino la cuenta de activo de retención - confirmado
  contra el código fuente de Odoo 19 (`account/models/account_payment.py`,
  `_compute_outstanding_account_id`) que la cuenta de contrapartida real de un `account.payment`
  es `payment_method_line_id.payment_account_id`, **no** `journal_id.default_account_id` (ese es
  solo la cuenta "general" del diario) - por eso el código, tras crear el diario, escribe
  `payment_account_id` en la línea de método de pago entrante (`inbound_payment_method_line_ids`)
  generada automáticamente al crearlo.
- **`ConstructecSatRetentionLine.action_aplicar_retencion_contable()`** — por línea: crea un
  `account.payment` (`payment_type='inbound'`, `partner_type='customer'`, monto = `monto_retencion`
  de esa línea, diario = el de arriba), lo postea, y **concilia manualmente**
  (`account.move.line.reconcile()`, no ocurre solo al postear) la línea por cobrar de ese pago
  contra la línea por cobrar de la factura vinculada (`move_id`). Si la factura tiene más saldo
  que solo esta retención (ej. el resto se cobra en efectivo/banco después), la conciliación queda
  **parcial** de forma nativa (Odoo reparte automáticamente cuando los montos no calzan
  exactamente) - no hace falta lógica extra para ese caso. Guarda el pago en el nuevo campo
  `payment_id` de la línea (idempotente: una segunda llamada es no-op si ya está seteado).
  Validaciones antes de aplicar (todas con `UserError` explícito, nunca falla en silencio):
  factura vinculada y **posteada** (`move_id.state == 'posted'`), constancia no anulada, constancia
  no marcada `requiere_revision_manual` (sus montos por línea podrían no ser confiables), monto de
  retención distinto de cero.
- **`ConstructecSatRetention.action_aplicar_retenciones_contables()`** — botón de encabezado
  ("Aplicar Retención a Factura(s)", visible solo si `state == 'vinculada'` y ni anulada ni
  requiere revisión) + acción de servidor para selección múltiple en la lista (mismo patrón
  `binding_model_id`/`binding_view_types` que el resto del módulo) - loop por línea con
  `self.env.cr.savepoint()` individual, para que una línea con problema (ej. factura todavía en
  borrador) no tumbe el resto del lote. Deliberadamente un **botón manual, no automático al
  vincular** - mismo criterio que el resto de este módulo para cualquier acción que toque el libro
  mayor real (ej. `action_convertir_a_factura`): el usuario decide cuándo aplicar, no se dispara
  solo.
- **PDF visible como campo Binary** (`pdf_file`, `related='pdf_attachment_id.datas'`, más
  `pdf_filename` related) - mismo archivo que `pdf_attachment_id`, sin duplicar el binario en el
  registro, pero expuesto como campo propio para poder usar `widget="pdf_viewer"` en la vista
  (pestaña "PDF" del formulario) y verlo embebido sin salir del registro ni ir a la lista de
  adjuntos.
- **Mensaje de chatter en el pago, no en la factura ni en la constancia** (decisión explícita del
  usuario): `action_aplicar_retencion_contable()` postea en `payment.message_post(...)` - el pago
  es el asiento NUEVO que esta acción genera (la factura ya existía posteada de antes), así que
  ahí es donde tiene sentido dejar constancia de a qué factura/constancia corresponde. `account.payment`
  ya trae `mail.thread` de fábrica en Odoo stock, no hizo falta añadir nada para esto.
- **Verificado end-to-end contra una factura real** en `construtec_test` (2026-08-18): se convirtió
  y posteó el `construtec.sat.document` real ya vinculado a la constancia `1771521747491`
  (factura de Q50,400.00, retención de Q810.00 según el PDF real), se llamó
  `action_aplicar_retencion_contable()`, y el resultado fue exacto: diario `RETIVA` creado con
  `payment_account_id=110705` en su método de pago, pago `PRETIV/2026/00001` posteado, factura con
  `amount_residual` reducido de `50400.0` a `49590.0` (exactamente `-810`, matemáticamente
  correcto) y `payment_state` pasó a `'partial'` (correcto - falta el cobro real de los 49,590
  restantes), asiento del pago con `Debe 110705 IVA Retenido a Favor 810.00` /
  `Haber 110201 Clientes 810.00` con la línea de Clientes `reconciled=True`. Una segunda llamada
  sobre la misma línea correctamente no hizo nada (`False`, ya tenía `payment_id`).

**Aplicación automática en ambos órdenes posibles** (pregunta real del usuario: "¿y si la
factura se convierte DESPUÉS de que ya existe la retención?") — el botón/acción masiva de arriba
sigue existiendo para revisión manual o para reintentar un caso que falló, pero desde
2026-08-18 la conciliación se intenta sola en los dos momentos donde pasa a ser posible, sin
esperar a que alguien la dispare a mano:

- **Retención importada primero, factura posteada después**: `AccountMove.action_post()`
  (`models/account_move.py`) se sobrescribe para, tras postear, buscar líneas de
  `construtec.sat.retention.line` con `sat_document_id` apuntando a los moves recién posteados
  (solo `direction='emitida'`, filtradas por `payment_id=False`) e intentar aplicarlas. Verificado
  real: convertir un `construtec.sat.document` con una constancia ya vinculada de antes, dejarlo
  en borrador, y al llamar `action_post()` el pago se generó solo (`PRETIV/2026/00002`, monto
  `2278.86`) sin llamar ningún botón.
- **Factura ya posteada, retención importada/vinculada después** (el caso más común, dado el
  rango de 45 días del bot): `ConstructecSatRetentionLine._sat_buscar_documento()` ahora, tras
  resolver `sat_document_id`, llama `_sat_intentar_aplicar_retencion_automatica()` - que solo
  actúa si `move_id` ya existe y está `posted` y todavía no tiene `payment_id`. Verificado real:
  factura ya convertida y posteada de antes, se desvinculó y re-vinculó una línea (simulando que
  la constancia llega después) y el pago se generó solo (`PRETIV/2026/00004`, monto `14933.89`,
  residual de la factura bajó exactamente ese monto).
- Ambos caminos comparten `_sat_intentar_aplicar_retencion_automatica()`, que envuelve
  `action_aplicar_retencion_contable()` en un `try/except` silencioso (solo deja rastro en el log
  del servidor) - un problema ahí (ej. falta la cuenta 110705, factura sin `account_id` en sus
  líneas) nunca debe tumbar ni el posteo de la factura ni la vinculación de la línea, ambos son
  operaciones más importantes que la conciliación automática. Si la aplicación automática falla,
  la línea queda vinculada pero sin `payment_id` - visible en la vista para aplicarla a mano
  después con el botón.

**Filtro de compañía, en dos capas distintas** (pregunta real del usuario: "¿solo se traen las
retenciones de esta compañía?"):

1. **Al importar** (`create_from_pdf`): mismo criterio que `_sat_nits_permitidos()` en
   `sat_document.py` - si `res.company.vat` está configurado y el "NIT del contribuyente" del PDF
   (quien recibió la retención) no coincide, la constancia se rechaza sin crear nada
   (`state='nit_no_permitido'`, igual convención de estado que `create_from_dte`). Pensado para
   cuando el bot algún día corra contra varios NITs (ver memoria `sat_bot_multitenant_vision`) y
   el outbox pueda traer mezcladas constancias de más de una cuenta SAT. Verificado con un PDF
   simulado (mock de `_parse_constancia_pdf`) con NIT `999999999` contra una compañía con NIT
   `120360268`: rechazado, `search_count` en 0.
2. **Al vincular** (`_sat_buscar_documento`): el `search` de `construtec.sat.document` ahora
   exige `company_id = self.retention_id.company_id.id` - resguardo complementario y distinto al
   de arriba, para una instalación multi-compañía real dentro del mismo Odoo (evita que una
   constancia empareje por error el documento SAT de OTRA compañía que casualmente comparta
   serie+número).
- `run_sat_upload_retenciones_to_odoo.py` actualizado para el nuevo estado: un PDF con
  `nit_no_permitido` se mueve a `data/retenciones_rechazados/` (no se borra, no se reintenta
  indefinidamente), mismo patrón que `data/rechazados/` en el script de subida de XML de facturas.

## Constancias de Retención de ISR Emitidas (retenciones a proveedores, no a Construtec)

Un tercer modelo de constancia, deliberadamente **distinto** de `construtec.sat.retention`
(Recibidas) de arriba - pantalla distinta de Agencia Virtual (Servicios Tributarios >
**Retenciones Web** > "Consulta constancias de retención", no "Constancias de Retenciones y
Exenciones"), y dirección contable invertida: aquí Construtec es el **agente retenedor**
(quien retiene al pagarle a un proveedor sin NIT registrado como agente/contribuyente
especial), no quien recibe la retención en una venta propia.

- **Por qué un modelo nuevo y no reutilizar `construtec.sat.retention`**: la estructura del PDF
  (formulario **SAT-1911**, no SAT-2229), la dirección de vinculación (`direction='recibida'`
  contra `construtec.sat.document`, no `'emitida'`), y sobre todo el mecanismo contable son
  distintos - `construtec.sat.retention` crea un `account.payment` conciliado contra la línea
  por cobrar de una factura de VENTA ya posteada (Construtec cobra menos porque el cliente ya
  retuvo). Aquí, en cambio, Construtec le debe pagar MENOS a un proveedor - el efecto correcto
  es una línea adicional en la misma factura de COMPRA, no un pago aparte. Forzar el mismo
  modelo/mecanismo para ambos casos habría significado un montón de campos/lógica
  condicionales por dirección, en vez de dos modelos simples cada uno con su propia semántica.
- **Por qué no se reutiliza el mecanismo de Factura Especial (`_sat_get_retencion_taxes_fesp`,
  un `account.tax` de tasa fija)**: la tarifa de retención VARÍA por régimen - confirmado
  contra 2 PDF reales (`RÉGIMEN OPCIONAL SIMPLIFICADO SOBRE INGRESOS...` = 5%,
  `RENTAS DE CAPITAL INMOBILIARIO` = 10%) - así que no hay una tasa única que buscar como
  `account.tax`. En su lugar, `ConstructecSatRetentionEmitidaLine.action_aplicar_retencion_contable()`
  agrega una línea **negativa directa** (`account.move.line`, no un tax computado) a
  `move.invoice_line_ids` con `account_id` = la cuenta de pasivo `210203` "ISR Retenido por
  Pagar (a terceros)" (ya existe en el plan de cuentas real, distinta de `110702` "ISR
  Retenido a Favor/Pagos en Exceso" - esa es el activo del caso Recibidas - y de `210209` "ISR
  por Pagar Retenido (FE)" - esa es la de Factura Especial) y `price_unit = -monto_retencion`
  (el monto EXACTO certificado en el PDF, nunca recalculado desde un porcentaje). Si la factura
  ya estaba posteada, se resetea a borrador, se agrega la línea, y se vuelve a postear.
- **Alcance: solo 3 de las 4 categorías de "Retenciones que Declara" de esa pantalla** -
  Opcional Simplificado Sobre Ingresos, Rentas de Capital Inmobiliario, Rentas de Capital
  Mobiliario. La cuarta, **"Facturas Especiales", queda deliberadamente fuera** - confirmado
  por el usuario que esa categoría específica de esa pantalla no ofrece descarga de PDF por
  fila (solo copiar datos a mano), y de todas formas es 100% redundante con lo que ya se
  extrae automáticamente del complemento `RetencionesFacturaEspecial` del propio XML del DTE
  (`_extraer_retencion_fesp`, ver más arriba) - no hay necesidad real de construir un segundo
  camino para el mismo dato.
- **`construtec.sat.retention.emitida`** (header) + **`.line`** (un concepto retenido por
  fila) - `numero_constancia` único, `serie`/`numero_factura` a nivel de HEADER (confirmado
  contra 2 PDF reales: esta constancia SIEMPRE trae exactamente 1 factura, a diferencia de
  SAT-2229/Recibidas que puede cubrir varias en una sola constancia - no existe aquí el caso
  multi-factura de aquel otro formulario), `regimen`/`concepto`/`monto_renta_imponible`/
  `monto_retencion` a nivel de LÍNEA. `sat_document_id` se resuelve automáticamente por
  Serie+Número de factura contra `construtec.sat.document` filtrado `direction='recibida'`
  (invertido respecto a Recibidas, que filtra `'emitida'`) - mismo patrón de
  `_sat_buscar_documento()`/botón "Vincular Factura" (fills-blanks-only) que el modelo
  original. Filtro de compañía en `create_from_pdf()`: compara `nit_agente_retenedor` (no
  `nit_contribuyente` como en Recibidas) contra `self.env.company.vat` - roles invertidos,
  mismo criterio de "no importar lo que no es de esta compañía".
- **Aplicación automática en ambos órdenes posibles**, mismo patrón que Recibidas: si la
  vinculación ocurre y la factura ya está posteada, se intenta aplicar de una vez
  (`_sat_intentar_aplicar_retenciones_automatica()`, envuelto en `try/except` silencioso - un
  fallo aquí nunca debe tumbar la vinculación en sí). Botón/acción masiva
  "Aplicar Retención a Factura(s)" para el caso manual o de reintento. Idempotente por línea
  vía `move_line_id` (una vez seteado, nunca se vuelve a aplicar esa línea).
- **PDF parsing** (`sat_retention_emitida_import.py::_parse_constancia_emitida_pdf`) reutiliza
  `_fix_pdf_accents()`/`_fix_mangled_accents()` de los otros dos parsers de este módulo (misma
  corrupción `�`/U+FFFD de pdfminer.six). Un solo regex genérico cubre las 3 categorías (los 2
  PDF reales de muestra son idénticos en estructura, solo cambia el texto del régimen/montos) -
  ancla el par Serie/Número de factura y el bloque régimen/concepto/montos EN UN SOLO regex
  (no en dos búsquedas separadas): un primer intento con regex separados emparejaba por error
  la MISMA corrida de dígitos de `numero_constancia` (aparece antes en el texto, con la misma
  forma de 4-15 dígitos) en vez del `numero_factura` real - bug encontrado y corregido antes
  de escribir cualquier código, probando en vivo contra los 2 PDF reales. Si el layout no
  calza (un caso todavía no visto), se marca `requiere_revision_manual=True` en vez de adivinar
  - mismo criterio del resto de este módulo.
- **Verificado end-to-end vía `odoo-bin shell` contra `construtec_test`**: ambos PDF reales
  parseados con los 7 campos exactos esperados (`numero_constancia`, NIT/nombre retenido,
  fecha, serie/número, régimen/concepto/montos, NIT/nombre agente); reimportar el mismo PDF
  devuelve `skipped_duplicate`; vinculación automática contra un `construtec.sat.document`
  sintético + `account.move` posteado; aplicación contable con la cuenta `210203` creada a
  propósito para la prueba (no existe en `construtec_test` por defecto, solo en producción):
  nueva línea `account.move.line` con `account_id=210203`, `credit=935.48`, `amount_residual`
  de la factura correctamente reducido en exactamente ese monto (`18709.63 → 17774.15`), y una
  segunda llamada manual/automática confirmada idempotente (no duplica la línea).
- **`action_revertir_vinculacion()`** (botón "Revertir Vinculación", visible solo cuando
  `state == 'vinculada'`) - pedido explícito del usuario: sin esto, una constancia vinculada
  al documento SAT equivocado (ej. una colisión real de Serie+Número entre dos proveedores
  distintos - `_sat_buscar_documento()` ya filtra por compañía, pero no distingue dos facturas
  de la MISMA compañía que compartan por coincidencia esa Serie+Número) no tenía forma de
  "empezar de nuevo": `action_vincular_factura()` es fills-blanks-only, nunca vuelve a actuar
  sobre una constancia que ya tiene `sat_document_id`. Si la retención ya se había aplicado
  contablemente (línea con `move_line_id` seteado), primero DESHACE esa línea en la factura del
  proveedor - mismo patrón borrador→editar→re-postear que `action_aplicar_retencion_contable()`,
  pero al revés (quita la línea en vez de agregarla) - nunca deja una línea contable huérfana
  apuntando a un documento ya no vinculado. Si la línea no se puede tocar (ej. conciliación real
  encima que Odoo no deja deshacer con un simple `unlink()`), se detiene con `UserError`
  explícito en vez de dejar el dato a medias. Confirma con el usuario antes de ejecutar
  (`confirm=` en el botón, dado que modifica una factura ya posteada). Verificado vía
  `odoo-bin shell`: vincular → aplicación automática (residual `18709.63 → 17774.15`) → revertir
  → residual exactamente de vuelta a `18709.63`, línea contable eliminada, factura de vuelta a
  su única línea original, `state` de vuelta a `pendiente`.
- **Bot (Selenium) construido y VERIFICADO END-TO-END -
  `C:\Users\Alex\Documents\n8n\sat-bot\run_sat_download_retenciones_isr_emitidas.py`.**
  Corrida real completa contra producción (2026-09-05, sin filtros, rango de 45 días,
  las 3 categorías): **6 constancias reales encontradas y descargadas sin ningún error**
  (5 en Opcional Simplificado, 1 en Rentas de Capital Inmobiliario, 0 en Rentas de Capital
  Mobiliario) - incluyendo las 2 constancias ya conocidas de sesiones anteriores
  (`1787178826546.pdf`, `1788278827554.pdf`), confirmadas **byte-a-byte idénticas** a los PDF
  originales ya usados para escribir el parser. El DOM real de esta pantalla se había
  inspeccionado en vivo antes (vía Claude en Chrome, NIT 120360268), confirmando:
  - Ruta de menú real: Servicios Tributarios > **Retenciones Web** > "Consulta constancias de
    retención" (no "Constancias de Retenciones y Exenciones", esa es la pantalla hermana de
    Recibidas). La pantalla vive en un iframe cuyo `src` real es
    `https://svc.c.sat.gob.gt/reteniva/pages/priv/consulta.jsf` (mismo dominio/app "reteniva"
    que la pantalla de Recibidas).
  - El primer campo, "Retenciones que declara:" (`formContent:modoServe_input`, value="1" IVA /
    "2" ISR), dispara un round-trip AJAX real que **cambia los ids** de los 2 campos
    siguientes: en modo IVA son `itRegimen_input`/`itDesc_input`, en modo ISR son
    `byRetenReg_input`/`itDescT_input` - el script siempre selecciona ISR primero y solo usa
    los ids de ese modo de ahí en adelante.
  - `byRetenReg_input` (la "Retenciones que Declara" real, en modo ISR) confirmó las 4
    categorías exactas: value="1" Opcional Simplificado Sobre Ingresos, "2" Rentas de Capital
    Inmobiliario, "3" Rentas de Capital Mobiliario, "4" Facturas Especiales - el script solo
    itera 1-3, omitiendo la 4 a propósito (ver más arriba, redundante con el complemento FESP
    del XML).
  - `formContent:itPer_input`/`itAl_input` (Período del/Al) **NO son readonly aquí** -
    diferencia real respecto a `itDel_input`/`itAl_input` en la pantalla de Recibidas (esos sí
    lo son, y obligan a manejar el widget de calendario con `changeMonth`/`changeYear`, ver más
    abajo) - `send_keys()` directo funciona sin tocar el datepicker, confirmado en vivo.
  - La tabla de resultados es `formContent:tblConstancias` (no `tblRetenedor`), con el mismo
    patrón de paginación PrimeFaces (`a.ui-paginator-next`, deshabilitado con
    `ui-state-disabled` en la última página) ya usado en el otro bot.
  - **Hallazgo de seguridad real, no anticipado**: cada fila trae DOS botones en "Opciones" -
    `formContent:tblConstancias:{n}:linkDescargar` (PDF, lo único que el script toca) Y
    `formContent:tblConstancias:{n}:linkAnular` (un ícono rojo "-" que **anula la constancia
    ante la SAT** - acción real e irreversible, ya que aquí Construtec es quien EMITIÓ la
    constancia). Todo selector del script ancla explícitamente en `linkDescargar` - nunca un
    selector genérico de "primer link de la fila" que pudiera calzar por error con
    `linkAnular`.
  - **El 503 visto durante la inspección inicial fue una falsa alarma**: era del listado de
    requests de Claude en Chrome (automatización CDP), no un bloqueo real del portal - los
    clics de esa misma sesión sí habían descargado los PDF con éxito (confirmados después en
    la carpeta de Descargas de Windows, con timestamps que coinciden exactamente con esos
    clics). `_click_descargar_con_reintento()` se conserva de todas formas como resguardo
    general ante cualquier error transitorio real del servidor.
  - **3 bugs reales encontrados y corregidos en la primera corrida contra Selenium** (la
    inspección visual por sí sola no los reveló):
    1. Cambiar de categoría (`byRetenReg_input`) **sí dispara un round-trip AJAX real** (algo
       que la inspección original solo había confirmado para `modoServe`) - sin esperar a que
       asentara, tocar los campos de fecha justo después fallaba con
       `StaleElementReferenceException`. Corregido esperando a que el propio select confirme
       el nuevo valor antes de continuar (se salta la espera si el valor pedido ya es el
       actual, ahí el navegador no dispara `change`).
    2. El conteo de filas devolvía 0 aun con una fila real presente en la página - el bug
       real: `formContent:tblConstancias` es el `id` del `<div>` contenedor de PrimeFaces, no
       del propio `<table>`, así que un XPath anclado en `table[@id=...]` nunca calzaba con
       nada. Corregido usando `*[@id=...]` (cualquier tag) más un filtro a filas que traigan
       `linkDescargar`/`linkAnular`.
    3. El PDF sí se descargaba, pero aterrizaba en la carpeta de Descargas de Windows por
       defecto en vez de `RETENCIONES_EMITIDAS_DOWNLOAD_DIR`, pese a tener
       `download.default_directory` configurado igual que el bot hermano (que sí respeta esa
       carpeta) - sospecha: Chrome puede enrutar distinto una descarga iniciada desde un
       iframe **cross-origin** (`farm3.sat.gob.gt` incrustando `svc.c.sat.gob.gt`). Corregido
       navegando **directo** a la URL real del servicio tras el login (confirmado que hereda
       la misma sesión/cookie sin pedir credenciales de nuevo), sin pasar por el iframe en
       absoluto - `open_retenciones_web_menu()` se conserva solo como respaldo.
  - Variables de entorno: `RETENCIONES_EMITIDAS_DOWNLOAD_DIR`,
    `RETENCIONES_EMITIDAS_FECHA_DESDE`/`_HASTA` (default hoy-45 días, mismo valor que la
    pantalla hermana pero **sin backfill real medido específicamente para esta pantalla** que
    lo confirme - ajustar con datos reales si una corrida muestra constancias fuera de esa
    ventana), `RETENCIONES_EMITIDAS_NIT_RETENIDO`, `RETENCIONES_EMITIDAS_NUMERO_CONSTANCIA`,
    `RETENCIONES_EMITIDAS_SOLO_DIAGNOSTICO=1`.
  - Falta: el script de subida (`run_sat_upload_retenciones_isr_emitidas_to_odoo.py`, mismo
    patrón que `run_sat_upload_retenciones_to_odoo.py` pero llamando
    `construtec.sat.retention.emitida.create_from_pdf`) y el workflow de n8n que encadena
    ambos - no construidos todavía.
  - Pendiente también, explícitamente diferido por el usuario: un campo indicador en
    `res.company` de si la compañía es agente retenedor de IVA (no solo ISR), para poder
    repetir este mismo flujo con la otra opción de "Retenciones que declara" en esa misma
    pantalla ("Eso lo vamos a ver después").

### Facturas Especiales (categoría 4 de "Retenciones que Declara") - sin PDF, se integra a los campos FESP ya existentes

Pedido explícito del usuario tras confirmar que esta categoría específica de "Retenciones
Web" no ofrece descarga de PDF por fila ("sí necesito que esos datos se suban a Odoo... esa
retención se va a amarrar hacia una factura especial... que se integre a lo que en Odoo
existe") - **deliberadamente NO se modela como una constancia nueva** (a diferencia de las
otras 3 categorías, manejadas por `construtec.sat.retention.emitida`).

- **Hallazgo real, inspección en vivo (2026-09-05)**: la tabla de "Facturas Especiales" ni
  siquiera trae columna "Constancia" (confirmado: esa categoría tiene MENOS `<td>` por fila
  que las otras 3, no es que la celda venga vacía - la columna entera no existe). Tiene
  sentido: una retención de Factura Especial no es una constancia separada emitida por la
  SAT - es un dato que la ley fija siempre igual (5% ISR / 100% IVA) dentro del propio DTE, ya
  extraído automáticamente del complemento `RetencionesFacturaEspecial` del XML (ver
  `_extraer_retencion_fesp`/`monto_retencion_isr_fesp` más arriba en este archivo). La única
  clave real de esta tabla es **"Número de Autorización"** - el mismo UUID que ya es
  `construtec.sat.document.numero_autorizacion`.
- **`construtec.sat.document.registrar_retencion_isr_facturas_especiales_web(numero_autorizacion,
  monto_retencion, nit_retenido=None, serie=None, numero_factura=None)`** (`@api.model`,
  `sat_document.py`) es el punto de entrada: busca el documento por `numero_autorizacion` y,
  si es una FESP (`tipo_dte in TIPOS_DTE_FACTURA_ESPECIAL`), rellena `monto_retencion_isr_fesp`
  **solo si estaba en cero** (fills-blanks-only, mismo criterio del resto del módulo) - si ya
  tenía un valor y coincide, no hace nada; si ya tenía un valor y NO coincide, se registra el
  desacuerdo en `construtec.sat.import.log` para revisión manual, nunca se sobreescribe
  adivinando cuál de las dos fuentes (XML vs. Retenciones Web) es la correcta.
  - **Respaldo por Serie + Número de Factura** (pedido explícito del usuario, "para poder
    identificar qué documento SAT va a retener"): si `numero_autorizacion` no encuentra nada,
    se busca de nuevo por `serie` + `numero_documento` + `tipo_dte in TIPOS_DTE_FACTURA_ESPECIAL`
    - mismo criterio de "Serie + Número de Factura" que ya usa
    `construtec.sat.retention.emitida.line._sat_buscar_documento()` para las otras 3 categorías.
    Verificado vía `odoo-bin shell`: un documento con un `numero_autorizacion` que no coincide
    con el que trae la fila de Retenciones Web sí se encuentra y se rellena correctamente por
    este respaldo.
  - Si NINGUNO de los dos (ni `numero_autorizacion` ni Serie+Número) encuentra nada (estado
    `no_encontrado` en `construtec.sat.import.log`), el mensaje del log ahora incluye
    `Serie/Número/NIT` en texto plano - para que una persona pueda identificar a simple vista
    de qué factura se trata sin tener que buscar el UUID opaco de `numero_autorizacion`.
  - Si el documento ya está `convertido_factura` y posteado, intenta
    `action_aplicar_retenciones_fesp()` de una vez (ya idempotente, solo agrega impuestos que
    falten). Verificado vía `odoo-bin shell`: los 5 casos originales (no encontrado, rellena,
    ya coincide, no coincide - no sobreescribe, documento que no es FESP) más los 2 casos
    nuevos (respaldo por Serie+Número, mensaje de no encontrado enriquecido) se comportan
    exactamente como se diseñó.
- **Bot**: `run_sat_download_retenciones_isr_emitidas.py` gana
  `escanear_y_registrar_facturas_especiales()` - a diferencia de las otras 3 categorías, no
  descarga nada: escanea la tabla (paginada, mismo patrón PrimeFaces), lee también NIT/Serie/
  Número de Factura de cada fila (no solo Número de Autorización/Retención), y llama por
  **XML-RPC directo** a `registrar_retencion_isr_facturas_especiales_web()` por cada fila
  (`OdooDocumentClient`, mismo patrón que `OdooClient` en `run_sat_upload_retenciones_to_odoo.py`
  - mismas credenciales `apiodoo`/`ODOO_URL`/`ODOO_DB`/`ODOO_USER` de `sat-bot/.env`), en vez
  del ciclo descarga-a-carpeta-luego-script-de-subida usado para las otras 3.
- **VERIFICADO END-TO-END CONTRA ODOO REAL (2026-09-05)**, ya con el módulo actualizado en
  Odoo.sh: backfill completo desde 01/01/2025 hasta hoy - las 3 categorías con PDF no traen
  nada más antiguo que lo ya conocido (6 constancias en total, todas ya subidas), y Facturas
  Especiales encontró 24 filas reales, **22 registradas/confirmadas** contra su documento SAT
  correspondiente, 2 con estado `no_encontrado` (esas 2 facturas específicas todavía no tienen
  su XML importado en Odoo - comportamiento esperado, quedan en el log con Serie/NIT/Número
  para poder identificarlas y reconciliarlas después). Confirmado por separado que reintentar
  con los mismos PDF ya subidos correctamente los detecta como `skipped_duplicate` (0
  duplicados creados).
- **Rango de fechas por defecto no tiene sentido para esta categoría específicamente** -
  aunque las 3 categorías con PDF sí respetan una ventana relativamente angosta (nada más
  antiguo que ~45 días encontrado ni buscando desde 2025), Facturas Especiales se puede
  reconciliar en cualquier momento (no depende de un plazo de declaración jurada como las
  constancias reales) - si se necesita un backfill amplio, pasar `RETENCIONES_EMITIDAS_FECHA_DESDE`
  explícito con un rango más amplio (ej. `01/01/2025`).

## Multi-compañía (`security/sat_multicompany_rules.xml`) - varios NITs en la MISMA base de Odoo

Hasta ahora este módulo solo lo usaba Construtec (una sola compañía en la base de datos), así
que ninguna búsqueda estaba realmente restringida por compañía a nivel de `ir.rule` - varios
métodos (`create_from_dte`, `registrar_retencion_isr_facturas_especiales_web`, etc.) ya
comparaban `self.env.company.vat` contra el NIT del documento antes de **crear** algo, pero eso
no protegía las **búsquedas** de duplicados/vinculación en sí. Al agregar un segundo cliente/NIT
dentro de la MISMA base (en vez de una base de Odoo separada - ver `envs/README.md` en
`n8n/sat-bot` para esa otra opción, la recomendada cuando es posible), esto se volvió un riesgo
real: sin ninguna barrera a nivel de motor, un usuario de integración del cliente nuevo podría,
en teoría, cruzar retenciones contra documentos de Construtec si alguna vez coincidiera
Serie+Número entre dos proveedores de compañías distintas (Serie+Número solo es único dentro
del propio esquema de numeración de cada proveedor, a diferencia de `numero_autorizacion`, que
es un UUID de la SAT globalmente único).

- **`security/sat_multicompany_rules.xml`** agrega una `ir.rule` **global** (sin `groups`, para
  que aplique siempre sin depender de qué grupo tenga el usuario - mismo patrón que usa el
  propio Odoo para sus modelos multi-compañía, ej. `account.move`) por cada modelo de este
  módulo que tiene `company_id` propio (`construtec.sat.document`, `construtec.sat.retention`,
  `construtec.sat.retention.emitida`, `construtec.sat.product.catalog`,
  `construtec.sat.categorization.rule`) o que lo hereda de su encabezado vía relación
  (`construtec.sat.document.line`, `construtec.sat.retention.line`,
  `construtec.sat.retention.emitida.line`) - `domain_force: [('company_id', 'in', company_ids)]`
  (o el equivalente `('<parent>_id.company_id', 'in', company_ids)` para las líneas).
  `construtec.sat.import.log` ganó un campo `company_id` propio (antes no lo tenía, ya que solo
  es una bitácora de auditoría) específicamente para poder aplicarle la misma regla - sin
  cambios en los `Log.create()` existentes, el `default=lambda self: self.env.company.id` del
  campo lo resuelve solo.
- **Esto NO afecta al superusuario ni a llamadas con `sudo()`** (las reglas de `ir.rule` nunca
  aplican ahí) - que es exactamente donde ya vivían las validaciones explícitas de NIT
  (`_sat_nits_permitidos()`, etc.), así que ambas capas de protección siguen complementándose,
  no se duplican ni se reemplazan entre sí.
- El respaldo por Serie+Número de `registrar_retencion_isr_facturas_especiales_web()` (ver
  arriba) además agrega el filtro `company_id` **explícito** en su propio dominio de búsqueda -
  redundante con la `ir.rule` para una llamada normal, pero es la única protección real para una
  llamada `sudo()` (donde la regla no aplicaría) contra esa colisión específica.
- **Verificado real vía `odoo-bin shell`**: se creó una "Empresa B Prueba" (compañía nueva,
  NIT distinto) con un documento que comparte a propósito la misma Serie+Número que uno de
  Construtec (colisión simulada), y un usuario restringido con acceso únicamente a esa Empresa
  B. Confirmado: (1) el respaldo Serie+Número de Facturas Especiales, llamado como ese usuario,
  encuentra ÚNICAMENTE el documento de Empresa B pese a la colisión; (2) un `search()` plano
  como ese usuario nunca devuelve el documento de Construtec, aunque se busque explícitamente
  por su `numero_autorizacion`.
- **Qué falta para dar de alta un cliente nuevo en la MISMA base de Odoo** (código ya no
  requerido, esto es 100% configuración): crear su `res.company` (con su propio `vat`/NIT),
  crear un usuario de integración cuya compañía por defecto/permitida sea ÚNICAMENTE esa
  compañía nueva (nunca Construtec), generar su API key, y armar su `.env` en
  `n8n/sat-bot/envs/nit_<NIT>.env` apuntando `ODOO_URL`/`ODOO_DB`/`ODOO_USER`/`apiodoo` a esa
  base y usuario (ver `envs/README.md`) - las reglas de este archivo ya garantizan que ese
  usuario nunca vea ni cruce datos de Construtec.

### `numero_autorizacion` único POR COMPAÑÍA, no globalmente (2026-09-12)

Bug real encontrado al cargar el primer backfill de MYR (Q1 2026, ~100 documentos):
**24 fallaron con un error crudo de PostgreSQL**
(`psycopg2.errors.UniqueViolation: ... construtec_sat_document_numero_autorizacion_uniq`),
no un `skipped_duplicate` limpio. Causa confirmada contra producción real (3 casos
verificados vía `search_read`): Construtec y MYR **se facturan entre sí** - la misma
factura (mismo `numero_autorizacion`, el UUID que certifica la SAT) es simultáneamente
`emitida` para quien la vende y `recibida` para quien la compra, y **cada compañía
necesita su PROPIO registro** de esa misma transacción (es su propio libro contable, no
un duplicado). La restricción original, `unique(numero_autorizacion)` (sin
`company_id`), asumía una sola compañía usando este módulo - correcta hasta que una
segunda compañía relacionada empezó a sincronizar sus propios documentos en la MISMA
base.

Por qué esto no se detectó como "ya existe" antes de llegar a la base de datos: el
chequeo de duplicados en `create_from_dte()` (`self.search([('numero_autorizacion', '=',
...)])`, línea ~291) SÍ funciona bien - pero corre bajo el contexto/`ir.rule` de quien
llama (`allowed_company_ids` forzado a la compañía de MYR, ver sección "Multi-compañía"
arriba), así que correctamente NO ve el registro ya existente de Construtec - desde el
punto de vista de MYR, no hay duplicado. El problema era puramente la restricción SQL,
que sí es global e ignora `ir.rule`.

**Fix**: `_numero_autorizacion_uniq` cambió a `unique(numero_autorizacion, company_id)` -
permite un registro por compañía, sigue bloqueando un duplicado real dentro de la MISMA
compañía. Migración segura por construcción (relajar una restricción única de una sola
columna a dos columnas nunca puede romper con datos ya existentes - cualquier fila que ya
cumplía la restricción vieja automáticamente cumple la nueva). Ningún otro `search()` de
`numero_autorizacion` en el módulo necesitó cambios - todos ya corren bajo el `ir.rule`
correcto o (el respaldo de Facturas Especiales) ya filtraban `company_id` explícitamente.

**No se pudo verificar localmente contra `construtec_test`** - correr `odoo-bin` en modo
servidor desde esta sesión de Claude Code no produjo ninguna salida ni tocó `odoo.log`
(ver memoria `odoo-bin-local-verification-broken`, un problema de entorno preexistente,
no de este cambio en particular). Verificado en su lugar por: (1) razonamiento matemático
de que la migración no puede fallar con datos existentes, (2) los 3 casos reales de
colisión confirmados contra producción vía `search_read` antes del cambio, y (3) `grep`
confirmando que es el único lugar del módulo que menciona esa restricción.

**Pendiente tras el próximo deploy a Odoo.sh**: los 24 documentos de MYR que fallaron
siguen intactos en `n8n/sat-bot/data_myr/outbox/` (nunca se borran en un error) - correr
`run_sat_upload_to_odoo.py` de nuevo con `SAT_ENV_FILE` de MYR una vez actualizado el
módulo en producción, deberían subir limpio.

## Revisar retenciones SAT desde la propia factura (2026-09-17)

Pedido explícito del usuario ("un campo en la factura para revisar si tiene retenciones a
aplicar... ver desde factura que retenciones puede tener y lo que ya existe desde las
retenciones que facturas afecta") - hasta ahora, para saber si una factura tenía alguna
retención vinculada había que ir al modelo de la constancia y buscarla ahí; no había forma de
verlo directamente parado en la factura.

- **`account.move.sat_retencion_iva_recibida_ids`/`sat_retencion_isr_emitida_ids`** (One2many a
  `construtec.sat.retention.line`/`.retention.emitida.line`) - para una factura de VENTA
  (out_invoice): las líneas de constancia(s) de Retención de IVA "Recibidas" que un cliente le
  aplicó a Construtec; para una factura de COMPRA (in_invoice): los conceptos de constancia(s) de
  Retención de ISR "Emitidas" que Construtec le aplicó al proveedor.
  - **Diseño real: `compute=`, NO `inverse_name`** - la primera versión de esto declaraba un
    One2many normal con `inverse_name='move_id'` apuntando al `move_id` (related+store) de cada
    línea. Se cambió tras revisar `One2many.__get__` en `odoo/orm/fields_relational.py`: un
    One2many con `inverse_name` fuerza, CADA VEZ que se lee el campo, un
    `records.env[comodel]._recompute_model([inverse_name])` - un recompute de TODOS los registros
    pendientes de ese modelo completo, no solo los de esta factura. Ningún otro lugar de este
    módulo usa ese patrón (todos los demás One2many existentes tienen un `inverse_name` que es un
    Many2one plano, no uno `related`), así que se prefirió evitarlo por completo: ambos campos
    ahora son `compute='_compute_sat_retenciones'`, que hace un `search()` directo por `move_id`
    (con guarda `if move.id else <recordset vacío>` para una factura todavía sin guardar, donde
    `move.id` es un `NewId` y `bool(NewId(...))` es `False` - confirmado en
    `odoo/orm/identifiers.py`). Efecto colateral bueno: al no tener `inverse_name`, Odoo los trata
    como de solo lectura automáticamente (no hace falta declarar `readonly=True` a mano).
  - `move_id` en `construtec.sat.retention.line` ya era un `related='sat_document_id.move_id',
    store=True` desde antes de este cambio (sigue existiendo, lo usa el `search()` de arriba).
    `construtec.sat.retention.emitida.line` **no tenía** un `move_id` propio (solo a nivel de
    encabezado, `retention_id.move_id`) - se le agregó `move_id = fields.Many2one(
    related='retention_id.move_id', store=True)`, mismo patrón que el modelo hermano, para poder
    buscar por él igual que en Recibidas.
  - `sat_retencion_pendiente_count`/`sat_retencion_total_count` comparten el mismo método
    `compute='_compute_sat_retenciones'` (los 4 campos se calculan juntos, un solo `search()` por
    factura) - patrón estándar de Odoo para varios campos que se computan a la vez.
- **`estado_aplicacion`** (Selection `pendiente`/`aplicada`, y también `anulada` en el modelo de
  Recibidas) - computado en AMBOS modelos de línea a partir de si ya existe el asiento contable
  real (`payment_id` en Recibidas, `move_line_id` en Emitidas) - la propia constancia ya tenía un
  `state` de encabezado (`pendiente`/`parcial`/`vinculada` en Recibidas, `pendiente`/`vinculada`
  en Emitidas), pero ese `state` solo refleja si `sat_document_id` se resolvió (la VINCULACIÓN),
  no si el efecto contable ya se aplicó - son dos cosas distintas y ya podían diferir antes de
  este cambio (una línea puede estar vinculada meses antes de aplicarse, o nunca aplicarse si
  algo falla en silencio). `estado_aplicacion` es el que responde la pregunta real que hizo el
  usuario: "¿ya se aplicó esto contablemente, o solo está archivado?"
- **Vista** (`views/account_move_views.xml`): un banner `alert-warning` visible solo cuando
  `sat_retencion_pendiente_count > 0` (mismo patrón que el banner `alert-danger`/`alert-warning`
  ya usado en `sat_document_views.xml` para `anulado`/`etiquetas_no_reconocidas`), y una pestaña
  nueva "Retenciones SAT" en el notebook del formulario de factura (`invisible` por completo si
  no hay ninguna retención vinculada de ningún lado, para no ensuciar una factura común sin
  relación con SAT) con dos listas de solo lectura (`create="false" delete="false"`, sin
  `editable` - la acción real de aplicar/vincular sigue viviendo únicamente en el propio registro
  de la constancia, este es un espacio de **consulta**, no de edición).
- **Columnas aplanadas con campos `related` explícitos, no rutas punteadas en la vista** - mismo
  criterio de diseño que "Detalle de Facturas SAT" (`sat_document.py`): un
  `<field name="retention_id.fecha_emision"/>` directo en el XML no se usa en este módulo. Se
  agregaron `retention_fecha_emision` (ambos modelos de línea) y `retention_agente_retenedor`
  (solo Recibidas, donde tiene sentido mostrar quién retuvo) como campos `related` reales en el
  modelo.
- **`_rec_name = 'numero_constancia'`** agregado a `construtec.sat.retention` y
  `construtec.sat.retention.emitida` - bug preexistente menor, encontrado al construir esta
  vista: ninguno de los dos modelos tenía un campo `name` ni un `_rec_name` explícito, así que
  cualquier Many2one hacia ellos (incluyendo el `retention_id` que ahora se muestra en las listas
  nuevas de la factura, pero también cualquier referencia previa en el resto de la UI) mostraba
  un `display_name` genérico en vez del número real de la constancia. Fix de una sola línea por
  modelo, beneficia a toda la app, no solo a esta vista nueva.
- **Causa raíz REAL del "Test: Failed"/instalación rota en Odoo.sh, confirmada con el traceback
  real (2026-09-18, obtenido corriendo `-u construtec_account_19 --stop-after-init` a mano en la
  Shell de Odoo.sh, ya que `odoo-bin` en modo servidor sigue completamente roto en el entorno local
  de esta sesión - ver `odoo-bin-local-verification-broken`, `ExitCode: -1`, cero bytes de salida)**:
  ```
  odoo.tools.convert.ParseError: while parsing .../account_move_views.xml:3
  Error while validating view near: ...
  The "editable" attribute of list views must be "top" or "bottom", received false
  ```
  Las dos listas embebidas (`sat_retencion_iva_recibida_ids`/`sat_retencion_isr_emitida_ids`) tenían
  `editable="false"` - a diferencia de `create`/`delete` (que sí aceptan "true"/"false" como booleanos
  flexibles), Odoo 19 valida `editable` estrictamente contra los dos únicos valores reales que tiene
  sentido ("top"/"bottom", la posición de la fila editable) y **rechaza cualquier otro valor con un
  `ParseError` real al cargar la vista** - no es un atributo booleano de "activar/desactivar". Fix:
  simplemente se quitó el atributo por completo (omitirlo ya significa "no editable", que era la
  intención desde el principio). Este error rompía la carga de la vista en CUALQUIER intento de
  `-u`/instalación real contra una base con datos de verdad - explica los 3 "Test: Failed" seguidos
  en Odoo.sh (`096551f`, `ecd4be6`, `fbf49e7`) sin necesidad de invocar nada más exótico.
  - **El rediseño del `One2many` (`compute=` en vez de `inverse_name` related+store, ver la nota de
    diseño arriba) NO era la causa raíz** - se confirmó con un experimento real: revertir todo a
    `3f999f6` (Success), reintroducir solo los `.py` (dio "Warning", no "Failed" - la vista rota
    todavía no estaba en juego), y reintroducir también la vista con el `editable="false"` (volvió
    a fallar - de hecho el build de Odoo.sh en sí reportó "Success" para ese commit exacto, un caso
    real de falso positivo del CI: la actualización de MÓDULO contra los DATOS REALES de producción,
    corrida a mano en Shell, sí lo detectó y el build automático de Odoo.sh no). El rediseño del
    `One2many` sigue siendo una mejora real (evita el recompute-todo-el-modelo documentado en
    `odoo/orm/fields_relational.py::One2many.__get__`) y se queda, pero por sí solo nunca iba a
    arreglar esto.
  - **Lección para el futuro**: cuando un build de Odoo.sh reporte "Success" pero el módulo no
    parezca haberse actualizado de verdad en producción (campos nuevos existen vía API pero la vista
    no aparece en la UI), verificar el `arch_db` real del `ir.ui.view` en cuestión vía XML-RPC antes
    de asumir que es solo caché del navegador - y si no coincide con lo esperado, correr el `-u` a
    mano en la Shell de Odoo.sh (no confiar únicamente en el estado "Success" del build automático)
    para obtener el traceback real, que es mucho más confiable que el status de build o el log de
    producción de la rama.

## Saldo pendiente de la factura, trasladado al Documento SAT (2026-09-28)

Pedido explícito del usuario: Community (Solicitud de Pago tipo Pago Directo, ver
`construtec_account_payment_order_19`/`construtec_sat_catalog_sync_19` en Odoo19C) necesita
sincronizar el saldo pendiente y estado de pago de una factura real - el usuario pidió
específicamente que ese dato "se traslade" al Documento SAT (`construtec.sat.document`), no que
el mecanismo de sync lea `account.move` directo, aunque el dato en sí ya vivía ahí de forma
nativa (`amount_residual`/`payment_state`).

- **`move_amount_residual`/`move_payment_state`** (nuevos, `models/sat_document.py`) - campos
  `related` a `move_id.amount_residual`/`move_id.payment_state`, `store=True` (sin ningún
  cálculo propio - Odoo ya lo mantiene actualizado de forma nativa). Visibles en el formulario
  del Documento SAT (`views/sat_document_views.xml`, junto a `monto_total`/`monto_iva`,
  `invisible="state != 'convertido_factura'"` - solo aplica una vez que el documento ya generó
  una factura real).
- **Consumidor**: `construtec_sat_catalog_sync_19.tools.enterprise_sync_api.fetch_vendor_invoices()`
  (Community) ahora lee estos dos campos (y `numero_autorizacion`/`nombre_emisor`/`nit_contacto`/
  `monto_total`) en un solo `search_read` sobre `construtec.sat.document` - antes eran tres
  llamadas (`account.move` + `res.partner` + `construtec.sat.document`); ahora son dos (el
  Documento SAT trae casi todo resuelto en un solo lugar, salvo `currency_id`/
  `payment_order_id`, que se siguen leyendo de `account.move` directo - no se duplicaron en el
  Documento SAT porque no eran parte de este pedido). Ver el CLAUDE.md de
  `construtec_account_payment_order_19` (Odoo19C) para el diseño completo del consumidor
  (`construtec.sat.invoice.mirror`, la vinculación de una Solicitud de Pago a la factura real,
  y el candado contra pedir el pago de una factura ya pagada o ya comprometida en otra Orden).

## Documentos SAT Pendientes reclamados por una Solicitud de Pago (Community) - conversión al Aprobar (2026-09-29)

Extensión del punto anterior: un Documento SAT todavía `state='pendiente'` (sin `account.move`
propio) también puede recibir una Solicitud de Pago desde Community - el Contador lo convierte a
factura real recién al Aprobarla, nunca automático. Ver el CLAUDE.md de
`construtec_account_payment_order_19` (Odoo19C), sección "Documentos SAT Pendientes en Pago
Directo", para el diseño completo y el razonamiento de negocio (decisión explícita del usuario:
"El Contador la convierte al Aprobar").

- **`construtec.sat.document.payment_order_id`** (nuevo, Many2one a `account.payment.order`) - el
  candado mientras el documento sigue pendiente (equivalente al `payment_order_id` que
  `construtec_account_payment_order_19` ya agrega a `account.move`, pero aquí porque todavía no
  hay ningún `account.move` real). `write()` gana un guard
  (`_check_payment_order_disponible_pendiente()`) que bloquea si otra Orden viva ya lo reclamó.
- **Nueva dependencia**: `construtec_account_payment_order_19` (sin circularidad - ese módulo no
  depende de este).
- **`models/account_payment_order_sat_document.py`** (archivo nuevo, `_inherit =
  'account.payment.order'`) - toda la lógica que necesita conocer `construtec.sat.document` vive
  aquí, nunca en el archivo COMPARTIDO de `construtec_account_payment_order_19` (ese módulo
  también se instala en Community, donde este modelo no existe - una referencia directa ahí
  tronaría al cargar). El archivo compartido solo gana un hook genérico en `create()`
  (`_resolve_sat_document_pendiente_ids`, invocado vía `hasattr()`).
  - `_resolve_sat_document_pendiente_ids()`: reclama los documentos (el `write()` de arriba ya
    valida).
  - `action_approve()` (override): tras `super()`, por cada Orden `pago_directo` busca sus
    documentos pendientes reclamados y llama `action_convertir_a_factura()` (ya existente,
    verificado, crea el `account.move` en **borrador** - nunca lo postea solo) sobre cada uno,
    enlazando el `move` resultante a la Orden.

Verificado con `odoo-bin shell` (`construtec_test`): `create()` con `sat_document_pendiente_ids`
reclama el documento sin convertirlo; una segunda Orden intentando el mismo documento pendiente
queda bloqueada nombrando a la primera; `action_approve()` convierte el documento
(`state='convertido_factura'`) y vincula el `move` resultante a la Orden.

**Corrección posterior (2026-09-29)**: `_resolve_sat_document_pendiente_ids()` se renombró a
`_resolve_sat_document_ids()` y ahora resuelve TODOS los ids recibidos en una sola llamada
(ya `convertido_factura` o todavía `pendiente`, filtrando por el estado real de cada documento en
ese momento) - Community pasó a mandar un solo `sat_document_ids` (nunca separa por estado, ver
CLAUDE.md de `construtec_account_payment_order_19`, "Community nunca vuelve a conocer ningún id
de account.move"). `action_approve()` no cambió. Verificado: un `create()` mezclando un documento
pendiente y uno ya convertido en la MISMA lista resuelve ambos correctamente sin cruzarse.

## Bug real de producción: `fetch_partners()` (Community) no sincronizaba NINGÚN contacto (2026-09-29)

Reportado por el usuario: tras el cambio de "Un contacto es 'Proveedor' solo con al menos un
Documento SAT de compra" (`construtec_account_payment_order_19`, mismo día), la sincronización de
Contactos dejó de traer absolutamente NINGÚN contacto - ni siquiera los que ya calificaban por
`customer_rank > 0` (que antes sí llegaban).

**Causa real**: `fetch_partners()` (Community) empezó a consultar `construtec.sat.document` en
Enterprise usando las credenciales `payment_order_sync_*` - el usuario de integración detrás de
esas credenciales (`group_payment_order_sync_integration`) está deliberadamente restringido a
SOLO `account.payment.order` (create-only) y `hr.employee` (read-only) - ver "Provisioning the
integration user" en el CLAUDE.md de `construtec_account_payment_order_19`. `construtec.sat.
document` solo concede acceso a `account.group_account_invoice` (`security/ir.model.access.csv`
de este módulo) - un grupo que ese usuario nunca tuvo. La llamada a `construtec.sat.document`
(la PRIMERA de las dos que hace `fetch_partners()`) reventaba con `AccessError` antes de siquiera
intentar la segunda llamada (`res.partner`), así que NADA se sincronizaba - ni los contactos que
solo dependían de `customer_rank`.

**El fix**: nueva fila en `security/ir.model.access.csv` -
`access_construtec_sat_document_sync,construtec.sat.document.sync,model_construtec_sat_document,
construtec_account_payment_order_19.group_payment_order_sync_integration,1,0,0,0` - SOLO lectura,
igual criterio de mínimo privilegio que `access_hr_employee_sync` (ese mismo grupo, en el módulo
hermano) - la fuga de esta API Key seguiría sin poder crear/escribir/borrar ningún Documento SAT,
solo leer. Vive AQUÍ (`construtec_account_19`), no en el módulo compartido, porque ese archivo
compartido no puede referenciar `construtec.sat.document` (no existe en Community) - pero este
módulo SÍ depende de `construtec_account_payment_order_19`, así que puede referenciar su grupo
sin problema.

Verificado con `odoo-bin shell`: un usuario creado con SOLO `group_payment_order_sync_integration`
(sin `base.group_user` ni ningún otro grupo, replicando exactamente la configuración real del
usuario de integración) puede ahora leer `construtec.sat.document`, y sigue sin poder crear ni
escribir nada ahí (`AccessError` confirmado en el intento de `create()`).

## Constancias de ISR emitidas: vincular y aplicar solas (2026-10-24)

Dos huecos reales encontrados al subir 3 constancias SAT-1911 a mano (`construtec.sat.retention.emitida`):

1. **Nunca se vinculaban solas.** `create_from_pdf()` creaba la constancia pero NADIE llamaba
   `_sat_buscar_documento()` - solo el botón "Vincular Factura". Resultado: las 13 constancias que ya
   había subido el flujo automático seguían en `pendiente` (sin `sat_document_id`) y la factura del
   proveedor se pagaba completa. Fix: `create_from_pdf()` llama `retention._sat_buscar_documento()` al
   final (dentro de `try/except` - nunca debe tumbar la importación). Si el Documento SAT todavía no
   existe, queda `pendiente` como antes (el botón sigue sirviendo); si la factura YA está contabilizada,
   `_sat_buscar_documento()` además la aplica.
2. **No se aplicaban al contabilizar la factura.** Constancia vinculada con la factura todavía en
   borrador (caso normal: el contador convierte y contabiliza DESPUÉS) quedaba `pendiente de aplicar`
   para siempre; el lado Recibidas sí tenía este gancho en `AccountMove.action_post()`, Emitidas no. Fix:
   segundo bloque en `AccountMove.action_post()` - tras contabilizar una `in_invoice`/`in_refund` con
   `sat_document_id`, busca las `construtec.sat.retention.emitida` con `move_id` = esa factura que
   tengan alguna línea sin `move_line_id` y llama `_sat_intentar_aplicar_retenciones_automatica()`.

**Bucle evitado a propósito**: aplicar una retención resetea la factura a borrador, agrega la línea
negativa y VUELVE a llamar `action_post()` - eso re-dispararía el gancho de arriba indefinidamente. El
contexto `sat_retencion_emitida_aplicando` lo fija `action_aplicar_retencion_contable()` (`move =
retention_id.move_id.with_context(...)`) y el gancho lo respeta (`if not
self.env.context.get('sat_retencion_emitida_aplicando')`). No quitar sin reemplazar por otra guarda.

**Verificado con `odoo-bin shell` sobre un clon de `construtec_test`** (el clon se elimina al final): (A)
constancia vinculada a una factura en borrador de Q1,000 con retención Q50 -> antes de contabilizar sin
aplicar, después de contabilizar aplicada (total Q950, `posted`, sin bucle), y volver a llamar la
aplicación no duplica la línea; (B) factura de Q6,800 YA contabilizada + `create_from_pdf()` con un PDF
real (Q303.57) -> `vinculada`, aplicada, total Q6,496.43; (C) `create_from_pdf()` sin Documento SAT que
calce -> `pendiente`, sin error. Los PDFs reales se usaron tal cual salen de la SAT.

**Límite conocido, deliberado**: una constancia que llega ANTES que su Documento SAT queda `pendiente`
(el Documento SAT es el que no existe todavía) y nada la vincula cuando éste llega después - hay que
usar "Vincular Factura" a mano o repetir la subida. En la práctica la factura del proveedor se certifica
antes que su constancia. Si resultara frecuente, el siguiente paso natural es un gancho simétrico en
`construtec.sat.document.create_from_dte()` que busque constancias emitidas pendientes con ese
serie+número.

## Reglas de categorización: el IVA solo se sugiere si la línea lo trae (2026-10-27)

Caso real: la regla "Hospedaje (INGUAT)" (palabras `hospedaje, alojamiento, habitaci, noche, suite`, condición
`monto_turismo_hospedaje`, impuestos IVA 12% + INGUAT 10%) funciona para FACT, pero un Pequeño Contribuyente (FPEQ) con
hospedaje lleva INGUAT y NO IVA - de 239 documentos pendientes con turismo, 26 eran FPEQ. Una regla sugiere siempre los
mismos impuestos, así que a esos les habría puesto IVA de más.

`_sat_apply_to_line()` (`models/sat_categorization_rule.py`): si `line.monto_iva` es cero, quita de la sugerencia el IVA
(`document._sat_get_default_iva_tax()`); si no queda ningún impuesto, no escribe `tax_ids`. Es el mismo criterio que ya
usa `action_convertir_a_factura()` para poner el IVA por defecto (solo con `monto_iva > 0`). Las reglas de combustible no
cambian porque sus líneas siempre traen IVA. Sigue siendo una sugerencia que solo rellena líneas sin impuestos.

El impuesto **INGUAT** (Construtec, `account.tax` id 16 en producción) es de compras, 10%, **incluido en el precio** igual
que el IVA (en Odoo 19 se define con `price_include_override='tax_included'`, no con `price_include`), grupo de impuestos
propio "INGUAT" y sin cuenta en las líneas de reparto (el monto cae en la cuenta del gasto de la línea: el INGUAT no es
crédito fiscal). Base de ejemplo: 396.50 = 325.00 + IVA 39.00 + INGUAT 32.50.

Verificado con `odoo-bin shell` sobre un clon de `construtec_test`: FACT con IVA recibe IVA+INGUAT, FPEQ sin IVA solo
INGUAT, una línea sin palabra clave no recibe nada, una línea con impuestos propios no se pisa y una regla solo-IVA con
IVA en la línea queda igual.

## Common commands

```
..\..\python\python.exe ..\odoo-bin -c ..\odoo.conf -d <dbname> -u construtec_account_19 --stop-after-init
```

See `..\CLAUDE.md` for the disposable-test-DB verification workflow.

## Datos FEL y No. Partida en "Otra información" de la factura (2026-10-13)

Pedido del usuario: ver en la factura (pestaña "Otra información") los datos FEL del DTE y el No. Partida.

- **`account.move.fel_numero_autorizacion`/`fel_serie`/`fel_numero`** (nuevos): `compute` + `store=True` + `readonly=False`
  desde `sat_document_id` (UUID/serie/número del DTE). No son `related` a propósito: un related editable escribiría de
  vuelta sobre el Documento SAT. Sin Documento SAT, el compute conserva lo escrito a mano (decisión del usuario: se
  llenan solos y también se pueden capturar en facturas manuales). En la vista quedan de solo lectura cuando hay
  Documento SAT. `fel_numero_autorizacion` indexado (buscar por UUID).
- **`partida_numero`** sale del encabezado (antes, después de `date`) y pasa a "Otra información": grupo
  "FEL / Contabilidad" en `other_tab_group` (facturas) y grupo "Contabilidad" en `other_tab_entry_group` (asientos).
- La Requisición de Pago y su historial también se movieron ahí (ver `construtec_account_payment_order_19`).

Verificado con `odoo-bin shell` en `construtec_test` (módulos actualizados con `button_immediate_upgrade()`): los
6 campos aparecen en la pestaña y ya no en el encabezado; una factura con Documento SAT toma UUID/serie/número y
se recalcula si cambia la serie del documento; una factura manual conserva lo capturado.

## Bug real: el descuento del DTE no pasaba a la factura (2026-10-13)

Encontrado revisando las facturas de la OP/0002: Nuevos Almacenes da 5% de descuento por línea y las facturas
convertidas quedaban por el precio de lista (Q300.93 en vez de Q285.88 certificados; BILL/2026/09/0004 Q1,533.98
en vez de Q1,457.28). `construtec.sat.document.line.monto_descuento` era solo informativo.
`action_convertir_a_factura()` ahora pone `discount` (%) en cada línea: `monto_descuento / (cantidad *
precio_unitario) * 100`, redondeado a la precisión `Discount`. `otro_descuento` sigue informativo (no visto en
datos reales). Al momento del fix había 1,155 documentos pendientes con descuento (5,547 líneas). Verificado con
`odoo-bin shell`: líneas con descuento quedan al 5% y con el total del DTE; una línea sin descuento no cambia.

## Facturas de gastos de Viáticos desde Community (2026-10-17)

`account.payment.order.sync_gasto_documents_from_community(external_ref, sat_document_ids)` (`models/account_payment_order_sat_document.py`,
`@api.model`, whitelisted): el técnico vincula en Community, después de enviar su requisición de Viáticos, las facturas de sus gastos para
poder liquidar el anticipo. Localiza la requisición por `external_ref`, exige Viáticos en Enviada/Aprobada/Aplicada y reutiliza
`_resolve_sat_document_ids()` (convertido → vincula `move_id`; pendiente → lo reclama). **Un documento pendiente NO se convierte solo**
(convertir exige Cuenta Contable por línea y bloquearía aprobar el anticipo): el Contador lo convierte desde el Documento SAT y la factura
nace ya vinculada a la requisición. La pestaña "Documentos SAT" de la requisición ahora también se ve en Viáticos. Detalle completo en el
CLAUDE.md de `construtec_account_payment_order_19`. **Desplegar Enterprise antes que Community.**

## Gestión de Compras (2026-10-21)

Para la Gestión de Compras de las Solicitudes de Materiales (ver el CLAUDE.md de `construtec_account_payment_order_19`), la pestaña "Documentos SAT" cambió así:

- Se puede editar en `en_compras`.
- El compute y el inverse de `sat_document_ids` usan `sudo()`, porque Compras no tiene permisos de facturas; los candados de `account.move`/`construtec.sat.document` no cambian.
- Las columnas de Cuenta Contable/Analítica solo las ve `account.group_account_invoice`.
- Se agregaron las columnas Serie FEL y Número FEL.

`purchase.group_purchase_user` tiene lectura sobre `construtec.sat.document`. La búsqueda de Documentos SAT ahora acepta Número FEL, Serie FEL, No. Autorización, Proveedor y NIT.

## Campos para los selectores de Documentos SAT compartidos (2026-10-23)

Community dejó de guardar los Documentos SAT dos veces y ahora usa la réplica `construtec.sat.document`
(ver el CLAUDE.md de `construtec_account_payment_order_19`). La vista compartida de la requisición usa tres
campos que el modelo real de Enterprise no tenía. Se agregaron en `models/sat_document.py`, **sin guardarse**:

- `partner_name`: related de `partner_id.name`.
- `linked_order_name`: el nombre de `payment_order_id`, o el de `move_id.payment_order_id` si ya se
  convirtió. Se puede buscar (`= False`, `!= False` y por nombre).
- `disponible_pago`: el documento es de compra (`_sat_es_compra()`) y además está pendiente, o ya es
  factura de proveedor publicada y no pagada. Se puede buscar.

**Trampa real**: Odoo 19 llama a los métodos `search=` con `in`/`not in` y un conjunto (`{False}`,
`{True}`), no solo con `=`/`!=`. Los dos métodos manejan ambos casos. Con solo `=` la búsqueda devolvía
vacío sin error.

**Verificado** en `construtec_test`: compute contra búsqueda, negaciones y el dominio del selector de Pago
Directo.

## Monto sin IVA por línea (19.0.1.16.0)

`construtec.sat.document.line.monto_sin_iva`: el `MontoGravable` del XML; si no viene (o la línea se edita),
cantidad × precio − descuento − IVA. El catálogo de proveedores lleva `precio_referencia_sin_iva` y
`precio_referencia_neto` (pagado con IVA por unidad) de la última compra; `precio_referencia` no cambia.
La migración llena lo ya importado. En combustibles `MontoGravable` no incluye el IDP.

## Tipo Bien/Servicio de productos antiguos (19.0.1.16.2)

El tipo solo se guardaba al crear el producto del catálogo, así que los creados antes de que existiera
el campo quedaban vacíos (y fuera de las listas de Materiales y Mano de obra). Ahora se completa también
cuando llega una compra nueva, y la migración lo rellena desde el `BienOServicio` del XML guardado.

## Productos de facturas anteriores al catálogo (19.0.1.17.0)

El catálogo solo registraba documentos nuevos. La migración crea, a partir de las líneas de compra ya
guardadas, los productos (proveedor + nombre) que faltaban, con el último precio; no toca los existentes.
