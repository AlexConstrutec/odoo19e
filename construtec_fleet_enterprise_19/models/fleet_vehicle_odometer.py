from odoo import api, fields, models
from odoo.exceptions import UserError


class FleetVehicleOdometer(models.Model):
    _inherit = 'fleet.vehicle.odometer'

    community_ref = fields.Char(string='Referencia en Community', index=True, copy=False, readonly=True)
    origin_base_url = fields.Char(string='URL de Community', copy=False, readonly=True)
    community_url = fields.Char(string='Ver en Community', compute='_compute_community_url')
    origen = fields.Selection(
        [('manual', 'Manual'), ('tecnico', 'Capturado por el técnico'), ('estimado', 'Estimado por GPS')],
        string='Origen', default='manual', required=True)
    detalle = fields.Char(string='Detalle', readonly=True)
    tickets_numeros = fields.Char(string='Números de ticket', readonly=True)
    ticket_numero = fields.Char(string='Número del ticket de la llegada', readonly=True)
    ticket_mirror_id = fields.Many2one(
        'construtec.helpdesk.ticket.mirror', string='Ticket de la llegada', compute='_compute_ticket_mirror_id',
        compute_sudo=True, help='El ticket al que llegó el técnico en esta lectura (solo las lecturas de llegada).')
    ticket_mirror_ids = fields.Many2many(
        'construtec.helpdesk.ticket.mirror', string='Tickets atendidos', compute='_compute_ticket_mirror_ids',
        compute_sudo=True, help='Los tickets de la asignación de Community, como espejos de facturación.')
    tickets_texto = fields.Char(string='Tickets', readonly=True,
                                help='Tickets de Community a los que pertenece la lectura (número y título).')

    _community_ref_uniq = models.Constraint(
        'unique(community_ref)', 'Ya existe una lectura con esa referencia de Community.')

    @api.depends('community_ref', 'origin_base_url')
    def _compute_community_url(self):
        for rec in self:
            base = (rec.origin_base_url or '').rstrip('/')
            rec.community_url = (
                '%s/web#id=%s&model=fleet.vehicle.odometer&view_type=form' % (base, rec.community_ref)
                if base and rec.community_ref else False)

    @api.depends('ticket_numero')
    def _compute_ticket_mirror_id(self):
        Espejo = self.env['construtec.helpdesk.ticket.mirror'].sudo()
        for rec in self:
            rec.ticket_mirror_id = Espejo.search([('number', '=', rec.ticket_numero)], limit=1) if rec.ticket_numero else Espejo

    @api.depends('tickets_numeros')
    def _compute_ticket_mirror_ids(self):
        Espejo = self.env['construtec.helpdesk.ticket.mirror'].sudo()
        for rec in self:
            numeros = [n for n in (rec.tickets_numeros or '').split(',') if n]
            rec.ticket_mirror_ids = Espejo.search([('number', 'in', numeros)]) if numeros else Espejo

    @api.model
    def sync_from_community(self, vals):
        """Upsert por `community_ref` de una lectura de odómetro que generó Community (técnico o estimada)."""
        vals = dict(vals or {})
        ref = str(vals.get('origin_ref') or '')
        if not ref:
            raise UserError(self.env._('Falta la referencia de Community (origin_ref).'))
        vehiculo = self.env['fleet.vehicle'].sudo().with_context(active_test=False).browse(
            int(vals.get('vehicle_ref') or 0)).exists()
        if not vehiculo:
            raise UserError(self.env._('No existe en Enterprise el vehículo con referencia %s.', vals.get('vehicle_ref')))
        datos = {
            'vehicle_id': vehiculo.id, 'date': vals.get('fecha') or fields.Date.context_today(self),
            'value': vals.get('value') or 0.0, 'origen': vals.get('origen') or 'manual',
            'detalle': vals.get('detalle') or False, 'origin_base_url': vals.get('origin_base_url') or False,
            'tickets_texto': vals.get('tickets') or False,
            'tickets_numeros': ','.join(vals.get('tickets_numeros') or []) or False,
            'ticket_numero': vals.get('ticket_numero') or False}
        existente = self.sudo().search([('community_ref', '=', ref)], limit=1)
        if existente:
            existente.write(datos)
            rec = existente
        else:
            rec = self.sudo().create(dict(datos, community_ref=ref))
        return {'id': rec.id}
