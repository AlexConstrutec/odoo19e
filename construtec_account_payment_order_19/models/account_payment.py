from odoo import fields, models

CONCILIABLE_STATES = ('in_process', 'paid')


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    payment_order_id = fields.Many2one('account.payment.order', string='Requisición de Pago', ondelete='restrict',
                                        store=True)

    def _compute_duplicate_payment_ids(self):
        """Corrección de un fallo de Odoo (2026-12-18): con varios pagos en edición a la vez (registros
        nuevos, sin id real) `_fetch_duplicate_reference()` lee los campos de todo el conjunto como si
        fuera un solo registro y revienta con "Expected singleton". Pasa en la Requisición de Pago
        al cambiar el Diario con 2 o más pagos vinculados (el onchange vuelve a calcular todos juntos).
        Se calcula pago por pago; con un solo registro el comportamiento es el de Odoo."""
        if len(self) > 1:
            for payment in self:
                payment._compute_duplicate_payment_ids()
            return
        return super()._compute_duplicate_payment_ids()

    def write(self, vals):
        afectados = self.env['account.payment']
        if 'state' in vals and vals['state'] not in CONCILIABLE_STATES:
            afectados = self.filtered(
                lambda p: p.state in CONCILIABLE_STATES and p.payment_order_id
                and p.payment_order_id.state == 'liquidado')
        res = super().write(vals)
        if afectados:
            nuevo_state_label = dict(self._fields['state'].selection).get(vals['state'], vals['state'])
            for orden in afectados.mapped('payment_order_id'):
                docs = afectados.filtered(lambda p, orden=orden: p.payment_order_id == orden)
                orden._reaccionar_a_documento_desconciliado(docs, nuevo_state_label)
        return res
