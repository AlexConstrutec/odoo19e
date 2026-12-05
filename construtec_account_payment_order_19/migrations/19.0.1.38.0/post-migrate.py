# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Regla nueva del costo real de una requisición (2026-12-04): el MAYOR entre lo facturado (base sin IVA) y lo pagado, más los
traslados de bodega; el monto pedido nunca cuenta. Se recalcula `costo_real` de todas las requisiciones y, por dependencia,
el costo de los tickets."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    ordenes = env['account.payment.order'].with_context(active_test=False).search([])
    ordenes.modified(['costo_facturas', 'costo_pagos', 'costo_traslados'])
    env.flush_all()
