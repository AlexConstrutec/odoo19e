

## Prioridad de la requisición (estrellas) y etiqueta al Gerente Financiero (2026-10-29)

Pedido del usuario: un campo de prioridad con el widget de estrellas de los tickets, y que una requisición de prioridad más alta
etiquete al puesto de Gerente Financiero en el grupo de notificación.

- `prioridad` (Selection `0` Baja / `1` Media / `2` Alta / `3` Muy Alta, default `1`, widget `priority`): en el formulario junto a la
  fecha, columna de la lista, filtro "Prioridad Muy Alta" y agrupar por Prioridad. Se edita libremente en Borrador; después de enviar,
  solo en Enterprise (`es_procesador`).
- Viaja a Enterprise al enviar (`_prepare_sync_vals()`), y un cambio hecho allá regresa a Community con el pull de estado
  (`_pull_payment_order_status()` la pide y compara). Un cambio hecho en Community después de enviar no viaja (por eso es de solo lectura).
- La etiqueta en WhatsApp vive en `construtec_whatsapp_alterno_notify_19` (ver su CLAUDE.md). Versión 19.0.1.27.0.
- Verificado en `construtec_test` (Community 12 comprobaciones). **No verificado en el navegador.**

## Diario con tarjeta de crédito y pregunta al Aplicar (2026-11-05)

Pedido del usuario (Enterprise): el diario de la requisición debe aceptar diarios de tipo **Tarjeta de crédito** además de Banco, y
mostrar solo los diarios de la compañía de la requisición; y al presionar **Aplicar**, preguntar si Odoo debe generar el pago.

- `journal_id` (vista): en Anticipo Viáticos / Materiales el dominio pasó de `type = bank` a `type in (bank, credit)`; para los demás
  tipos sigue sin restricción de tipo. En todos los casos se filtra por `company_id` de la requisición (la compañía actual del usuario
  al crearla) y se quitó "Crear" del desplegable.
- `action_aplicar()` ahora valida lo básico y abre el asistente `account.payment.order.aplicar.wizard` (Sí / No / Cancelar). La lógica
  de siempre vive en `_aplicar(crear_pago)`: **Sí** = igual que antes (valida diario, beneficiario, cuenta de anticipos; crea el pago,
  en borrador para Materiales y confirmado para los demás); **No** = solo pasa a Aplicado, deja nota en el chatter y no pide
  diario/beneficiario/cuenta. El pago se registra después con "Crear Pago" o agregándolo en Pagos.
- Versión 19.0.1.28.0. Verificado en `construtec_bankrec_test` (clon de Enterprise, shell + rollback): tarjeta de crédito + Sí crea 1
  pago (en proceso) con el diario de tarjeta; banco + No aplica sin pagos. **No verificado en el navegador.**

## Materiales bloqueado después del Fin de intervención de Compras (2026-11-05)

Pedido del usuario (caso RP/0521): las líneas de la pestaña Materiales (`material_line_ids`) se editan en Borrador y en Gestión de
Compras, y quedan **bloqueadas desde que Compras presiona "Fin de intervención de Compras"**. Antes seguían editables en estado
Aplicado; ahora el One2many es de solo lectura en cualquier estado distinto de `borrador`/`en_compras` (vista, `readonly=` del campo).
Para volver a editar hay que usar "Pasar a Gestión de Compras" (desde Aprobado). Solo bloquea la interfaz: el código (importar
cotización, Orden de Compra, sincronización) sigue escribiendo las líneas como antes. Versión 19.0.1.29.0.

