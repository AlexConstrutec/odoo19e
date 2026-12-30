# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Completa Bien/Servicio en los productos del catálogo que se crearon sin ese dato, tomando el
atributo BienOServicio del XML guardado (la compra más reciente manda), y actualiza su copia del
Catálogo de Materiales para que Community la vuelva a jalar."""
import logging

from odoo import SUPERUSER_ID, api

from odoo.addons.construtec_account_19.models.sat_document_import import _parse_dte_xml

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Catalogo = env['construtec.sat.product.catalog']
    pendientes = {
        (e.company_id.id, e.partner_id.id, e.name_normalized): e
        for e in Catalogo.search([('bien_o_servicio', '=', False)])
    }
    if not pendientes:
        return
    cr.execute("""
        SELECT id, company_id, partner_id FROM construtec_sat_document
         WHERE direction = 'recibida' AND partner_id IN %s AND xml_content LIKE '%%<%%'
         ORDER BY fecha_certificacion NULLS FIRST, id
    """, (tuple({clave[1] for clave in pendientes}),))
    documentos = cr.fetchall()
    tipos = {}
    fallidos = 0
    for inicio in range(0, len(documentos), 500):
        lote = documentos[inicio:inicio + 500]
        cr.execute('SELECT id, xml_content FROM construtec_sat_document WHERE id IN %s',
                   (tuple(d[0] for d in lote),))
        xmls = dict(cr.fetchall())
        for document_id, company_id, partner_id in lote:
            xml = xmls[document_id]
            try:
                lineas = _parse_dte_xml(xml[xml.index('<'):].encode('utf-8'))['lines']
            except Exception:  # un XML dañado no debe detener la actualización
                fallidos += 1
                continue
            for linea in lineas:
                clave = (company_id, partner_id, (linea['descripcion'] or '').strip().upper())
                if clave in pendientes and linea['bien_o_servicio'] in ('B', 'S'):
                    tipos[clave] = linea['bien_o_servicio']  # orden por fecha: gana la última
    for clave, tipo in tipos.items():
        entrada = pendientes[clave]
        entrada.bien_o_servicio = tipo
        entrada._sat_sync_local_mirror()
    _logger.info('Catálogo de proveedores: %s de %s productos sin tipo completados desde el XML '
                 '(%s XML ilegibles)', len(tipos), len(pendientes), fallidos)
