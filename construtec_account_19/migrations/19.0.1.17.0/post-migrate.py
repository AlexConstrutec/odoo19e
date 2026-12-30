# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Registra en el catálogo de proveedores los productos de facturas de compra que entraron antes de
que existiera el catálogo (solo se registraban los documentos nuevos). Solo crea los que faltan, con
el último precio; los que ya están no se tocan."""
import logging

import pytz

from odoo import SUPERUSER_ID, api

from odoo.addons.construtec_account_19.models.sat_product_catalog import _sat_extract_codigo

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Catalogo = env['construtec.sat.product.catalog']
    cr.execute('SELECT company_id, partner_id, name_normalized FROM construtec_sat_product_catalog')
    existentes = set(cr.fetchall())
    cr.execute("""
        SELECT l.id, d.company_id, d.partner_id, d.currency_id, l.descripcion, l.bien_o_servicio,
               d.fecha_certificacion
          FROM construtec_sat_document_line l
          JOIN construtec_sat_document d ON d.id = l.document_id
         WHERE d.direction = 'recibida' AND d.partner_id IS NOT NULL
         ORDER BY d.fecha_certificacion NULLS FIRST, l.id
    """)
    zona = pytz.timezone('America/Guatemala')
    faltan = {}
    for linea_id, company_id, partner_id, currency_id, descripcion, tipo, certificada in cr.fetchall():
        nombre = (descripcion or '').strip()
        clave = (company_id, partner_id, nombre.upper())
        if not nombre or clave in existentes:
            continue
        fecha = certificada and pytz.utc.localize(certificada).astimezone(zona).date()
        dato = faltan.setdefault(clave, {'primera': fecha, 'tipo': False})
        dato['primera'] = dato['primera'] or fecha
        # Las líneas vienen de la más vieja a la más nueva: se queda la última.
        dato.update(nombre=nombre, linea=linea_id, moneda=currency_id, ultima=fecha, tipo=tipo or dato['tipo'])

    Linea = env['construtec.sat.document.line']
    pendientes = list(faltan.items())
    for inicio in range(0, len(pendientes), 1000):
        lote = pendientes[inicio:inicio + 1000]
        lineas = Linea.browse([dato['linea'] for _clave, dato in lote])
        entradas = Catalogo.create([{
            'name': dato['nombre'],
            'codigo': _sat_extract_codigo(dato['nombre']),
            'company_id': company_id,
            'partner_id': partner_id,
            'currency_id': dato['moneda'],
            'precio_referencia': linea.precio_unitario,
            **Catalogo._sat_costos_desde_linea(linea),
            'primera_fecha_compra': dato['primera'],
            'ultima_fecha_compra': dato['ultima'],
            'bien_o_servicio': dato['tipo'],
        } for ((company_id, partner_id, _nombre), dato), linea in zip(lote, lineas)])
        for entrada in entradas:
            entrada._sat_sync_local_mirror()
        env.flush_all()
        env.invalidate_all()
    _logger.info('Catálogo de proveedores: %s productos de facturas antiguas agregados', len(pendientes))
