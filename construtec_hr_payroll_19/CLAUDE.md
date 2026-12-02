# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this module is

Guatemala payroll core: loans (`hr.loan`), ISR withholding (`hr.isr.retencion`), salary advances (`salary.advance`), performance-bonus qualifications (`hr.qualification`), the unified `hr.payslip` extension, and batch payment wizards. Consolidates 5 Odoo 16 modules (`ent_hr_payroll_extension`, `ent_ohrms_loan`, `ent_ohrms_salary_advance`, `nomina`, `payslip_payment`, all under `..\Odoo16\`) into one. Enterprise-only (depends on `account_accountant`, `hr_payroll_account`, `hr_work_entry_enterprise`) — this was a deliberate scope decision, not an oversight; don't add Community-compatibility shims without checking with the user first.

No other `construtec_*` module depends on this one being anything other than what it is — this is the foundation; `construtec_hr_employee_19`, `construtec_hr_reports_19`, and `construtec_account_reports_19` all depend on it (directly or transitively) for `hr.version` fields (`bonificacion_incentivo`, `bonificacion_fija`, `bonificacion_productividad`, `horas_extra_valor`) and `hr.payslip`/`account.payment` fields.

## Architecture

- **`hr.contract` doesn't exist in Odoo 19** — it was replaced by `hr.version` (delegated onto `hr.employee` via a compute, not classic `_inherits`). Every field that used to live on `employee_contract_id`/`contract_id` in the Odoo 16 source now lives on `version_id` (`models/hr_version.py`, `models/hr_loan.py`, `models/salary_advance.py`). If you're porting more logic from `..\Odoo16\`, assume `contract_id`/`employee_contract_id` needs to become `version_id`, not just a rename — check field names still exist on `hr.version` in `..\..\odoo\addons\hr\models\hr_version.py` before assuming.
- **`hr.payslip` is extended in exactly one place**: `models/hr_payslip.py`. The 4 original modules each had their own separate `_inherit = 'hr.payslip'` class; they're merged into one here (`_compute_extra_inputs()` is the fan-in point for loan/ISR/advance/qualification input lines — search there before adding a 5th source of payslip inputs).
- **`hr.loan` supports two periodicities**: `mensual` (default, unchanged behavior — one cuota per calendar month) and `quincenal` (cuotas anchored to the 1st and 16th of each month, via the module-level `_siguiente_quincena()` helper in `models/hr_loan.py`). `payment_date` must land on day 1 or 16 for `quincenal`, enforced in `compute_installment()`.
- **`hr.isr.retencion`/`hr.isr.retencion.line`** (`models/hr_isr_retencion.py`) is a separate, structurally-identical sibling to `hr.loan`/`hr.loan.line` — not a préstamo, used for the annual ISR adjustment split into cuotas (24 by default, configurable via the `cuotas` field). It reuses `hr_loan.py`'s `_siguiente_quincena()` helper and is **always** quincenal (no periodicity field — ISR withholding has no monthly mode). It has its own sequence (`hr.isr.retencion.seq`, prefix `ISR/`), its own input-type code (`ISR_AJ`, distinct from the pre-existing `DEV_ISR` "Devolución ISR" concept), and its own menu ("Retención ISR" under Alteraciones Salariales). `_compute_extra_inputs()` picks up approved, unpaid, in-range `isr.retencion.line`s the same way it does `hr.loan.line`s. **The actual salary rule that deducts `ISR_AJ` from the net pay is not shipped here** — it must be added manually to the relevant quincenal salary structure(s) in the Odoo UI, exactly as was already done for `LO`/`ANT3`.
- **`action_payslip_done()` now marks installment lines as paid** (`hr_payslip.py`) — this was previously commented-out dead code (a real bug: cuotas never advanced past the first one). It now sets `paid = True` on both `hr.loan.line` and `hr.isr.retencion.line` records tied to the validated payslip's input lines. The rest of that original commented block (a mismatched-rule/structure `UserError` check, and the `write()`/`send_salary_voucher()` override) remains commented out — unrelated to this fix, not reactivated.
- **`balance`/`total_amount`** on `hr.payslip` are a single `@api.depends` compute (not stored `@api.onchange`, which was the original bug — balance didn't recompute outside a form context). Don't reintroduce `@api.onchange` for money fields that need to be correct from server-side code (wizards, reports).
- **Payment wizards are deliberately decoupled from `hr_payroll_account`'s internal accounting-move pipeline** (`_prepare_line_values`/`_get_existing_lines` changed shape substantially in v19). They create `account.payment` records directly linked via `payslip_id`, and leave journal-entry generation to core's own `action_payslip_done()` → `_action_create_account_move()`. Don't try to "fix" this by hooking into the core pipeline unless you've re-verified its current signature.
- **Security**: no more `gth.nominas_admin`/`informatica.informatica_admin` external groups (they were referenced but never declared in the original — a latent bug). Payment-wizard access is `hr.group_hr_manager` + `account.group_account_manager` directly, no custom group.
- **`send_salary_voucher()`** looks up `construtec_hr_reports_19.email_template_voucher` via `env.ref(..., raise_if_not_found=False)` — it's a soft, no-op-until-installed dependency, not a hard manifest dependency on that module (which itself depends back on this one). Don't add `construtec_hr_reports_19` to this module's `depends` — that would be circular.

## Known gaps (by design, not by accident)

- `hr_leave.py`'s automatic work-entry generation from the original `nomina` module was **not ported** — it was already dead code (import commented out) with a hardcoded 14:00–22:00 shift window, confirmed with the user as out of scope.
- `hr.payslip.employees`' forced-`False` employee-selection override was **removed**, restoring stock Odoo 19 bulk-payslip-generation behavior.

## Common commands

```
..\..\python\python.exe ..\odoo-bin -c ..\odoo.conf -d <dbname> -u construtec_hr_payroll_19 --stop-after-init
```

See `..\CLAUDE.md` for the disposable-test-DB verification workflow.

## Nivel de puesto: costo promedio de nómina (2026-11-24, v19.0.1.1.0)
El catálogo (`hr.nivel.puesto`) y `hr.job.nivel_puesto_id` viven en `construtec_account_payment_order_19` (para existir también en Community; este módulo ahora **depende** de él). Aquí está lo que necesita nómina:
- **Cuándo se calcula**: al validar recibos (`hr.payslip.action_payslip_done`), para el período de esos recibos. Es auxiliar: si fallara, la nómina se valida igual (punto de guardado + log). Botón **Recalcular** (en el nivel y como acción de lista) con el último período validado.
- **Qué se promedia** (por persona y por período, solo recibos **con salario base**, o sea la nómina regular; no horas extra, bonificaciones ni prestaciones): `BASIC` salario, `BOFIJ` bonificación fija, `BONIN` bonificación incentivo, cargas patronales (`IGSS PAT`, `CIGSSPAT`, `IRTRA`, `INTECAP`) y reservas (`BONO14`, `AGUINALDO`, `INDM`, `VACAC`). Los códigos están en `CODIGOS_COSTO` (`models/hr_nivel_puesto.py`).
- **Período**: cada recibo se lleva a **mes** (quincena x2, mensual x1, `_factor_mensual`); día y hora usan los divisores de la compañía del módulo compartido (22 y 8 por defecto).
- **Se promedia el período completo** (todos los recibos validados de esas fechas, de todas las nóminas/departamentos), no solo la nómina que se cerró. Cada período queda en `hr.nivel.puesto.costo` (único por nivel y período, historial); el nivel muestra el **más reciente** y recalcular uno viejo no lo pisa.
- **Permisos**: los costos del nivel y el historial son del grupo "Costos de personal"; recalcular y editar el historial, `hr_payroll.group_hr_payroll_manager`.
- Probado en `enterprise_test_4_noviembre` con 55 recibos reales (16-31 oct 2026, 2 niveles de prueba). Los niveles y su asignación a los 56 puestos se capturan a mano; después, "Recalcular".

## Costo por nivel con recibos generados, aunque no estén validados (2026-11-30, versión 19.0.1.2.0)

Pedido del usuario: las nóminas están generadas pero no contabilizadas (algunas solo "listas"), y se necesita el costo ya para costear al personal en tickets.

- **Qué cuenta ahora** (`ESTADOS_COSTO`, `_dominio_recibos()`): recibos en **Borrador, Validado o Pagado** (no cancelados) con salario base (BASIC) calculado, **excluyendo las estructuras "Histórico Excel ..."** (nómina cargada del pasado; se filtra por el nombre de la estructura, con y sin tilde). Un borrador sin calcular se salta solo (sin BASIC). Antes solo contaban Validado/Pagado y las históricas entraban.
- **Provisional**: si en el promedio de un período entró algún recibo en Borrador, `hr.nivel.puesto.costo.provisional = True` (columna en el historial). Al validar la nómina (`action_payslip_done`) se recalcula y deja de serlo.
- **Botón "Recalcular"** (form y acción de lista): recalcula los **6 períodos más recientes** con recibos que cuenten (antes solo el último) y avisa qué niveles siguen sin cálculo. El nivel muestra el período más reciente; los anteriores quedan en el historial. Luego Community lo trae con "Sincronizar ahora" de empleados.
- **No se recalcula solo al generar/calcular un recibo en Borrador** (solo al validar); mientras la nómina siga en Borrador hay que pulsar Recalcular.
- Probado en `enterprise_test_2311` (copia del 23/11): 70 borradores y 960 validados; ninguna estructura histórica entra; el período 1-15 nov salió provisional con 57 recibos y se calcularon 4 períodos.

## Recibos prorrateados se normalizan (2026-11-30, versión 19.0.1.3.0)

Quien entró a media quincena o tuvo ausencias cobra solo parte del sueldo; el promedio lo trataba como un mes completo y lo bajaba (en "Técnico JR" unos Q35 por día). Ahora `_escala_prorrateo()` compara el salario del recibo con el sueldo del contrato para el período (`version_id.wage` entre recibos por mes) y, si es menor por más de `TOLERANCIA_PRORRATEO` (2%), **lleva todo el recibo a un período completo** (todos sus componentes, que ya vienen proporcionales). Nunca reduce, y un recibo sin sueldo de contrato no se toca. El historial por período muestra cuántos recibos se normalizaron (`prorrateados`). Nadie queda fuera del promedio.

## La bonificación fija SÍ suma al costo del nivel, con casilla para excluirla (2026-11-30, versión 19.0.1.4.0)

El usuario probó excluirla (varía mucho de persona a persona) y luego confirmó que **debe tomarse en cuenta**. El costo mensual del nivel es **salario + bonificación fija + bonificación incentivo + cargas patronales + reservas**; las horas extra no entran (esas nóminas no tienen salario base). Queda la casilla "Excluir la bonificación fija del costo por nivel" (Compañía > Costo de personal, `res.company.costo_nivel_excluir_bonificacion_fija`, **por defecto apagada**: la bonificación suma) por si se quiere excluirla; después "Recalcular". Se dejó como "excluir" y no "incluir" para que un valor vacío en bases existentes también signifique que suma. Se pagan quincenas: cada recibo quincenal se multiplica por 2 para llegar al mes (`_factor_mensual`) y el sueldo completo de la quincena es el sueldo del contrato entre 2.

## Propuestas de horas extra desde Community (2026-12-02, versión 19.0.1.5.0)

`hr.overtime.propuesta` (`models/hr_overtime_propuesta.py`, solo Enterprise): recibe de Community, por `sync_from_community` (upsert por `origin_ref` = id del registro en Community), las horas extra de los técnicos **ya aprobadas por el jefe de técnicos**, calculadas contra la jornada de su puesto. Mientras está `pendiente` un reenvío la actualiza; **una ya resuelta no se toca**. Recursos Humanos (`hr.group_hr_user`) la resuelve en Empleados > Alteraciones Salariales > Horas Extra > **Propuestas de horas extra**: **Aprobar** exige elegir la **jornada de hora extra** (`hr.overtime.shift`) y permite ajustar las horas que se pagan (por defecto las del jefe); solo al aprobar se crea el **`hr.overtime` real** que alimenta la nómina; **Rechazar** exige el motivo. Community jala la decisión (`state`, `motivo`, `shift_name`, `horas_aprobadas`, `resolucion_fecha`) con `search_read`; el usuario de integración lee con `base.group_user`. El empleado se resuelve por su id de Enterprise (`employee_ref` = `enterprise_employee_ref` del empleado en Community). **Desplegar Enterprise antes que Community.**
