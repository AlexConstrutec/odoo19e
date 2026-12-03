# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
from odoo import fields, models


class ConstructecHelpdeskTicketMirrorVehiculo(models.Model):
    _name = 'construtec.helpdesk.ticket.mirror.vehiculo'
    _description = 'Costo de vehículo de un ticket de Community (espejo)'
    _order = 'fecha desc, id desc'

    mirror_id = fields.Many2one(
        'construtec.helpdesk.ticket.mirror', required=True, ondelete='cascade', index=True)
    origin_id = fields.Integer(string='ID en Community', readonly=True)
    fecha = fields.Date()
    tecnico = fields.Char(string='Técnico')
    vehiculo = fields.Char(string='Vehículo')
    km = fields.Float(string='Km del turno', digits=(12, 3))
    tickets_n = fields.Integer(string='Tickets entre los que se repartió')
    cargo_km = fields.Monetary(string='Cargo por km', currency_field='currency_id')
    monto = fields.Monetary(string='Costo para este ticket', currency_field='currency_id')
    sin_cargo = fields.Boolean(string='Vehículo sin cargo por km')
    currency_id = fields.Many2one(related='mirror_id.currency_id', store=True)