## Costeo F1: costo real en cascada, sin IVA (2026-11-17)
- `costo_facturas` ahora es la **base sin IVA** (`amount_untaxed_signed`) de las facturas publicadas. `facturas_con_iva` guarda el total con IVA solo para comparar contra los pagos.
- `costo_pagos` (nuevo): pagos de la requisición en proceso o pagados, en moneda de la compañía. Un anticipo aplicado cuenta aquí como **costo provisional**.
- `costo_real` = **facturas (sin IVA) si las hay; si no, pagos**; más traslados. Nunca suma pagos y facturas (son el mismo dinero).
- `costo_por_justificar` = pagado - facturado (con IVA), solo si ya hay facturas. Positivo: anticipo sin justificar; negativo: falta pagar.
- Community no calcula nada de esto: el pull trae `costo_pagos` y `facturas_con_iva` (solo si Enterprise ya los tiene: `fields_get`, así el orden de despliegue no importa). Después de desplegar, correr **Ajustes > Sincronizar ahora** para que Community vea los montos.
- Versiones: Community 19.0.1.30.0, Enterprise 19.0.1.31.0 (cada lado lleva su propia numeración). La migración recalcula todas las requisiciones.

## Envíos duplicados Community -> Enterprise: idempotencia y aviso único (2026-11-17)
- **Qué pasó (RP/0585, RP/0565, RP/0569):** Enterprise creaba una requisición nueva en cada envío del mismo `external_ref` (doble clic en Enviar, o reenvío tras "Volver a borrador"). Community consulta por número, recibía varias filas y su estado saltaba de una a otra (en compras <-> enviado), y cada salto a "Enviado" repetía el aviso de WhatsApp.
- **Enterprise (`create()` -> `_filtrar_envios_duplicados()`):** lock por número (`pg_advisory_xact_lock`) para serializar envíos simultáneos; si ya hay una copia viva ya atendida (En compras, Aprobada, Aplicada, Liquidada) no se crea otra y se devuelve esa; si la copia viva sigue en Enviado se cancela (con nota) y la nueva ocupa su lugar. Solo aplica con rol Procesador y `origin='synced'`.
- **Community (`_pull_payment_order_status()`):** con varias copias del mismo número se queda con la de estado más avanzado (`_elegir_copia_remota()`), a igualdad la que ya conoce (`enterprise_record_id`). Así los duplicados ya existentes dejan de provocar saltos.
- **Aviso:** `construtec_whatsapp_19._notify_estado_pull()` nunca avisa "Enviado" (solo sale desde `action_submit()`).
- Las copias duplicadas que ya existen en Enterprise (RP/1448; RP/1346; RP/1354 a RP/1357) no se limpian solas: rechazarlas o cancelarlas a mano.

## Distribución analítica del departamento, heredada por el empleado (2026-11-17, F2)
- `hr.department` hereda `analytic.mixin` (campo `analytic_distribution`, widget analítico en su formulario). En el módulo compartido para que exista **igual en Enterprise y Community** (`construtec_hr_employee_19` es solo de Enterprise).
- `hr.version` (donde vive el departamento del empleado en Odoo 19) hereda el mismo mixin. En Enterprise `hr_payroll_account` ya lo declaraba; en Community no hay nómina, así que se declara aquí con el mismo grupo (`hr.group_hr_user`).
- **Herencia:** al elegir o cambiar el departamento, la versión toma la distribución del departamento (`_compute_analytic_distribution`, depende solo de `department_id`). Es editable. Si el departamento no tiene distribución, se conserva la que el empleado ya tenía. Si luego cambia la distribución del departamento, **no** se pisan las de los empleados.
- **Ficha del empleado:** en Enterprise la muestra la pestaña de nómina; en Community, la pestaña Trabajo (`muestra_distribucion_analitica`, falso si hay nómina, evita duplicarla). Ambas piden el grupo "Contabilidad analítica".
- **Community:** `_sync_department_distributions()` (al final de "Sincronizar empleados") trae la distribución de cada departamento de Enterprise. Las claves son ids de cuentas de Enterprise y se traducen con `enterprise_analytic_ref`; si falta alguna cuenta, ese departamento se omite. Rellena solo a los empleados **sin** distribución propia.
- Versiones: Community 19.0.1.31.0, Enterprise 19.0.1.32.0.

