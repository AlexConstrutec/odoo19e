# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Recalcula los costos de TODAS las requisiciones (2026-12-08). Un pago registrado por un monto y corregido
despues (RP/0725: 1,472.40 -> 140.00) dejaba `costo_pagos` viejo, porque el calculo no reaccionaba al monto del
pago. Se recalculan costo_pagos, costo_facturas, facturas_con_iva y, por dependencia, costo_real,
costo_por_justificar y el costo de los tickets."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Orden = env['account.payment.order']
    ordenes = Orden.with_context(active_test=False).search([])
    for campo in ('costo_pagos', 'costo_facturas', 'facturas_con_iva'):
        env.add_to_compute(Orden._fields[campo], ordenes)
    env.flush_all()
    ordenes.modified(['costo_facturas', 'costo_pagos', 'costo_traslados'])
    env.flush_all()
