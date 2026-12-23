import logging
import re

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import ValidationError

from .account_payment_order import _resolve_employee_for_partner
from ..tools.enterprise_sync_api import (
    EnterpriseSyncError, create_partner_in_enterprise, set_partner_contrata_in_enterprise,
    sync_partner_in_enterprise,
)

_logger = logging.getLogger(__name__)

CATEGORIA_EMPLEADOS = 'Empleados'
CATEGORIA_PROVEEDORES = 'Proveedores'
CATEGORIA_CLIENTES = 'Clientes'
CATEGORIA_CONTRATA = 'Contrata'


def _construtec_tag_names_for(customer_rank, es_proveedor_sat, is_employee):
    """Nombres de `res.partner.category` que le tocan a un contacto, derivados 100% de
    campos/datos reales - nunca etiquetado manual (decisión explícita del usuario, 2026-09-03).
    Un contacto puede calificar para más de uno a la vez (ej. un empleado que también es
    proveedor). Reutilizada tanto por `ResPartner._apply_construtec_tags()` (Enterprise, sobre
    sus propios contactos) como por `res.company._sync_partners_from_enterprise()` (Community,
    sobre los valores YA recibidos en el payload del pull).

    **Proveedor ya NO usa `supplier_rank`** (corrección explícita del usuario, 2026-09-29):
    `es_proveedor_sat` es un Boolean que indica si el contacto tiene al menos un Documento SAT
    de compra real (`construtec.sat.document`, `direction='recibida'` o `tipo_dte='FESP'`) - ver
    `ResPartner._apply_construtec_tags()` (Enterprise) y `fetch_partners()` (el cálculo que
    Community recibe ya resuelto, `tools/enterprise_sync_api.py`). `supplier_rank` podía subir
    por motivos que no son un Documento SAT real (ej. una factura de proveedor capturada a mano
    en Enterprise, sin pasar por la bandeja de Documentos SAT) - ya no califica por sí solo.
    Cliente sigue usando `customer_rank > 0` sin cambios - el usuario solo corrigió Proveedores."""
    names = []
    if is_employee:
        names.append(CATEGORIA_EMPLEADOS)
    if customer_rank and customer_rank > 0:
        names.append(CATEGORIA_CLIENTES)
    if es_proveedor_sat:
        names.append(CATEGORIA_PROVEEDORES)
    return names