## F3: costo del empleado por mes, día y hora; grupo "Costos de personal" (2026-11-17)
- **Grupo** `group_costos_personal` ("Costos de personal"): el único que lee `costo_mensual`, `costo_dia` y `costo_hora` del empleado y los parámetros de la compañía. Ni un Jefe de equipo los lee. El módulo solo crea el grupo (con admin/root); **los usuarios se asignan a mano en cada base**.
- **Cálculo (solo en Enterprise)**: mensual = sueldo base (`wage`) + bonificación incentivo + `wage` x cargas patronales (12.67 %: IGSS 10.67 + IRTRA 1 + INTECAP 1) + `wage` x provisiones (29.16 %: aguinaldo 8.33 + bono 14 8.33 + indemnización 8.33 + vacaciones 4.17); día = mensual / 22; hora = día / 8. Porcentajes y divisores editables en la compañía (pestaña "Costo de personal", solo el grupo). La bonificación la suma `construtec_hr_employee_19` (gancho `_costo_bonificacion()`).
- **Community nunca calcula**: el pull de empleados trae los tres montos. Solo se piden si Enterprise los tiene **y** el usuario de integración pertenece al grupo (`fields_get` no lista campos de un grupo ajeno): si no, no rompe, simplemente no llegan. **El usuario de integración de la sincronización debe estar en el grupo "Costos de personal" de Enterprise.**
- **Corrección de F2:** la distribución analítica del departamento ya no es un compute (cada sincronización reescribía el mismo departamento y pisaba la distribución propia del empleado). Ahora la toma en `create()` y solo cuando el departamento **realmente cambia** en `write()`.
- Versiones: shared Community 19.0.1.32.0 / Enterprise 19.0.1.33.0; `construtec_hr_employee_19` 19.0.1.1.0 (ahora depende del módulo compartido).
- **Pendiente (decisión del usuario):** costos directos del ticket con días/horas x tarifa. El portal muestra al cliente el `monto` de las líneas comunicadas y el flujo "comunicar" lo lee con el usuario que lo ejecuta: ocultarlo a los Jefes y calcularlo desde el costo salarial lo rompería y expondría el costo interno al cliente.

## El bloqueo de planes analíticos no debe frenar la creación de cuentas (2026-11-17)
`construtec_analytic_plan_lock_19` bloquea que **una persona** cree planes. Pero la alta rápida de "Ubicación" desde un ticket intentaba crear sola el plan genérico "Proyectos (sin plan de origen)" (que no existía en producción) y el bloqueo hacía fallar la creación de la **cuenta**.
- **Ticket (`construtec_helpdesk_field_service`)**: la cuenta nueva usa el plan **existente** "UBICACION CLIENTE" (comparación `=ilike`); si no existe, el genérico si ya existe; solo como último recurso se crea el genérico levantando el bloqueo (`construtec_allow_plan_create`).
- **Sincronización (módulo compartido)**: crear un plan para replicar el que ya existe del otro lado (`_sync_analytic_accounts_from_enterprise`, `create_analytic_account_from_community`) es una creación automática del sistema y también levanta el bloqueo. Un usuario creando un plan a mano sigue bloqueado.

## Relleno de la distribución analítica de empleados sin ella (2026-11-17)
En producción de Enterprise 73 de 74 empleados activos estaban sin distribución, aunque 8 departamentos ya la tenían: la herencia solo ocurre al elegir/cambiar el departamento, no a quien ya estaba en él cuando se capturó la distribución.
- **Migración** (`19.0.1.34.0` Enterprise / `19.0.1.33.0` Community): rellena a toda versión de empleado SIN distribución propia con la de su departamento. Idempotente; **nunca pisa una existente**.
- **`hr.department.write()`**: al capturar o cambiar la distribución de un departamento se rellena a sus empleados que no tienen (los que ya tienen no se tocan).
- **Acción de la lista de empleados** "Heredar distribución analítica del departamento" (`action_heredar_distribucion_departamento`, grupo RR.HH.): lo mismo para los seleccionados; avisa cuántos no tienen departamento.
- Un empleado **sin departamento** no puede heredar nada: hay que asignarle departamento primero.


