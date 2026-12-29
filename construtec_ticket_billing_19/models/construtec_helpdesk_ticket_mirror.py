# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
from odoo import api, fields, models
from .costos_tabla import desglose_proyecto, desglose_ticket


class ConstructecHelpdeskTicketMirror(models.Model):
    _name = 'construtec.helpdesk.ticket.mirror'
    _description = (
        'Espejo de un Ticket de Helpdesk enviado desde Odoo Community (construtec_helpdesk_'
        'field_service), vía API, cuando su costo_total/etapa cambia. Deliberadamente NO un '
        'documento de negocio real - Community y Enterprise son bases de datos separadas, así '
        'que este modelo solo guarda referencia plana (número/nombre/costo/etapa/cliente en '
        'texto) más un vínculo real a la Factura (`move_id`, un Many2one normal a account.move, '
        'este SÍ un modelo local de esta misma base) que el contable elige a mano. `billing_'
        'state` nunca se escribe manualmente - se deriva 100% del estado real de esa Factura, '
        'para que nunca se desincronice de ella.'
    )
    _order = 'received_date desc'

    number = fields.Char(
        string='No. Ticket', required=True, index=True,
        help='El propio `number` del Ticket en Community - clave de upsert usada por '
             'sync_from_community(). NUNCA un id local de este registro en Enterprise.')
    name = fields.Char(string='Título (Community)')
    ticket_label = fields.Char(
        string='Ticket', compute='_compute_ticket_label', store=True,
        help='"`number`" a secas si el ticket nunca tuvo un título propio distinto (el caso '
             'normal - `name` llega igual a `number` desde Community), o "`number` - `name`" '
             'si sí difieren - mismo criterio que `helpdesk.ticket._compute_display_name()` '
             '(Community). Evita mostrar dos columnas casi siempre idénticas en las listas.')
    costo_plan = fields.Monetary(
        string='Costo por Plan', currency_field='currency_id',
        help='Lo que vale el servicio según el Plan de Servicio del Ticket en Community (tickets '
             'consumidos con recargos × precio por ticket del cliente), tal como llegó en el último '
             'empuje - un espejo, no algo calculado aquí.')
    costo_community = fields.Monetary(
        string='Costo Total de Community', currency_field='currency_id', readonly=True,
        help='Costo Total que calculó Community (con lo que cobra el plan de servicio). Es el que manda.')
    calculo_community = fields.Boolean(readonly=True, help='Este ticket ya recibió el total de Community.')
    costo_total = fields.Monetary(
        string='Costo por Requisiciones de Pago', currency_field='currency_id',
        compute='_compute_costeo_real', store=True,
        help='Costo real de las requisiciones vinculadas (facturas sin IVA o pagos, más traslados), '
             'calculado aquí. Igual a `costo_real`; el nombre se conserva por compatibilidad con lo '
             'que Community empuja. Desde 2026-11-17 ya no es el monto pedido.')
    parent_id = fields.Many2one(
        'construtec.helpdesk.ticket.mirror', string='Ticket padre (proyecto)', index=True,
        ondelete='set null',
        help='Proyecto al que pertenece este ticket en Community (`parent_number`, resuelto por '
             'número). Community lo manda en cada empuje, vacío si no tiene padre.')
    child_ids = fields.One2many(
        'construtec.helpdesk.ticket.mirror', 'parent_id', string='Tickets del proyecto',
        readonly=True)
    es_proyecto = fields.Boolean(compute='_compute_costo_proyecto', store=True)
    costo_proyecto = fields.Monetary(
        string='Costo total del proyecto', currency_field='currency_id',
        compute='_compute_costo_proyecto', store=True,
        help='Costo Total (`costo_general`) del ticket padre + el de todos sus tickets hijos. '
             'Se calcula aquí con los espejos, no viene de Community.')
    costo_real_proyecto = fields.Monetary(
        string='Costo real del proyecto', currency_field='currency_id',
        compute='_compute_costo_proyecto', store=True,
        help='Costo Real (facturas + traslados) del padre + el de sus hijos.')
    plan_proyecto = fields.Monetary(string='Costo por Plan del proyecto', currency_field='currency_id',
                                    compute='_compute_costo_proyecto', store=True)
    intervenciones_proyecto = fields.Monetary(string='Trabajos con costo del proyecto', currency_field='currency_id',
                                              compute='_compute_costo_proyecto', store=True)
    vehiculo_proyecto = fields.Monetary(string='Vehículo del proyecto', currency_field='currency_id',
                                        compute='_compute_costo_proyecto', store=True)
    viaticos_proyecto = fields.Monetary(string='Viáticos del proyecto', currency_field='currency_id',
                                        compute='_compute_costo_proyecto', store=True)
    materiales_proyecto = fields.Monetary(string='Materiales del proyecto', currency_field='currency_id',
                                          compute='_compute_costo_proyecto', store=True)
    pago_directo_proyecto = fields.Monetary(string='Pagos directos del proyecto', currency_field='currency_id',
                                            compute='_compute_costo_proyecto', store=True)
    pagos_proyecto = fields.Monetary(string='Pagos del proyecto', currency_field='currency_id',
                                     compute='_compute_costo_proyecto', store=True)
    facturas_proyecto = fields.Monetary(string='Facturas vinculadas del proyecto', currency_field='currency_id',
                                        compute='_compute_costo_proyecto', store=True)
    traslados_proyecto = fields.Monetary(string='Traslados de bodega del proyecto', currency_field='currency_id',
                                         compute='_compute_costo_proyecto', store=True)
    costos_proyecto_html = fields.Html(string='Costos del proyecto', compute='_compute_costos_proyecto_html',
                                       sanitize=False)
    costos_desglose_html = fields.Html(string='Desglose de costos', compute='_compute_costos_desglose_html',
                                       sanitize=False)
    costo_intervenciones = fields.Monetary(
        string='Trabajos realizados con costos', currency_field='currency_id',
        help='Total de los costos directos (visitas/atenciones) anotadas en el ticket en '
             'Community, tal como llegó en el último empuje (2026-11-05). Ya está incluido en '
             '`costo_general`.')
    costo_vehiculo = fields.Monetary(
        string='Costo de vehículo', currency_field='currency_id',
        help='Costo de transporte del ticket (km del turno x cargo por km, repartido entre los tickets del técnico '
             'ese día), tal como llegó en el último empuje de Community (Flota fase 4, 2026-12-02). Ya está '
             'incluido en `costo_general`.')
    vehiculo_ids = fields.One2many(
        'construtec.helpdesk.ticket.mirror.vehiculo', 'mirror_id', string='Costo de vehículo por día', readonly=True)
    intervention_ids = fields.One2many(
        'construtec.helpdesk.ticket.mirror.intervention', 'mirror_id', string='Trabajos realizados con costos',
        readonly=True)
    costo_general = fields.Monetary(
        string='Costo Total', currency_field='currency_id',
        compute='_compute_costo_general', store=True,
        help='Costo por Plan + costo real de las requisiciones + costos directos. Se calcula aquí con '
             'los datos de Enterprise (desde 2026-11-17 ya no es un valor empujado), así nunca queda '
             'desfasado respecto a las facturas y pagos.')
    # Precio de venta (2026-11-17, F4): margen e IVA los define el ticket en Community y llegan; el monto del
    # margen (si hay porcentaje) y el precio se calculan AQUÍ con el costo de Enterprise.
    margen_porcentaje = fields.Float(
        string='Margen (%)', digits=(16, 2),
        help='Porcentaje de margen definido en el ticket (Community). Si tiene valor, manda.')
    margen_monto = fields.Monetary(
        string='Margen (monto)', currency_field='currency_id', compute='_compute_margen_monto',
        store=True, readonly=False,
        help='Con porcentaje: Costo Total x porcentaje (calculado aquí). Sin porcentaje: el monto fijo '
             'que mandó Community.')
    precio_sin_iva = fields.Monetary(
        string='Precio sin IVA', currency_field='currency_id', compute='_compute_precio', store=True,
        help='Costo Total + margen.')
    iva_monto = fields.Monetary(
        string='IVA (monto)', currency_field='currency_id',
        help='IVA como monto en dinero, digitado en el ticket (Community).')
    precio_total = fields.Monetary(
        string='Precio Total', currency_field='currency_id', compute='_compute_precio', store=True,
        help='Costo Total + margen + IVA.')
    # Costeo real (2026-10-27): calculado AQUÍ desde las requisiciones vinculadas (que ya traen su
    # costo por facturas y traslados), no empujado desde Community - así quien factura ve siempre
    # el costo real actual. Solo cuentan requisiciones Aprobadas/Aplicadas/Liquidadas.
    costo_viaticos = fields.Monetary(
        string='Viáticos', currency_field='currency_id', compute='_compute_costeo_real', store=True,
        help='Costo real (facturado o pagado) de las requisiciones de Viáticos vigentes.')
    costo_materiales = fields.Monetary(
        string='Materiales', currency_field='currency_id', compute='_compute_costeo_real', store=True,
        help='Costo real (facturado o pagado) de las requisiciones de Materiales vigentes.')
    costo_pago_directo = fields.Monetary(
        string='Pagos Directos', currency_field='currency_id', compute='_compute_costeo_real',
        store=True, help='Costo real (facturado o pagado) de las requisiciones de Pago Directo vigentes.')
    costo_pagos = fields.Monetary(
        string='Pagos', currency_field='currency_id', compute='_compute_costeo_real', store=True,
        help='Salida de dinero real de las requisiciones vigentes (pagos en proceso o pagados). Un '
             'anticipo aplicado cuenta como costo provisional.')
    costo_facturas = fields.Monetary(
        string='Facturas Vinculadas', currency_field='currency_id', compute='_compute_costeo_real',
        store=True,
        help='Base SIN IVA de las facturas de proveedor realmente vinculadas a las requisiciones.')
    costo_por_justificar = fields.Monetary(
        string='Por justificar', currency_field='currency_id', compute='_compute_costeo_real',
        store=True,
        help='Pagado menos facturado (con IVA) en las requisiciones que ya tienen facturas. Positivo: '
             'anticipo sin justificar. Negativo: falta pagar.')
    costo_traslados = fields.Monetary(
        string='Traslados de Bodega', currency_field='currency_id', compute='_compute_costeo_real',
        store=True,
        help='Costo de inventario del material que salió de bodega hacia el cliente.')
    costo_real = fields.Monetary(
        string='Costo Real', currency_field='currency_id', compute='_compute_costeo_real', store=True,
        help='Costo real de las requisiciones: por cada una, las facturas (sin IVA) si las tiene, si no '
             'los pagos; más los traslados de bodega. Nunca suma pagos y facturas a la vez. (A '
             'diferencia de Viáticos/Materiales/Pagos Directos, que son lo pedido.)')
    currency_id = fields.Many2one(
        'res.currency', string='Moneda', default=lambda self: self.env.company.currency_id)
    stage_name = fields.Char(string='Etapa (Community)')
    is_closed = fields.Boolean(
        string='Hecho (Community)',
        help='Refleja `helpdesk.ticket.closed` (Community) al momento del último empuje - '
             'un ticket que todavía no está en una etapa Cerrada no debe poder facturarse '
             '(ver el domain de `account.move.ticket_mirror_ids`).')
    partner_name = fields.Char(string='Cliente (Community)')
    analytic_account_id = fields.Many2one(
        'account.analytic.account', string='Cuenta Analítica',
        help='Ubicación del Ticket en Community - relación REAL (no texto): resuelta al '
             'sincronizar vía `analytic_enterprise_ref`, el mismo `account.analytic.account` '
             'de esta base que Community solo espejea - mismo patrón que `account.payment.'
             'order._resolve_analytic_enterprise_ref()` (construtec_account_payment_order_19). '
             'Alimenta la distribución analítica automática de la Factura, ver `account.move.'
             '_compute_ticket_analytic_distribution()`.')
    area_analytic_account_id = fields.Many2one(
        'account.analytic.account', string='Área de Negocio',
        help='Área (cuenta del plan "Área de Negocio") del EQUIPO del ticket en Community '
             '(2026-11-05) - resuelta vía `area_analytic_enterprise_ref`, igual que la Ubicación. '
             'Segundo plan de la distribución analítica de la Factura, ver `account.move.'
             '_compute_ticket_analytic_distribution()`.')
    company_id = fields.Many2one(
        'res.company', string='Compañía', default=lambda self: self.env.company)
    origin_record_id = fields.Integer(
        string='ID en Community', readonly=True, copy=False,
        help='El id real de este Ticket en Community - junto con `origin_base_url`, arma '
             '`community_url`. Nunca se usa para buscar/vincular nada, solo arma un link de '
             'texto clickeable - mismo criterio ya usado por `account.payment.order.'
             'origin_record_id` (construtec_account_payment_order_19).')
    origin_base_url = fields.Char(string='URL de Community', readonly=True, copy=False)
    community_url = fields.Char(
        string='Ver Ticket en Community', compute='_compute_community_url')

    move_id = fields.Many2one(
        'account.move', string='Factura', domain=[('move_type', '=', 'out_invoice')],
        help='La Factura real de este Ticket (uno o varios Tickets pueden compartir la misma '
             'Factura) - la elige el contable a mano mientras arma la factura, para ver el '
             'costo acumulado de los Tickets ya vinculados antes de confirmarla.')
    reconciled_payment_ids = fields.Many2many(
        'account.payment', string='Pagos Conciliados', compute='_compute_reconciled_payment_ids')
    payment_id = fields.Many2one(
        'account.payment', string='Pago', compute='_compute_billing_state', store=True,
        help='El primer pago conciliado contra la Factura, una vez que `billing_state` llega '
             'a "cobrado" - MVP: si hay varios pagos parciales, solo se expone el primero.')
    billing_state = fields.Selection(
        selection=[
            ('no_facturado', 'Sin Facturar'),
            ('facturado', 'Facturado'),
            ('cobrado', 'Cobrado'),
        ],
        string='Estado de Facturación', compute='_compute_billing_state', store=True,
        help='Derivado 100% de `move_id.state`/`move_id.payment_state` - nunca editable a '
             'mano, así nunca se desincroniza de la Factura real.')
    received_date = fields.Datetime(
        string='Última Recepción', default=fields.Datetime.now, readonly=True)
    payment_order_ids = fields.One2many(
        'account.payment.order', 'ticket_mirror_id', string='Requisiciones de Pago', readonly=True,
        help='Las Requisiciones de Pago recibidas de Community que pertenecen a este Ticket.')

    _number_uniq = models.Constraint(
        'unique(number)',
        'Ya existe un Ticket con ese número - sync_from_community() debió actualizarlo, no '
        'crear uno nuevo.',
    )

    @api.depends('payment_order_ids.state', 'payment_order_ids.tipo', 'payment_order_ids.monto',
                 'payment_order_ids.costo_facturas', 'payment_order_ids.costo_traslados',
                 'payment_order_ids.costo_pagos', 'payment_order_ids.costo_real',
                 'payment_order_ids.costo_por_justificar')
    def _compute_costeo_real(self):
        for rec in self:
            vigentes = rec.payment_order_ids.filtered(
                lambda o: o.state in ('en_compras', 'aprobado', 'aplicado', 'liquidado'))
            # 2026-12-04: por tipo se muestra el costo real (facturado o pagado), no el monto pedido.
            rec.costo_viaticos = sum(vigentes.filtered(
                lambda o: o.tipo == 'anticipo_viaticos').mapped('costo_real'))
            rec.costo_materiales = sum(vigentes.filtered(
                lambda o: o.tipo == 'anticipo_materiales').mapped('costo_real'))
            rec.costo_pago_directo = sum(vigentes.filtered(
                lambda o: o.tipo == 'pago_directo').mapped('costo_real'))
            rec.costo_pagos = sum(vigentes.mapped('costo_pagos'))
            rec.costo_facturas = sum(vigentes.mapped('costo_facturas'))
            rec.costo_traslados = sum(vigentes.mapped('costo_traslados'))
            rec.costo_por_justificar = sum(vigentes.mapped('costo_por_justificar'))
            # Cascada por requisición (facturas o pagos), no la suma de bloques.
            rec.costo_real = sum(vigentes.mapped('costo_real'))
            rec.costo_total = rec.costo_real

    @api.depends('costo_plan', 'costo_real', 'costo_intervenciones', 'costo_vehiculo', 'costo_community',
                 'calculo_community')
    def _compute_costo_general(self):
        for rec in self:
            rec.costo_general = rec.costo_community if rec.calculo_community else (
                rec.costo_plan + rec.costo_real + rec.costo_intervenciones + rec.costo_vehiculo)

    @api.depends('costo_general', 'margen_porcentaje')
    def _compute_margen_monto(self):
        for rec in self:
            if rec.margen_porcentaje:
                rec.margen_monto = rec.costo_general * rec.margen_porcentaje / 100.0
            else:
                rec.margen_monto = rec.margen_monto

    @api.depends('costo_general', 'margen_monto', 'iva_monto')
    def _compute_precio(self):
        for rec in self:
            rec.precio_sin_iva = rec.costo_general + rec.margen_monto
            rec.precio_total = rec.precio_sin_iva + rec.iva_monto

    COLUMNAS_PROYECTO = (
        ('costo_plan', 'plan_proyecto'), ('costo_intervenciones', 'intervenciones_proyecto'),
        ('costo_vehiculo', 'vehiculo_proyecto'), ('costo_viaticos', 'viaticos_proyecto'),
        ('costo_materiales', 'materiales_proyecto'), ('costo_pago_directo', 'pago_directo_proyecto'),
        ('costo_pagos', 'pagos_proyecto'), ('costo_facturas', 'facturas_proyecto'),
        ('costo_traslados', 'traslados_proyecto'), ('costo_general', 'costo_proyecto'),
        ('costo_real', 'costo_real_proyecto'))

    @api.depends('costo_plan', 'costo_intervenciones', 'costo_vehiculo', 'costo_viaticos', 'costo_materiales',
                 'costo_pago_directo', 'costo_pagos', 'costo_facturas', 'costo_traslados', 'costo_general', 'costo_real',
                 'child_ids.costo_plan', 'child_ids.costo_intervenciones', 'child_ids.costo_vehiculo',
                 'child_ids.costo_viaticos', 'child_ids.costo_materiales', 'child_ids.costo_pago_directo',
                 'child_ids.costo_pagos', 'child_ids.costo_facturas', 'child_ids.costo_traslados',
                 'child_ids.costo_general', 'child_ids.costo_real')
    def _compute_costo_proyecto(self):
        for rec in self:
            rec.es_proyecto = bool(rec.child_ids)
            for propio, proyecto in self.COLUMNAS_PROYECTO:
                rec[proyecto] = rec[propio] + sum(rec.child_ids.mapped(propio))

    def _costos_conceptos(self):
        return [
            ('Costo por Plan', 'costo_plan', 'plan_proyecto', 0),
            ('Requisiciones de pago', 'costo_real', 'costo_real_proyecto', 0),
            ('Viáticos', 'costo_viaticos', 'viaticos_proyecto', 1),
            ('Materiales', 'costo_materiales', 'materiales_proyecto', 1),
            ('Pagos directos', 'costo_pago_directo', 'pago_directo_proyecto', 1),
            ('Trabajos realizados con costos', 'costo_intervenciones', 'intervenciones_proyecto', 0),
            ('Vehículo', 'costo_vehiculo', 'vehiculo_proyecto', 0),
        ]

    def _compute_costos_desglose_html(self):
        for rec in self:
            rec.costos_desglose_html = desglose_ticket(self.env, rec, rec._costos_conceptos())

    @api.depends('es_proyecto', 'child_ids')
    def _compute_costos_proyecto_html(self):
        for rec in self:
            if not rec.es_proyecto:
                rec.costos_proyecto_html = False
                continue
            rec.costos_proyecto_html = desglose_proyecto(self.env, rec, rec.child_ids, rec._costos_conceptos())

    @api.depends('move_id.state', 'move_id.payment_state', 'move_id.reconciled_payment_ids')
    def _compute_billing_state(self):
        for rec in self:
            move = rec.move_id
            if not move or move.state != 'posted':
                rec.billing_state = 'no_facturado'
                rec.payment_id = False
            elif move.payment_state in ('paid', 'in_payment'):
                rec.billing_state = 'cobrado'
                rec.payment_id = move.reconciled_payment_ids[:1]
            else:
                rec.billing_state = 'facturado'
                rec.payment_id = False

    # Compute aparte: reconciled_payment_ids no se guarda y los otros dos sí; compartir el
    # método daba el warning de 'store'/'compute_sudo' inconsistentes en Odoo 19.
    @api.depends('move_id.reconciled_payment_ids')
    def _compute_reconciled_payment_ids(self):
        for rec in self:
            rec.reconciled_payment_ids = rec.move_id.reconciled_payment_ids

    @api.depends('number', 'name')
    def _compute_ticket_label(self):
        for rec in self:
            if rec.name and rec.name != rec.number:
                rec.ticket_label = f'{rec.number} - {rec.name}'
            else:
                rec.ticket_label = rec.number

    @api.depends('origin_record_id', 'origin_base_url')
    def _compute_community_url(self):
        for rec in self:
            if rec.origin_record_id and rec.origin_base_url:
                rec.community_url = (
                    f'{rec.origin_base_url}/web#id={rec.origin_record_id}'
                    f'&model=helpdesk.ticket&view_type=form')
            else:
                rec.community_url = False

    def _resolve_analytic_enterprise_ref(self, vals):
        """Resuelve `analytic_enterprise_ref` (enviado por `_prepare_ticket_sync_vals()`,
        Community) hacia un `analytic_account_id` REAL de esta base - mismo patrón que
        `account.payment.order._resolve_analytic_enterprise_ref()` (construtec_account_
        payment_order_19): el ref YA es el id real en Enterprise (Community solo espejea esa
        cuenta analítica, nunca la crea de cero), así que un `browse()` directo alcanza.

        A diferencia de ese otro método (que solo AGREGA, nunca limpia), aquí Community manda
        `analytic_enterprise_ref` en CADA push, incluso vacío (`False`) si el ticket todavía no
        tiene Ubicación - así que la clave, cuando está presente en el payload, es la fuente de
        verdad completa: se sobreescribe `analytic_account_id` con lo que traiga, resuelto o
        vacío, para que la Ubicación se pueda corregir/quitar en Community sin quedar pegada
        aquí para siempre."""
        if 'analytic_enterprise_ref' not in vals:
            return
        ref = vals.pop('analytic_enterprise_ref')
        analytic_account = self.env['account.analytic.account'].browse(int(ref)).exists() if ref else False
        vals['analytic_account_id'] = analytic_account.id if analytic_account else False

    def _resolve_area_enterprise_ref(self, vals):
        """Igual que `_resolve_analytic_enterprise_ref()`, para el Área: Community la manda en
        CADA push (vacía si el equipo no tiene área), así que, si la clave viene, manda ella."""
        if 'area_analytic_enterprise_ref' not in vals:
            return
        ref = vals.pop('area_analytic_enterprise_ref')
        area = self.env['account.analytic.account'].browse(int(ref)).exists() if ref else False
        vals['area_analytic_account_id'] = area.id if area else False

    @api.model
    def sync_from_community(self, vals):
        """Punto de entrada único, llamado vía XML-RPC estándar de Odoo (`/jsonrpc`) desde
        `construtec_helpdesk_field_service::_sync_ticket_to_enterprise()` (Community) cada vez
        que `costo_total`/`stage_id` del Ticket cambia. Upsert por `number` - Community reenvía
        el Ticket completo en cada cambio, nunca solo un delta.

        Deliberadamente SIN `sudo()` - el usuario de integración necesita permiso real (no
        prestado) sobre este modelo para que el upsert funcione vía RPC. A diferencia de otros
        mirrors de este proyecto (que usan un grupo dedicado de mínimo privilegio), este
        reutiliza `account.group_account_manager` ("Facturación: Administrador", ya existente,
        decisión explícita del usuario 2026-09-04: "reutiliza los grupos, no crea grupos
        nuevos") - el usuario de integración debe agregarse a ESE grupo. Esto es más amplio que
        un grupo dedicado (cualquier miembro de ese grupo, no solo la integración, ya tenía
        create+write+unlink aquí desde antes) - el trade-off aceptado es simplicidad de
        Ajustes/seguridad sobre superficie de ataque mínima."""
        number = vals.get('number')
        if not number:
            raise ValueError('Falta number - no se puede actualizar sin la clave de upsert.')
        vals = dict(vals, received_date=fields.Datetime.now())
        # El Costo por Requisiciones se sigue calculando aquí; el Costo Total lo manda Community (2026-12-29),
        # porque allá está la regla de qué cobra cada plan.
        vals.pop('costo_total', None)
        if 'costo_general' in vals:
            vals.update(costo_community=vals.pop('costo_general'), calculo_community=True)
        # Con porcentaje, el monto del margen lo calcula Enterprise con SU costo (no el de Community).
        if vals.get('margen_porcentaje'):
            vals.pop('margen_monto', None)
        if not vals.get('company_id'):
            vals['company_id'] = self.env.company.id
        self._resolve_analytic_enterprise_ref(vals)
        self._resolve_area_enterprise_ref(vals)
        payment_order_refs = vals.pop('payment_order_refs', None)
        intervention_lines = vals.pop('intervention_lines', None)
        vehiculo_lines = vals.pop('vehiculo_lines', None)
        if 'parent_number' in vals:
            # Igual que la Ubicación: si la clave viene, manda ella (vacía = sin padre). Si el
            # padre todavía no llegó, se crea el espejo solo con su número (el siguiente envío
            # del padre lo completa).
            parent_number = vals.pop('parent_number')
            parent = self._get_or_create_by_number(parent_number) if parent_number else False
            vals['parent_id'] = parent.id if parent and parent.number != number else False
        entry = self.search([('number', '=', number)], limit=1)
        if entry:
            entry.write(vals)
        else:
            entry = self.create(vals)
        if payment_order_refs is not None:
            entry._link_payment_orders(payment_order_refs)
        # Si llegó/cambió la Ubicación o el Área, lo ya contabilizado de sus requisiciones se
        # actualiza (solo líneas vacías o con solo la Ubicación, ver
        # `account.payment.order._apply_ticket_analytic_to_lines()`).
        if 'analytic_account_id' in vals or 'area_analytic_account_id' in vals:
            self.env['account.payment.order'].sudo().search(
                [('ticket_mirror_id', '=', entry.id)])._apply_ticket_analytic_to_documents()
        if intervention_lines is not None:
            # Community reenvía el conjunto completo: se reemplaza, nunca se acumula.
            entry.intervention_ids.unlink()
            for line in intervention_lines:
                self.env['construtec.helpdesk.ticket.mirror.intervention'].create(
                    dict(line, mirror_id=entry.id))
        if vehiculo_lines is not None:
            # Igual: Community reenvía el conjunto completo del costo de vehículo.
            entry.vehiculo_ids.unlink()
            for line in vehiculo_lines:
                self.env['construtec.helpdesk.ticket.mirror.vehiculo'].create(dict(line, mirror_id=entry.id))
        return entry.id

    @api.model
    def _get_or_create_by_number(self, number):
        entry = self.search([('number', '=', number)], limit=1)
        return entry or self.create({'number': number, 'name': number})

    def _link_payment_orders(self, refs):
        """Vincula a este ticket las requisiciones recibidas cuyo `external_ref` (el nombre en
        Community) viene en `refs`, y suelta las que ya no le pertenecen. Las requisiciones que
        todavía no llegaron a Enterprise se vinculan solas al llegar (`ticket_number`).
        `sudo()`: el usuario de integración no necesita permiso de escritura sobre requisiciones."""
        self.ensure_one()
        Order = self.env['account.payment.order'].sudo()
        nuevas = Order.search([('external_ref', 'in', refs or []), ('origin', '=', 'synced'),
                               ('ticket_mirror_id', '!=', self.id)]) if refs else Order
        if nuevas:
            nuevas.write({'ticket_mirror_id': self.id})
        # Solo se sueltan las que llegaron de Community: una requisición creada en Enterprise
        # (sin external_ref) y ligada a mano a este ticket no viene en `refs` y no debe perderse.
        sobrantes = Order.search([('ticket_mirror_id', '=', self.id),
                                  ('origin', '=', 'synced'),
                                  ('external_ref', 'not in', refs or [])])
        if sobrantes:
            sobrantes.write({'ticket_mirror_id': False})