class ResPartner(models.Model):
    _inherit = 'res.partner'

    enterprise_partner_ref = fields.Integer(
        string='ID en Enterprise', index=True,
        help='El id real de este contacto en Enterprise - clave de upsert usada por '
             '_sync_partners_from_enterprise() (res.company). NUNCA un id local de este '
             'registro en Community - no confundir con el id propio de este registro. Vacío '
             'en cualquier contacto que no llegó por esa sincronización (la inmensa mayoría '
             'en Enterprise, donde este campo nunca se usa).')

    holding_id = fields.Many2one(
        'res.partner', string='Holding', index=True, copy=False,
        domain="[('is_company', '=', True)]",
        help='Contacto dueño del grupo (por ejemplo, la marca que vende franquicias). Solo sirve '
             'para agrupar contactos; no cambia direcciones, NIT ni la facturación. Se asigna en '
             'Community y viaja a Enterprise (Community manda).')

    @api.constrains('holding_id')
    def _check_holding_recursion(self):
        if self._has_cycle('holding_id'):
            raise ValidationError(self.env._('Un Holding no puede depender de sí mismo, ni de forma indirecta.'))

    # ---- NIT: comparación para no duplicar contactos entre Community y Enterprise ----

    @api.model
    def _nit_normalizado(self, vat):
        """NIT sin guiones/espacios/puntos y en mayúsculas, sin prefijo de país «GT». Vacío si no es un NIT
        comparable: sin NIT o «CF» (consumidor final), que no identifica a nadie."""
        nit = re.sub(r'[^0-9A-Z]', '', (vat or '').upper())
        if nit.startswith('GT') and len(nit) > 2:
            nit = nit[2:]
        return '' if nit in ('', 'CF') else nit

    @api.model
    def _buscar_por_nit(self, vat):
        """Contactos RAÍZ (sin padre), activos o archivados, cuyo NIT normalizado coincide con `vat`.
        Orden determinista: activos primero y luego el id más bajo - dos corridas siempre escogen el mismo."""
        nit = self._nit_normalizado(vat)
        if not nit:
            return self.browse()
        self.env.cr.execute("""
            SELECT id FROM res_partner
             WHERE parent_id IS NULL AND vat IS NOT NULL
               AND regexp_replace(regexp_replace(upper(vat), '[^0-9A-Z]', '', 'g'), '^GT(?=.)', '') = %s
             ORDER BY active DESC, id ASC""", (nit,))
        return self.browse([r[0] for r in self.env.cr.fetchall()])

    partner_sync_state = fields.Selection(
        [('pendiente', 'Pendiente'), ('enviado', 'Enviado'), ('error', 'Error')],
        string='Sincronización a Enterprise', copy=False,
        help='Solo aplica a contactos creados aquí explícitamente para sincronizarse hacia '
             'Enterprise (ej. desde "Crear Contacto" en la interfaz de chat del Contact '
             'Center, ver construtec_contact_center_base_19::action_create_contact()) - un '
             'contacto normal creado a mano en Contactos se queda sin valor aquí, nunca se '
             'empuja solo (a diferencia de hr.employee, que si sincroniza cualquier alta).')
    partner_sync_error = fields.Char(string='Detalle del Error de Sincronización', copy=False)

    es_contrata = fields.Boolean(
        string='Es contrata', compute='_compute_es_contrata', inverse='_inverse_es_contrata',
        help='Este contacto es una "contrata" (proveedor que subcontrata trabajo). Es solo la '
             'etiqueta "Contrata" de Contactos con un check: marcarlo la agrega, desmarcarlo la '
             'quita. Community es quien manda - cada cambio de esta etiqueta se envía a Enterprise.')
    contrata_sync_state = fields.Selection(
        [('pendiente', 'Pendiente'), ('enviado', 'Enviado'), ('error', 'Error')],
        string='Sincronización de "Contrata"', copy=False,
        help='Estado del último envío de la etiqueta "Contrata" hacia Enterprise. Pendiente = el '
             'contacto todavía no existe allá (se envía en cuanto se cree); Error = se reintenta '
             'solo cada 30 minutos.')
    contrata_sync_error = fields.Char(string='Detalle del Error ("Contrata")', copy=False)

    # --- etiqueta "Contrata" (Community manda hacia Enterprise) --------------------------------

    @api.model
    def _get_contrata_category(self):
        """La etiqueta "Contrata": busca una existente por nombre (sin distinguir mayúsculas, por si
        ya se había creado a mano) y si no, la crea."""
        Category = self.env['res.partner.category'].sudo()
        return Category.search([('name', '=ilike', CATEGORIA_CONTRATA)], limit=1) \
            or Category.create({'name': CATEGORIA_CONTRATA})

    def _es_contrata_actual(self):
        self.ensure_one()
        return any((c.name or '').strip().lower() == CATEGORIA_CONTRATA.lower()
                   for c in self.category_id.sudo())

    @api.depends('category_id')
    def _compute_es_contrata(self):
        for partner in self:
            partner.es_contrata = partner._es_contrata_actual()

    def _inverse_es_contrata(self):
        """El check solo agrega/quita la etiqueta (con sudo: un jefe de técnicos normalmente no puede
        escribir Contactos); el envío a Enterprise lo dispara `write()` al cambiar la etiqueta, venga
        del check o de editar las etiquetas a mano."""
        category = self._get_contrata_category()
        for partner in self:
            quiere = partner.es_contrata
            if quiere and not partner._es_contrata_actual():
                partner.sudo().write({'category_id': [(4, category.id)]})
            elif not quiere and partner._es_contrata_actual():
                partner.sudo().write({'category_id': [(3, category.id)]})

    @api.model_create_multi
    def create(self, vals_list):
        partners = super().create(vals_list)
        if not self.env.context.get('skip_partner_push'):
            partners._encolar_envio_a_enterprise()
        return partners

    def _envio_a_enterprise_activo(self):
        company = self.env.company
        return company.payment_order_role == 'solicitante' and company.payment_order_sync_enabled

    def _encolar_envio_a_enterprise(self, cambio_holding=False):
        """Deja en cola ('pendiente') el envío a Enterprise de los contactos que lo necesitan; NUNCA hace la
        llamada de red aquí (el cron/el botón la hacen). Aplica a:
        - una EMPRESA nueva con NIT comparable que todavía no está vinculada (sin `enterprise_partner_ref`):
          Enterprise la liga por NIT si ya existe, o la crea si no;
        - un contacto ya vinculado al que le cambió el Holding.
        Un contacto que llegó DESDE Enterprise (con `enterprise_partner_ref`) y no cambió de Holding no se
        encola, así que el jale nunca dispara un envío de vuelta."""
        if not self._envio_a_enterprise_activo():
            return
        for partner in self.sudo().with_context(skip_partner_push=True):
            if partner.enterprise_partner_ref:
                if cambio_holding and partner.partner_sync_state != 'pendiente':
                    partner.write({'partner_sync_state': 'pendiente', 'partner_sync_error': False})
            elif (partner.is_company and not partner.parent_id and partner._nit_normalizado(partner.vat)
                  and partner.partner_sync_state not in ('pendiente', 'enviado')):
                partner.write({'partner_sync_state': 'pendiente', 'partner_sync_error': False})

    def write(self, vals):
        antes = {}
        if 'category_id' in vals and not self.env.context.get('skip_contrata_push'):
            antes = {partner.id: partner._es_contrata_actual() for partner in self}
        res = super().write(vals)
        if not self.env.context.get('skip_partner_push') and (
                'holding_id' in vals or 'vat' in vals or 'is_company' in vals):
            self._encolar_envio_a_enterprise(cambio_holding='holding_id' in vals)
        if antes:
            self.filtered(
                lambda p: p._es_contrata_actual() != antes.get(p.id))._push_contrata_to_enterprise()
        return res

    def _push_contrata_to_enterprise(self):
        """Envía a Enterprise el estado ACTUAL de la etiqueta "Contrata" de cada contacto (no el
        cambio: así un reintento siempre manda lo vigente). Solo en una instalación Solicitante con
        la sincronización encendida. Un contacto sin `enterprise_partner_ref` (todavía no existe
        allá) queda 'pendiente' y se envía en cuanto `_push_new_partner_to_enterprise()` le crea su
        copia. Nunca rompe el guardado: un fallo queda en `contrata_sync_state='error'` y el cron
        lo reintenta."""
        company = self.env.company
        if company.payment_order_role != 'solicitante' or not company.payment_order_sync_enabled:
            return
        for partner in self.sudo().with_context(skip_contrata_push=True):
            if not partner.enterprise_partner_ref:
                partner.write({
                    'contrata_sync_state': 'pendiente',
                    'contrata_sync_error': self.env._(
                        'El contacto todavía no existe en Enterprise; se enviará cuando se cree allá.'),
                })
                continue
            try:
                set_partner_contrata_in_enterprise(
                    company.payment_order_sync_url, company.payment_order_sync_db,
                    company.payment_order_sync_login, company.payment_order_sync_api_key,
                    partner.enterprise_partner_ref, partner._es_contrata_actual())
            except EnterpriseSyncError as exc:
                _logger.warning('Error enviando "Contrata" del contacto %s a Enterprise: %s',
                                partner.id, exc)
                partner.write({'contrata_sync_state': 'error', 'contrata_sync_error': str(exc)})
            else:
                partner.write({'contrata_sync_state': 'enviado', 'contrata_sync_error': False})

    def set_contrata_from_community(self, es_contrata):
        """Método whitelisted, llamado vía XML-RPC desde una instalación Solicitante (ver
        `set_partner_contrata_in_enterprise()`): agrega o quita la etiqueta "Contrata" de ESTE
        contacto. Solo toca esa etiqueta (nunca otros campos) y no la vuelve a empujar a ningún lado
        (`skip_contrata_push`)."""
        partner = self.sudo().exists()
        if not partner:
            raise ValueError('El contacto no existe en Enterprise.')
        category = self._get_contrata_category()
        partner.with_context(skip_contrata_push=True).write(
            {'category_id': [(4, category.id)] if es_contrata else [(3, category.id)]})
        return True

    def _push_new_partner_to_enterprise(self):
        """Crea este contacto (que todavía NO existe en Enterprise - sin `enterprise_partner_ref`)
        allá. A diferencia de `hr.employee._create_employee_in_enterprise()` (que sincroniza
        CUALQUIER alta de empleado), esto nunca se llama automáticamente desde `create()` - un
        contacto se crea por muchísimos motivos normales en Odoo (proveedores, direcciones de
        entrega, contactos de prueba) y no todos deben viajar a Enterprise. Los llamadores
        explícitos (ej. `contact.conversation.action_create_contact()`) deciden cuándo
        corresponde.

        Manda solo `name`/`phone` - un contacto que llega por este camino (ej. desde una
        conversación de WhatsApp) no tiene más datos que esos todavía; el resto se completa a
        mano en Enterprise después, igual que cualquier otro contacto nuevo. NUNCA `mobile` -
        `res.partner` en este Odoo 19 no tiene ese campo (solo `phone`), mismo gotcha ya
        documentado en este módulo para `hr.employee`/`res.partner.mobile`.

        Bug real de producción (2026-09-24): la primera versión de este método usaba
        `self.ensure_one()` - pero tanto `action_retry_partner_sync()` como
        `_cron_retry_partner_sync()` lo llaman sobre un recordset que puede tener CUALQUIER
        cantidad de contactos en error (0, 1, o varios) - con 0 (el caso normal, cuando no hay
        nada pendiente) o 2+, `ensure_one()` truena con `ValueError: Expected singleton`,
        tumbando el cron entero cada vez que corre. Mismo patrón que ya usa correctamente
        `hr.employee._sync_personal_data_to_enterprise()` (un `for` sobre `self`, nunca
        `ensure_one()`) - se replica aquí."""
        # 2026-12-23: ahora también lo usa la cola automática de contactos con NIT y el envío del Holding
        # (ver `_encolar_envio_a_enterprise`). Reglas para NO duplicar nunca:
        #  - con `enterprise_partner_ref` se actualiza ESE contacto (nunca se crea otro);
        #  - sin ref y con NIT, Enterprise busca por NIT (serializado con un candado) y liga el que ya existe;
        #  - la copia solo se liga si ese id de Enterprise no lo tiene ya OTRO contacto de aquí.
        company = self.env.company
        if company.payment_order_role != 'solicitante' or not company.payment_order_sync_enabled:
            return
        for partner in self:
            partner = partner.sudo()
            try:
                vals = {'name': partner.name, 'phone': partner.phone or False}
                if partner._nit_normalizado(partner.vat):
                    vals.update({'vat': partner.vat, 'is_company': partner.is_company})
                if partner.holding_id:
                    holding = partner.holding_id
                    if not holding.enterprise_partner_ref and not self.env.context.get('holding_depth'):
                        holding.with_context(holding_depth=1)._push_new_partner_to_enterprise()
                    if not holding.enterprise_partner_ref:
                        raise EnterpriseSyncError(self.env._(
                            'El Holding «%s» todavía no existe en Enterprise (necesita NIT para enviarse). '
                            'Envíelo primero.', holding.name))
                    vals['holding_ref'] = holding.enterprise_partner_ref
                else:
                    vals['holding_ref'] = 0
                resultado = sync_partner_in_enterprise(
                    company.payment_order_sync_url, company.payment_order_sync_db,
                    company.payment_order_sync_login, company.payment_order_sync_api_key,
                    partner.enterprise_partner_ref or False, vals)
                new_ref = resultado['id']
                if not partner.enterprise_partner_ref:
                    otro = self.with_context(active_test=False).sudo().search(
                        [('enterprise_partner_ref', '=', new_ref), ('id', '!=', partner.id)], limit=1)
                    if otro:
                        raise EnterpriseSyncError(self.env._(
                            'Ya existe en Enterprise (id %(ref)s) y ya está vinculado al contacto «%(otro)s» '
                            'de aquí. No se vinculó para no duplicar; revise cuál de los dos contactos sobra.',
                            ref=new_ref, otro=otro.display_name))
            except EnterpriseSyncError as exc:
                _logger.warning('Error enviando el contacto %s a Enterprise: %s', partner.id, exc)
                partner.with_context(skip_partner_push=True).write(
                    {'partner_sync_state': 'error', 'partner_sync_error': str(exc)})
            else:
                era_nuevo = not partner.enterprise_partner_ref
                partner.with_context(skip_partner_push=True).write({
                    'enterprise_partner_ref': new_ref,
                    'partner_sync_state': 'enviado', 'partner_sync_error': False,
                })
                if era_nuevo:
                    partner.message_post(body=self.env._(
                        'Contacto creado en Enterprise.') if resultado.get('created') else self.env._(
                        'Vinculado al contacto que ya existía en Enterprise (mismo NIT); no se creó otro.'))
                if partner._es_contrata_actual():
                    partner._push_contrata_to_enterprise()

    def action_retry_partner_sync(self):
        self.filtered(lambda p: p.partner_sync_state in ('error', 'pendiente'))._push_new_partner_to_enterprise()

    @api.model
    def _cron_retry_partner_sync(self):
        # Sin filtrar por `company_id.payment_order_role` a propósito - `company_id` en
        # res.partner casi siempre está vacío para un contacto genérico (ej. uno creado desde
        # el Contact Center, que nunca se le asigna compañía), así que ese filtro nunca
        # encontraba nada (otro síntoma del mismo bug real de arriba). El chequeo de rol/company
        # que de verdad importa ya lo hace `_push_new_partner_to_enterprise()` internamente
        # (`self.env.company`, la compañía de ejecución del cron, no la del contacto).
        self.search([('partner_sync_state', 'in', ('error', 'pendiente'))], order='id', limit=200)._push_new_partner_to_enterprise()
        self.search([('contrata_sync_state', '=', 'error')])._push_contrata_to_enterprise()

    # Campos que `create_partner_from_community()` acepta - una fuga de la API Key de
    # integración nunca puede crear un contacto con más que esto (ej. asignarle rangos de
    # cliente/proveedor "reales" con permisos de facturación, o vincularlo a otra compañía).
    @api.model
    def sync_partner_from_community(self, ref, vals):
        """Lado Enterprise (llamado por XML-RPC desde Community): crea, LIGA o actualiza un contacto SIN
        duplicar. Método idempotente - se puede llamar las veces que sea con lo mismo y deja un único contacto:
        - `ref` (id real en Enterprise) -> se actualiza ese contacto (solo el Holding; nunca otros datos);
        - sin `ref` y con NIT comparable -> se busca por NIT (ignora guiones/mayúsculas/«GT», incluye
          archivados) bajo un candado por NIT, así dos llamadas simultáneas no crean dos contactos; si existe
          se liga ese y NO se tocan sus datos;
        - si no existe, se crea (solo `name`/`phone`/`vat`/`is_company`, lista blanca, igual que
          `create_partner_from_community`).
        `holding_ref`: id del Holding en Enterprise (0 = sin Holding). Al ligar por NIT un contacto que ya
        existía, un Holding vacío NO borra el que Enterprise ya tuviera. Devuelve `{'id', 'created'}`."""
        vals = vals or {}
        nit = self._nit_normalizado(vals.get('vat'))
        # Odoo trabaja en REPEATABLE READ: la foto de la base se toma en la primera consulta de la transacción,
        # ANTES de esperar un candado. Un candado tomado en la misma transacción haría que quien espera NO vea el
        # contacto que el otro acaba de crear (bug real encontrado en la prueba de 8 llamadas simultáneas: se
        # crearon 3 contactos). Por eso: el candado va en una conexión APARTE, y la búsqueda+creación en una
        # transacción NUEVA (foto tomada ya con el candado en la mano) que se confirma ANTES de soltarlo.
        lock_key = 'construtec_nit_' + nit if (nit and not ref) else None
        with self.pool.cursor() as lock_cr:
            try:
                if lock_key:
                    lock_cr.execute('SELECT pg_advisory_lock(hashtext(%s))', (lock_key,))
                with self.pool.cursor() as work_cr:
                    work_env = api.Environment(work_cr, SUPERUSER_ID, {})
                    return work_env['res.partner']._sync_partner_from_community_locked(ref, vals)
            finally:
                if lock_key:
                    lock_cr.execute('SELECT pg_advisory_unlock_all()')

    def _sync_partner_from_community_locked(self, ref, vals):
        holding_ref = vals.get('holding_ref')
        clean = {k: v for k, v in vals.items()
                 if k in ('name', 'phone', 'vat', 'is_company') and v}
        Partner = self.sudo().with_context(active_test=False)
        partner = Partner.browse(int(ref)).exists() if ref else Partner.browse()
        if ref and not partner:
            raise ValueError('El contacto no existe en Enterprise (id %s).' % ref)
        created = False
        if not partner:
            if Partner._nit_normalizado(clean.get('vat')):
                partner = Partner._buscar_por_nit(clean.get('vat'))[:1]
            if not partner:
                if not clean.get('name'):
                    raise ValueError('Falta el nombre del contacto.')
                clean['customer_rank'] = 1
                partner = Partner.create(clean)
                partner._apply_construtec_tags()
                created = True
        if holding_ref is not None and (ref or created or holding_ref):
            holding = Partner.browse(int(holding_ref)).exists() if holding_ref else Partner.browse()
            if holding_ref and not holding:
                raise ValueError('El Holding no existe en Enterprise (id %s).' % holding_ref)
            if holding.id != partner.holding_id.id:
                partner.write({'holding_id': holding.id or False})
        return {'id': partner.id, 'created': created}

    PARTNER_FROM_COMMUNITY_ALLOWED_FIELDS = ('name', 'phone')

    def create_partner_from_community(self, vals):
        """Método whitelisted, llamado vía XML-RPC desde una instalación Solicitante (ver
        `create_partner_in_enterprise()` en `tools/enterprise_sync_api.py`) para crear un
        contacto NUEVO aquí a partir de uno creado en Community (ej. "Crear Contacto" desde
        una conversación de WhatsApp del Contact Center, sin equivalente todavía en ese
        contacto del lado de Enterprise).

        Solo acepta los campos de `PARTNER_FROM_COMMUNITY_ALLOWED_FIELDS` - cualquier otra
        clave en `vals` se ignora en silencio, mismo criterio que `create_employee_from_community`
        (Enterprise, `construtec_hr_employee_19`) para su propia lista blanca. Fuerza
        `customer_rank=1` del lado del servidor (nunca confía en lo que mande el llamador) -
        un contacto que escribe por WhatsApp es, por definición de este flujo, un prospecto/
        cliente, así que se etiqueta "Clientes" de inmediato vía `_apply_construtec_tags()`."""
        clean_vals = {k: v for k, v in (vals or {}).items()
                      if k in self.PARTNER_FROM_COMMUNITY_ALLOWED_FIELDS and v}
        if not clean_vals.get('name'):
            raise ValueError('Falta el nombre del contacto.')
        clean_vals['customer_rank'] = 1
        partner = self.sudo().create(clean_vals)
        partner._apply_construtec_tags()
        return partner.id

    def _apply_construtec_tags(self):
        """Autoetiquetado local (Empleados/Proveedores/Clientes) desde datos reales -
        idempotente y ADITIVO ÚNICAMENTE: nunca quita una etiqueta ya puesta, ni siquiera si
        el contacto deja de calificar después - simplificación aceptada explícitamente, ver el
        plan de esta feature. Corre en ambas ediciones sin distinción de rol (mismo criterio ya
        documentado en este módulo para Solicitante/Procesador) - en Community, los contactos
        locales normalmente tienen customer_rank=0 y nunca tienen Documento SAT propio, así que
        esto es esencialmente no-op salvo para contactos creados a mano ahí.

        `construtec.sat.document` (Proveedor real) solo existe en Enterprise
        (`construtec_account_19`) - este archivo es COMPARTIDO con Community (no depende de ese
        módulo), así que nunca se referencia el modelo directo, solo se consulta si está
        registrado (`in self.env`) - en Community esa consulta simplemente no corre, y ningún
        contacto califica como Proveedor por este camino ahí (ya no era su fuente de verdad de
        todas formas, ver _sync_partners_from_enterprise())."""
        Category = self.env['res.partner.category'].sudo()
        proveedor_ids = set()
        if 'construtec.sat.document' in self.env:
            documentos = self.env['construtec.sat.document'].sudo().search([
                ('partner_id', 'in', self.ids),
                '|', ('direction', '=', 'recibida'), ('tipo_dte', '=', 'FESP'),
            ])
            proveedor_ids = set(documentos.partner_id.ids)
        for partner in self:
            names = _construtec_tag_names_for(
                partner.customer_rank, partner.id in proveedor_ids, partner.employee)
            if not names:
                continue
            existing_names = set(partner.category_id.mapped('name'))
            missing = [name for name in names if name not in existing_names]
            if not missing:
                continue
            categories = Category.browse()
            for name in missing:
                category = Category.search([('name', '=', name)], limit=1)
                if not category:
                    category = Category.create({'name': name})
                categories |= category
            partner.write({'category_id': [(4, cat.id) for cat in categories]})

    @api.model
    def _cron_apply_construtec_tags(self):
        self.sudo().search([])._apply_construtec_tags()

    # No se crea un campo nuevo para el puesto - `function` ("Job Position") ya existe de serie
    # en res.partner (base) y está disponible tanto en Community como en Enterprise. Se
    # redeclara aquí con compute+store para que se autocomplete desde el hr.employee vinculado;
    # `readonly=False` (mismo patrón que `crm.lead.function`, ver `..\odoo\addons\crm\models\
    # crm_lead.py`) para que un usuario todavía pueda corregirlo a mano si hiciera falta - solo
    # se recalcula cuando cambia una dependencia real (el hr.employee vinculado), nunca pisa un
    # valor manual de un contacto que NO es empleado (employee_ids vacío nunca dispara el compute).
    function = fields.Char(compute='_compute_employee_job_info', compute_sudo=True, store=True,
                            readonly=False)
    employee_department_id = fields.Many2one(
        'hr.department', string='Departamento (Empleado)', compute='_compute_employee_job_info',
        compute_sudo=True, store=True,
        help='Heredado automáticamente del hr.employee vinculado (ver '
             '_resolve_employee_for_partner en account_payment_order.py) - se guarda '
             'aquí, en el Contacto, para que exista incluso donde no se pueda resolver un '
             'hr.employee en vivo (ej. Community, que solo tiene un espejo limitado). Si este '
             'contacto es empleado en más de una compañía, se usa el mismo criterio de '
             'desempate: el hr.employee de la compañía ACTUAL (self.env.company), o si no hay '
             'match, el primero activo - un solo valor por contacto, no uno por compañía '
             '(decisión explícita del usuario: la mayoría de contactos solo tiene un empleo). '
             'No hay un campo nativo de "departamento" en res.partner para reusar - a '
             'diferencia de `function`, este sí es un campo nuevo de este módulo.')

    @api.depends('employee_ids.department_id', 'employee_ids.job_title', 'employee_ids.company_id')
    def _compute_employee_job_info(self):
        """Mismo patrón que `crm.lead._compute_function()` (Odoo core, `..\\odoo\\addons\\crm\\
        models\\crm_lead.py`) para un compute+store+readonly=False: solo pisa `function` si el
        contacto todavía no tenía nada, o si el empleado sí trae un puesto - nunca borra un
        valor puesto a mano en un contacto que dejó de tener empleado. Un contacto que nunca
        tuvo hr.employee vinculado (`employee_ids` vacío, la inmensa mayoría) nunca entra por
        aquí con un `employee` real, así que su `function` jamás se toca."""
        for partner in self:
            employee = _resolve_employee_for_partner(partner, self.env.company)
            partner.employee_department_id = employee.department_id
            if not partner.function or employee.job_title:
                partner.function = employee.job_title or partner.function