## Nivel de puesto: manda Enterprise (2026-11-27)
El catálogo existe en las dos instalaciones, pero **Enterprise es la fuente**. En Community (`payment_order_role = solicitante`) `hr.nivel.puesto` es un espejo: crear/editar/borrar un nivel o asignar `hr.job.nivel_puesto_id` a mano lanza un UserError (`_bloquear_si_espejo`) y las vistas quedan de solo lectura (`solo_lectura`/`nivel_solo_lectura`). Solo la sincronización (`_sync_niveles_puesto`, que corre con el contexto `construtec_nivel_sync=True`) escribe ahí. En Enterprise (procesador) no hay candado.


## Jornadas de trabajo por puesto (2026-11-30, etapa 1 de horas extra)

Pedido del usuario: la hora extra es **lo que cae fuera de la jornada normal del puesto** (no se usan las entradas de trabajo de Odoo, demasiado complejas), y toda hora extra la valida primero el jefe de técnicos y después Recursos Humanos. Esta etapa solo trae el catálogo; las siguientes (marcar salida en el portal, cálculo de horas extra, validación del jefe y propuestas a RRHH en Enterprise) usan `hr.jornada._intervalo_del_dia(weekday)`.

- **Modelos** (`models/hr_jornada.py`): `hr.jornada` (nombre, compañía, activa, `horas_semana`, `resumen`), `hr.jornada.linea` (un renglón por día: `dia_semana` 0=lunes..6=domingo, `hora_inicio`, `hora_fin` en horas decimales; un día solo una vez; salida > entrada, entre 0 y 24) y `hr.job.jornada_id` (cada puesto una jornada; varios puestos pueden compartirla). Un día **sin renglón no es laborable** (todo lo trabajado ese día es extra). `horas_semana` es salida menos entrada, sin descontar almuerzo.
- **Menú**: Empleados > Configuración > Jornadas de trabajo (`hr.group_hr_manager` edita, `hr.group_hr_user` lee); el puesto muestra su jornada.
- **Manda Enterprise**, igual que los niveles de puesto: en Community (`payment_order_role = solicitante`) es un espejo de solo lectura (crear/editar/borrar la jornada, sus días o asignarla a un puesto da error); solo la sincronización lo escribe, con el contexto `construtec_jornada_sync`. La trae `res.company._sync_jornadas()` dentro de "Sincronizar ahora" de empleados (después de los niveles) con `fetch_jornadas()`; empareja puestos **por nombre**, reemplaza los días solo si cambiaron y un puesto sin jornada en Enterprise queda sin jornada. Si Enterprise no tiene el catálogo no toca nada. Solo Community tiene esa sincronización (Enterprise no la necesita).
- Probado en `community_test_2311` (candado, sincronización idempotente, cambios, puestos sin jornada, sin catálogo) y `enterprise_test_2311` (alta, restricciones, intervalo por día).


## Sincronización con Community: Enterprise no jala ni empuja (2026-12-01)

Community es quien jala de Enterprise; Enterprise no empuja nada hacia Community. En Community el módulo (1.38.0) ganó el marco `construtec.sync.task` (una tarea con cron por dato, orden por dependencia, reintento y cursor por `write_date`), y ese marco **no se portó aquí**: todas sus tareas quedarían «no aplica» y esta copia del módulo ni siquiera tiene la parte que jala (jornadas, niveles, usuarios, distribución). Lo que sí se portó (1.37.1):

- El asistente de cotización ya no crea filas en `construtec.materials.vendor.mirror` y el campo «Proveedor Sugerido» no permite «Crear» (ese catálogo dejó de llenarse en todo el proyecto; lo que ya tiene se conserva).
- `construtec_sat_catalog_sync_19` 1.2.0 (sin cron propio; ver su CLAUDE.md).

**Lo que Enterprise sirve a Community** (consultas de solo lectura, verificadas en una copia local): `construtec.sat.document` (compras) y `res.partner` (clientes, etiqueta «Clientes», proveedores de un Documento SAT) por cursor `write_date`+`id`, `hr.employee` por cursor más sus cambios de cargo (`version_ids.write_date`) y de banco (`bank_account_ids.write_date`), todo con `active_test=False` para que lleguen los archivados. `write_date` no tiene índice en esas tablas; con ~15 000 documentos SAT, ~2 000 contactos y ~100 empleados cada consulta tarda menos de 0,1 s — si los documentos crecen a cientos de miles, conviene un índice.

