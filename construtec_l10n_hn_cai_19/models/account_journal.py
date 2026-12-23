from odoo import fields, models


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    hn_use_cai = fields.Boolean(
        'Factura con CAI (Honduras)',
        help='Las facturas y notas de crédito de este diario toman su número fiscal del CAI vigente.')
