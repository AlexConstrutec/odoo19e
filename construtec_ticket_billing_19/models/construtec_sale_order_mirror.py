# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
from odoo import api, fields, models
from odoo.exceptions import UserError


class ConstrutecSaleOrderMirror(models.Model):
    _name = 'construtec.sale.order.mirror'
    _description = (
        'Espejo de un Pedido de Venta enviado desde Odoo Community (construtec_sale_tickets_19): '
        'Finanzas lo ve aquí, crea la factura con un botón y todos los tickets del pedido quedan '
        'vinculados a ella. Enterprise no tiene el módulo de Ventas: esto es una referencia plana '
        '(número/cliente/montos) más la Factura real (`move_id`), igual que el espejo de tickets.'
    )
    _order = 'received_date desc'
    _rec_name = 'number'

    number = fields.Char(
        string='Pedido', required=True, index=True,
        help='El nombre del pedido en Community (SOxxxxx) - clave de upsert de sync_from_community().')
    partner_name = fields.Char(string='Cliente (Community)')
    partner_id = fields.Many2one(
        'res.partner', string='Cliente',
        help='Se llena solo con la referencia del cliente que manda Community (`partner_enterprise_ref`); '
             'si no llegó, el contable lo elige antes de crear la factura.')
    currency_id = fields.Many2one(
        'res.currency', string='Moneda', default=lambda self: self.env.company.currency_id)
    company_id = fields.Many2one('res.company', string='Compañía', default=lambda self: self.env.company)
    monto_cotizacion = fields.Monetary(
        string='Total de la cotización', currency_field='currency_id', readonly=True,
        help='Total del cotizador en Community (precio de venta menos descuento, sin IVA) en el último envío.')
    costo_cotizado = fields.Monetary(
        string='Costo cotizado', currency_field='currency_id', readonly=True,
        help='Costo de la precotización (sin IVA) en Community; referencia para comparar con los tickets.')
    monto_a_facturar = fields.Monetary(
        string='Monto a facturar', currency_field='currency_id',
        help='Lo que se factura (sin IVA). Llega igual al total de la cotización, pero se puede editar '
             'mientras no exista la factura. Un reenvío desde Community NO lo pisa si ya se editó aquí.')
    monto_editado = fields.Boolean(copy=False)
    ticket_ids = fields.One2many(
        'construtec.helpdesk.ticket.mirror', 'sale_mirror_id', string='Tickets', readonly=True)
    ticket_count = fields.Integer(compute='_compute_tickets')
    costo_tickets = fields.Monetary(
        string='Costo de los tickets', currency_field='currency_id', compute='_compute_tickets')
    precio_tickets = fields.Monetary(
        string='Precio de los tickets', currency_field='currency_id', compute='_compute_tickets',
        help='Suma del precio total (costo + margen + IVA) de los tickets, solo como referencia.')
    move_id = fields.Many2one(
        'account.move', string='Factura', domain=[('move_type', '=', 'out_invoice')], copy=False)
    billing_state = fields.Selection(
        [('no_facturado', 'Sin Facturar'), ('facturado', 'Facturado'), ('cobrado', 'Cobrado')],
        string='Estado de Facturación', compute='_compute_billing_state', store=True,
        help='Derivado 100% de la factura real; nunca se edita.')
    payment_id = fields.Many2one(
        'account.payment', string='Pago', compute='_compute_billing_state', store=True)
    received_date = fields.Datetime(string='Última Recepción', default=fields.Datetime.now, readonly=True)
    origin_record_id = fields.Integer(string='ID en Community', readonly=True, copy=False)
    origin_base_url = fields.Char(string='URL de Community', readonly=True, copy=False)
    community_url = fields.Char(string='Ver Pedido en Community', compute='_compute_community_url')

    _number_uniq = models.Constraint(
        'unique(number)', 'Ya existe un pedido con ese número: sync_from_community() debió actualizarlo.')

    @api.depends('ticket_ids.costo_general', 'ticket_ids.precio_total')
    def _compute_tickets(self):
        for rec in self:
            rec.ticket_count = len(rec.ticket_ids)
            rec.costo_tickets = sum(rec.ticket_ids.mapped('costo_general'))
            rec.precio_tickets = sum(rec.ticket_ids.mapped('precio_total'))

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

    @api.depends('origin_record_id', 'origin_base_url')
    def _compute_community_url(self):
        for rec in self:
            rec.community_url = (
                f'{rec.origin_base_url}/web#id={rec.origin_record_id}&model=sale.order&view_type=form'
                if rec.origin_record_id and rec.origin_base_url else False)

    @api.onchange('monto_a_facturar')
    def _onchange_monto_a_facturar(self):
        self.monto_editado = True

    @api.model
    def sync_from_community(self, vals):
        """Punto de entrada único (XML-RPC `/jsonrpc`, mismo usuario de integración que el espejo de
        tickets). Upsert por `number`; Community reenvía el pedido completo y la lista de números de sus
        tickets (se vinculan; los que ya no pertenecen se sueltan). Sin `sudo()`, igual que el espejo de
        tickets: el usuario de integración debe estar en "Facturación: Administrador"."""
        number = vals.get('number')
        if not number:
            raise ValueError('Falta number: no se puede actualizar sin la clave de upsert.')
        vals = dict(vals, received_date=fields.Datetime.now())
        ticket_numbers = vals.pop('ticket_numbers', None)
        partner_ref = vals.pop('partner_enterprise_ref', None)
        if not vals.get('company_id'):
            vals['company_id'] = self.env.company.id
        entry = self.search([('number', '=', number)], limit=1)
        if partner_ref:
            partner = self.env['res.partner'].browse(int(partner_ref)).exists()
            if partner and not (entry and entry.partner_id):
                vals['partner_id'] = partner.id
        if entry:
            # Con factura ya creada, o con el monto editado a mano aquí, el envío no toca el monto a facturar.
            if entry.move_id or entry.monto_editado:
                vals.pop('monto_a_facturar', None)
            entry.write(vals)
        else:
            entry = self.create(vals)
        if ticket_numbers is not None:
            Mirror = self.env['construtec.helpdesk.ticket.mirror']
            mirrors = Mirror
            for num in ticket_numbers:
                mirrors |= Mirror._get_or_create_by_number(num)
            mirrors.filtered(lambda m: m.sale_mirror_id != entry).write({'sale_mirror_id': entry.id})
            entry.ticket_ids.filtered(lambda m: m not in mirrors).write({'sale_mirror_id': False})
            if entry.move_id:
                # Factura ya creada: un ticket nuevo del pedido también queda amarrado a ella.
                mirrors.filtered(lambda m: not m.move_id).write({'move_id': entry.move_id.id})
        return entry.id

    def action_crear_factura(self):
        self.ensure_one()
        if self.move_id:
            raise UserError(self.env._('Este pedido ya tiene la factura %s.', self.move_id.display_name))
        if not self.partner_id:
            raise UserError(self.env._('Elige el Cliente antes de crear la factura.'))
        if self.monto_a_facturar <= 0:
            raise UserError(self.env._('El monto a facturar debe ser mayor a cero.'))
        analiticas = self.ticket_ids.mapped('analytic_account_id')
        linea = {
            'name': self.env._('Pedido %(n)s', n=self.number),
            'quantity': 1,
            'price_unit': self.monto_a_facturar,
        }
        if len(analiticas) == 1:
            linea['analytic_distribution'] = {str(analiticas.id): 100}
        move = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.partner_id.id,
            'invoice_origin': self.number,
            'ref': self.number,
            'invoice_line_ids': [(0, 0, linea)],
        })
        self.move_id = move
        # Amarra todos los tickets del pedido a la factura (su estado Sin facturar/Facturado/Cobrado
        # se deriva de ella, y Community lo recibe con el pull de siempre).
        self.ticket_ids.write({'move_id': move.id})
        return {
            'type': 'ir.actions.act_window', 'res_model': 'account.move', 'res_id': move.id,
            'view_mode': 'form', 'target': 'current',
        }

    def action_ver_factura(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'account.move', 'res_id': self.move_id.id,
            'view_mode': 'form', 'target': 'current',
        }


class ConstrutecHelpdeskTicketMirror(models.Model):
    _inherit = 'construtec.helpdesk.ticket.mirror'

    sale_mirror_id = fields.Many2one(
        'construtec.sale.order.mirror', string='Pedido (Community)', index=True, ondelete='set null',
        readonly=True, help='El pedido de venta de Community al que pertenece este ticket.')