## Costo real de una requisición: el MAYOR entre facturado y pagado (2026-12-04, módulo v19.0.1.39.0 en Community, 19.0.1.38.0 en Enterprise)
- `costo_real` = `max(costo_facturas, costo_pagos) + costo_traslados`. **El monto pedido (`monto`) nunca cuenta**: una requisición es dinero pedido, no un costo; si no hay facturas ni pagos, el costo es 0.
  Antes era "facturas si las hay, si no pagos". `costo_facturas` es la base SIN IVA y `costo_pagos` lleva IVA: si ambos existen, normalmente gana el pago (queda incluido el IVA); es la regla pedida, a revisar si estorba.
- Migración `19.0.1.39.0` (Community) / `19.0.1.38.0` (Enterprise): recalcula `costo_real` de todas las requisiciones y, por dependencia, los costos de los tickets. Las tres copias del módulo ya no son idénticas: se editó cada una.

### 2026-12-08: Compras decide traslado o compra (no el jefe de técnicos)
La casilla «Bodega» (`de_bodega`) de las líneas de Materiales ya no se muestra en Community (`column_invisible="not parent.es_procesador"`): el jefe solo pide lo que necesita. En Enterprise, Compras la marca por línea mientras la Orden está en Borrador o En compras, y luego usa «Revisar existencias». Una vez revisada la línea (`bodega_revisada`) ya no se cambia (`write()` de la línea). Las líneas que llegan de Community vienen sin marca, es decir, todo se trata como compra hasta que Compras decida.

## Facturas compartidas entre requisiciones (2026-12-19)

**Regla de liquidación (2026-12-19, pedido del usuario):** una factura compartida solo se liquida cuando los pagos de TODAS las requisiciones que la usan suman el total por pagar de la factura; entonces se liquidan todas juntas. Viáticos/Materiales: `action_conciliar()` valida el grupo (`_grupo_liquidacion_factura_compartida`, `_verificar_pagos_completos_grupo`: todas aplicadas y pagos confirmados >= saldo) y liquida a todas con el contexto `liquidacion_grupal`. Pago Directo: `_sync_pagos_nativos()` liquida cuando la factura queda pagada por completo (ya no por requisición).

Una misma factura puede estar en varias requisiciones vivas (viáticos, materiales y pago directo) mientras tenga saldo pendiente; solo se bloquea si ya está pagada. **No se quitó ninguna columna ni campo existente.**
- **Una sola lista para el usuario**: `factura_todas_ids` (con `inverse`) reemplaza a `factura_ids` en la vista. Al agregar una factura libre la reclama (`payment_order_id`); si ya está en otra requisición viva queda en `factura_compartida_ids` (M2M, tabla `account_payment_order_factura_compartida_rel`) sin que el usuario lo vea. Quitarla hace lo inverso (si era la dueña, la siguiente requisición que la comparte pasa a ser la dueña). En la factura, `payment_order_compartida_ids` muestra todas las requisiciones que la usan. En Enterprise, `construtec_account_19` hace lo mismo con Documentos SAT (`sat_document_compartido_ids`, `payment_order_compartido_ids`).
- `action_conciliar()` (viáticos/materiales): con factura compartida cada requisición cruza solo hasta el monto de sus pagos (exige el pago confirmado); la diferencia va a la Cuenta de Ajuste. Pago Directo ya topaba así.
- Costos de ticket (`costo_facturas`/`facturas_con_iva`) y `diferencia_conciliacion` reparten la factura por monto (`_fraccion_factura()`).
- **Pagar desde la factura** (`models/account_payment_register.py`, vista en `account_move_views.xml`): si la factura está en más de una requisición de Pago Directo `aprobado`, el asistente exige elegir a cuál se vincula el pago (campo «Requisición de Pago»); sin elegirla no se registra. Con una sola opción se asigna sola. `_sync_pagos_nativos()` solo cuenta los pagos atribuidos a la requisición (conciliados con sus facturas) cuando la factura es compartida.
- Un «lote» automático (reparto al dividir) se construyó y se retiró el mismo día por decisión del usuario; nunca se desplegó.

