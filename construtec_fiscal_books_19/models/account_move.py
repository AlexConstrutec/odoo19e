from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    construtec_vinculo_venta = fields.Selection(
        [('local', 'Ventas locales'), ('exportacion', 'Exportación'), ('exenta', 'Personas exentas')],
        string='Compra vinculada a', default='local', copy=False,
        help='Art. 38 del Reglamento de la Ley del IVA: el resumen mensual del Libro de Compras '
             'separa las compras según se vinculen a ventas locales, de exportación o a personas exentas.')
