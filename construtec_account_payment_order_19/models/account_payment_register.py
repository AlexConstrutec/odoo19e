from odoo import api, fields, models
from odoo.exceptions import UserError


class AccountPaymentRegister(models.TransientModel):
    _inherit = 'account.payment.register'

    payment_order_opcion_ids = fields.Many2many(
        'account.payment.order', compute='_compute_payment_order_opcion_ids',
        string='Requisiciones posibles')
    payment_order_requerida = fields.Boolean(compute='_compute_payment_order_opcion_ids')
    payment_order_id = fields.Many2one(
        'account.payment.order', string='Requisición de Pago', compute='_compute_payment_order_id',
        store=True, readonly=False, domain="[('id', 'in', payment_order_opcion_ids)]",
        help='La factura está en más de una requisición de Pago Directo: indique a cuál se vincula '
             'este pago. Sin elegir una, el pago no se registra.')

    @api.depends('line_ids')
    def _compute_payment_order_opcion_ids(self):
        Order = self.env['account.payment.order'].sudo()
        for wiz in self:
            moves = wiz.line_ids.move_id
            wiz.payment_order_opcion_ids = Order.search([
                ('tipo', '=', 'pago_directo'), ('state', '=', 'aprobado'),
                '|', ('factura_ids', 'in', moves.ids), ('factura_compartida_ids', 'in', moves.ids)
            ]) if moves else Order
            wiz.payment_order_requerida = len(wiz.payment_order_opcion_ids) > 1

    @api.depends('payment_order_opcion_ids')
    def _compute_payment_order_id(self):
        for wiz in self:
            opciones = wiz.payment_order_opcion_ids
            if wiz.payment_order_id in opciones and wiz.payment_order_id:
                continue
            wiz.payment_order_id = opciones if len(opciones) == 1 else False

    def action_create_payments(self):
        for wiz in self:
            if len(wiz.payment_order_opcion_ids) > 1 and not wiz.payment_order_id:
                raise UserError(self.env._(
                    'La factura está en varias requisiciones de Pago Directo. Elija a cuál se vincula '
                    'este pago; sin elegirla no se registra.'))
        return super().action_create_payments()

    def _create_payments(self):
        payments = super()._create_payments()
        orden = self.payment_order_id
        if orden and payments:
            payments.filtered(lambda p: not p.payment_order_id).write({'payment_order_id': orden.id})
            orden.sudo()._sync_pagos_nativos()
        return payments
