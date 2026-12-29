# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this directory is

This is the **custom addons directory** for the Odoo19E (Enterprise) installation, referenced from `..\odoo.conf`:

```
addons_path = c:\users\alex\documents\proyectos\odoo19e\server\odoo\addons,c:\users\alex\documents\proyectos\odoo19e\server\odoo19e
```

It contains a set of custom modules being migrated from a legacy Odoo 16 deployment (source preserved under `Odoo16\`, one folder per legacy module — not wired into `addons_path`, kept only as migration source material) into several new Odoo 19 modules, each with its own `CLAUDE.md` with module-specific detail:

| Module | Migrated from | Status |
|---|---|---|
| [construtec_hr_payroll_19](construtec_hr_payroll_19/CLAUDE.md) | `ent_hr_payroll_extension`, `ent_ohrms_loan`, `ent_ohrms_salary_advance`, `nomina`, `payslip_payment` | Built |
| [construtec_hr_employee_19](construtec_hr_employee_19/CLAUDE.md) | `gth` | Built |
| [construtec_hr_reports_19](construtec_hr_reports_19/CLAUDE.md) | `gth_reports`, `nomina_report` | Built |
| [construtec_account_reports_19](construtec_account_reports_19/CLAUDE.md) | `account_report_financial` | Built |
| [construtec_account_19](construtec_account_19/CLAUDE.md) | n/a (new, not a migration) | Built (fiscal fields only; FEL certification pending) |
| [construtec_account_payment_order_19](construtec_account_payment_order_19/CLAUDE.md) | `bolson` | Built for `anticipo`/`anticipo_viaticos`/`pago_directo`; `pago_directo` reuses the same reconciliation engine. Also installed verbatim in Odoo19C (`payment_order_role` Solicitante/Procesador, synced via `/jsonrpc`) — see the module's own CLAUDE.md. **`anticipo_materiales` (Fase 2) in progress**: Pass 1 (tipo, líneas, Pagar a Jefe/Proveedor) built and verified; Orden de Compra / inventario / conciliación still pending — see the module's own CLAUDE.md |
| [construtec_materials_sync_19](construtec_materials_sync_19/CLAUDE.md) | n/a (new, receiving side of an API integration) | Built — receives a read-only mirror of Odoo19C's `construtec_materials_19` "Solicitud de Materiales" via `/jsonrpc`, `depends: ["base"]` only |
| [construtec_ticket_billing_19](construtec_ticket_billing_19/CLAUDE.md) | n/a (new, receiving side of an API integration) | Built — receives a mirror of Odoo19C's `construtec_helpdesk_field_service` Tickets via `/jsonrpc`, lets the accountant link one or several to a real `account.move`, derives `billing_state` (Sin Facturar/Facturado/Cobrado) from that invoice. `depends: ["account"]` only. Also installed verbatim in `odoo19enterprise` |
| [construtec_l10n_hn_cai_19](construtec_l10n_hn_cai_19/CLAUDE.md) | n/a (new) | Built and installed in production (2026-12-23) — facturación con CAI del SAR (Honduras, autoimpresor). `depends: ["account"]` |
| [construtec_audit_log_19](construtec_audit_log_19/CLAUDE.md) | n/a (new, generic) | Built — bitácora de auditoría configurable (creación/modificación/eliminación) por modelo, con retención automática vía cron. `depends: ["base"]` only — instala igual en Community y Enterprise, sin relación con los demás módulos de esta tabla |
| [construtec_attendance_sync_19](construtec_attendance_sync_19/CLAUDE.md) | n/a (new, receiving side of an API integration) | Built — modelo espejo (`construtec.attendance.mark.mirror`, upsert por `source_record_id`) que recibe el push de marcajes de asistencia desde Community (`construtec_face_attendance_19`, que vive solo ahí — Enterprise nunca marca asistencia), con su propio mapa Leaflet/wizard/controlador, independiente de `hr_attendance`. `depends: ["hr", "analytic", "construtec_ticket_billing_19"]` — Enterprise-only |
| [construtec_sat_payment_notify_enterprise_19](construtec_sat_payment_notify_enterprise_19/CLAUDE.md) | n/a (new, Enterprise side of an API integration) | Built (2026-10-15) — casilla "Avisar al proveedor por WhatsApp" en Registrar pago (solo facturas de Documento SAT) + cola en `account.payment` (`community_sync_state`, compute por estado/casilla) que Community (`construtec_sat_payment_notify_19`) jala cada 20 min para mandar el WhatsApp Alterno, confirmando con `construtec_community_ack()`. `depends: ["account", "construtec_account_19"]` — Enterprise-only, also in `odoo19enterprise` |
| [construtec_portal_ledger_request_19](construtec_portal_ledger_request_19/CLAUDE.md) | n/a (new) | Built (2026-10-15) — el contador externo (usuario **portal**, sin licencia interna) pide en `/my/libro-mayor` el Libro Mayor de Enterprise por empresa y rango de fechas; un cron lo genera en XLSX y se lo manda por correo. Empresas autorizadas por usuario (`res.users.ledger_portal_company_ids`). `depends: ["portal", "mail", "account_reports"]` — Enterprise-only, listed in `sync-to-enterprise.ps1` |
| [construtec_bank_reconciliation_19](construtec_bank_reconciliation_19/CLAUDE.md) | `account_report_financial` (conciliación de Odoo 16, rediseñada) | Pass 1 built (2026-10-22), not yet installed in production — conciliación mensual por diario en formato Diamante: estado de cuenta propio **sin asientos** (no usa el conciliador nativo, decisión del usuario) empatado contra los apuntes de la cuenta de banco, `account.payment.construtec_bank_state` En circulación/Pagado en banco, ajustes de comisión/intereses, cierre con firmas y foto congelada. Importa xlsx/xls/csv y PDF (lector local por banco, Banrural verificado). `depends: ["account", "account_check_printing", "mail"]` — Enterprise-only, listed in `sync-to-enterprise.ps1` |

construtec_fiscal_books_19 (ver [su CLAUDE.md](construtec_fiscal_books_19/CLAUDE.md), n/a nuevo): Libro de Compras y Libro de Ventas del IVA en Excel/PDF («Informes formales»), depends `["account", "construtec_account_19"]`, Enterprise-only, listado en `sync-to-enterprise.ps1`; aún no instalado en producción.

Dependency order (each depends on the ones above it): `construtec_hr_payroll_19` → `construtec_hr_employee_19` → `construtec_hr_reports_19` → `construtec_account_reports_19` (also depends on `construtec_hr_payroll_19` directly, for `account.payment.payslip_id`). `construtec_materials_sync_19`, `construtec_ticket_billing_19`, and `construtec_audit_log_19` are independent of this chain.

## Why this isn't a straight port

Odoo 16 → 19 removed `hr.contract` entirely (merged into `hr.version`, delegated onto `hr.employee`), changed `hr.work.entry` from date-range to single-`date`+`duration`, renamed `hr.employee.address_home_id` → `work_contact_id`, dropped `attrs=`/`states=` in view XML, and reworked several core APIs referenced in the legacy modules (`mail.template.report_template`, `hr.payslip.run.state` values, etc.). Every module here was **redesigned against the current Odoo 19 source** (read directly from `..\odoo\addons\`), not translated line-by-line — see each module's own `CLAUDE.md` for the specific API deltas that mattered to it.

## Adding or updating a module here

Standard Odoo addon layout (`__manifest__.py`, `__init__.py`, `models/`, etc.). Install/update from `..\` (the `server\` directory) with the edition's bundled Python:

```
..\..\python\python.exe ..\odoo-bin -c ..\odoo.conf -d <dbname> -u <module_name> --stop-after-init
```

Two details in the top-level `C:\Users\Alex\Documents\Proyectos\CLAUDE.md` are stale relative to `..\odoo.conf`:
- `addons_path` now includes this `odoo19e` folder (the top-level doc still describes it as unwired)
- `db_user`/`db_password` in `..\odoo.conf` are `alex`/`123`, not the documented `openpg` default

## Verifying changes here

There's no CI — verification is manual, via a disposable test database:

```
..\..\python\python.exe ..\odoo-bin -c ..\odoo.conf -d construtec_test -i <module_name> --stop-after-init --without-demo=all
```

then check `..\odoo.log` for new `ERROR`/`CRITICAL` lines (the log file is never truncated, so filter by today's date, not just `tail`), and drop the test DB afterward (`dropdb -h localhost -U alex construtec_test`, password `123`). For business-logic changes, prefer a quick script piped into `odoo-bin shell` over trusting "it installed cleanly" — several real bugs in this codebase (wrong field names, broken view inheritance, missing sequences) only surfaced when something was actually exercised at runtime, not at install time.

## Sincronización con Community (2026-12-01)

Community jala de Enterprise; Enterprise no empuja nada hacia Community. El marco de tareas `construtec.sync.task` (un cron por dato, orden por dependencia, reintento, cursor por `write_date`) vive solo en Community (`construtec_account_payment_order_19` 1.38.0) y **no se portó aquí**: todas sus tareas serían «no aplica». Aquí solo se portó que `construtec.materials.vendor.mirror` deje de llenarse (módulo 1.37.1) y `construtec_sat_catalog_sync_19` 1.2.0 (sin cron propio). Lo que Enterprise le sirve a Community son consultas de solo lectura por `write_date`, verificadas en una copia local (ver el CLAUDE.md de `construtec_account_payment_order_19`).

Este árbol es uno de **tres repositorios** (Community `odoo19c`, este `odoo19e` y el de despliegue `odoo19enterprise`): `odoo19e` y `odoo19enterprise` deben quedar idénticos en los módulos propios, y no se sube nada sin pedirlo.
