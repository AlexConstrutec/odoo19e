# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Llena «Monto sin IVA» de las líneas ya importadas con el MontoGravable del XML guardado y
recalcula los costos del catálogo de proveedores. Las líneas sin MontoGravable (o que no se pueden
emparejar, p. ej. divididas a mano) se quedan con el cálculo del campo: cantidad × precio −
descuento − IVA."""
import logging

from psycopg2.extras import execute_values

from odoo import SUPERUSER_ID, api

from odoo.addons.construtec_account_19.models.sat_document_import import _parse_dte_xml

_logger = logging.getLogger(__name__)


def _clave(numero, cantidad, precio):
    return (numero or 0, round(cantidad or 0.0, 5), round(precio or 0.0, 5))


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    cr.execute("SELECT id FROM construtec_sat_document WHERE xml_content LIKE '%%<%%' ORDER BY id")
    ids = [fila[0] for fila in cr.fetchall()]
    llenadas = fallidos = 0
    for inicio in range(0, len(ids), 500):
        cr.execute('SELECT id, xml_content FROM construtec_sat_document WHERE id IN %s',
                   (tuple(ids[inicio:inicio + 500]),))
        filas = []
        for document_id, xml in cr.fetchall():
            try:
                datos = _parse_dte_xml(xml[xml.index('<'):].encode('utf-8'))
            except Exception:  # un XML dañado no debe detener la actualización
                fallidos += 1
                continue
            filas += [(document_id, *_clave(l['numero_linea'], l['cantidad'], l['precio_unitario']),
                       l['monto_sin_iva']) for l in datos['lines'] if 'monto_sin_iva' in l]
        if filas:
            # Un solo UPDATE por lote: document_id no tiene índice y línea por línea tarda horas.
            execute_values(cr._obj, """
                UPDATE construtec_sat_document_line l SET monto_sin_iva = v.sin_iva
                  FROM (VALUES %s) AS v(document_id, numero, cantidad, precio, sin_iva)
                 WHERE l.document_id = v.document_id AND COALESCE(l.numero_linea, 0) = v.numero
                   AND round(l.cantidad::numeric, 5) = round(v.cantidad::numeric, 5)
                   AND round(l.precio_unitario::numeric, 5) = round(v.precio::numeric, 5)
            """, filas, page_size=len(filas))
            llenadas += cr.rowcount
    env.invalidate_all()
    _logger.info('Monto sin IVA: %s líneas desde el XML (%s XML ilegibles)', llenadas, fallidos)

    # Última compra de cada producto del catálogo.
    cr.execute("""
        SELECT DISTINCT ON (c.id) c.id, l.id
          FROM construtec_sat_product_catalog c
          JOIN construtec_sat_document d
            ON d.partner_id = c.partner_id AND d.company_id = c.company_id AND d.direction = 'recibida'
          JOIN construtec_sat_document_line l
            ON l.document_id = d.id AND upper(btrim(l.descripcion)) = c.name_normalized
         ORDER BY c.id, d.fecha_certificacion DESC NULLS LAST, l.id DESC
    """)
    pares = cr.fetchall()
    Catalogo = env['construtec.sat.product.catalog']
    Linea = env['construtec.sat.document.line']
    for entrada_id, linea_id in pares:
        entrada = Catalogo.browse(entrada_id)
        entrada.write(Catalogo._sat_costos_desde_linea(Linea.browse(linea_id)))
        entrada._sat_sync_local_mirror()
    _logger.info('Catálogo de proveedores: %s productos con costo sin IVA', len(pares))
