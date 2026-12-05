# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""2026-12-04: los desgloses por tipo (Viáticos, Materiales, Pagos directos) ahora muestran el COSTO REAL (facturado o pagado) de las
requisiciones de ese tipo y no el monto pedido. Se recalculan los campos almacenados de los tickets."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    tickets = env['construtec.helpdesk.ticket.mirror'].with_context(active_test=False).search([])
    for campo in ('costo_viaticos', 'costo_materiales', 'costo_pago_directo'):
        env.add_to_compute(tickets._fields[campo], tickets)
    # los campos del proyecto (padre) que suman a estos también se recalculan
    tickets.modified(['costo_viaticos', 'costo_materiales', 'costo_pago_directo'])
    env.flush_all()