## Holding y envío de contactos por NIT sin duplicar (2026-12-23)

- `res.partner.holding_id` (Many2one, etiqueta «Holding», solo para agrupar; **se asigna en Community y viaja a Enterprise**, Community manda). Vive en este módulo compartido para existir en las dos ediciones.
- **Cola de envío** (`_encolar_envio_a_enterprise`): una EMPRESA nueva con NIT comparable (sin «CF», sin prefijo «GT», sin guiones) o un contacto ya vinculado cuyo Holding cambió queda `partner_sync_state='pendiente'`; la hace efectiva `_cron_retry_partner_sync` (tarea «contactos_envio») o el botón de reintento. Nunca hay llamada de red dentro de `create()`/`write()`. Un contacto que llegó por el jale (`enterprise_partner_ref`) no se encola, así el jale no provoca envíos de vuelta.
- **Anti-duplicados** (Enterprise: `sync_partner_from_community`, idempotente): con `ref` actualiza ese contacto; sin `ref` busca por NIT normalizado (incluye archivados, solo contactos raíz) y LIGA el existente sin tocar sus datos; solo si no existe lo crea. El candado por NIT va en una conexión aparte y la búsqueda+creación en una transacción nueva: Odoo corre en REPEATABLE READ y un candado tomado en la misma transacción no deja ver lo que el otro acaba de crear (lo encontró la prueba de 12 llamadas simultáneas: con el candado en la misma transacción se crearon 3). Community no liga un id de Enterprise que ya tenga OTRO contacto local (queda en `error`), y el jale ADOPTA un contacto local sin vincular con el mismo NIT en vez de crear uno nuevo.
- Un Holding sin vínculo se envía primero; sin NIT no se puede enviar y el hijo queda en error con un mensaje claro. Un Holding vacío al ligar por NIT un contacto existente NO borra el Holding que Enterprise ya tuviera.
- Despliegue: **Enterprise primero** (Community llama a `sync_partner_from_community`, que antes no existía allá).

## Pago Directo sin factura (anticipo a contratista) - 2026-12-30

Pedido del usuario: los contratistas piden anticipos por trabajos a realizar, sin factura, y se pagan como Pago Directo. **No se usa el tipo Anticipo**: el Pago Directo ahora admite no tener factura al solicitarse.

- **Community**: si la requisición no tiene facturas vinculadas, aparece el campo **Monto** (obligatorio en Community) y `action_submit()` exige factura **o** monto. `_prepare_sync_vals()` envía `monto` solo en ese caso (con facturas sigue sin viajar). La aprobación por umbral usa ese monto cuando no hay líneas (`_check_is_approver_for_amount()`).
- **Enterprise**: "Crear Pago" (`action_crear_pago()`) paga el Monto a la **cuenta por pagar del contratista** (sin cuenta de anticipo). La requisición queda **Aprobada** (no Aplicada) y **no se liquida** hasta que llegue la factura: al vincularla (`factura_ids`/documento SAT) y pulsar "Liquidar", el motor de siempre netea pago contra factura (exacto, sin cuenta de ajuste). Pago mayor a la factura: error de siempre ("el monto excede el saldo").
- Verificado 2026-12-30 en `flota_enterprise` y `flota_community`: solicitar sin factura, pagar (210101), Liquidar sin factura bloqueado con mensaje claro, segundo pago bloqueado, factura de igual monto -> Liquidado con asiento. Community: sin monto ni factura bloquea; con monto envía y viaja `monto`.
- Ojo: `helpdesk.ticket.costo_total` suma `payment_order_ids.monto`; un pago directo sin factura ahora tiene `monto` > 0 (antes siempre 0), y al llegar la factura el monto se queda: revisar el costo del ticket si se ve doblado.
