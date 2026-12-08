# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Pestaña "Información" de la requisición en tablas identificadas (2026-12-08): solicitante, cuenta de depósito, costo real
y vínculo con la otra instalación. Solo presentación: los valores salen de los mismos campos de siempre."""
from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.tools.misc import formatLang


class AccountPaymentOrderInfo(models.Model):
    _inherit = 'account.payment.order'

    info_requisicion_html = fields.Html(
        string='Información de la requisición', compute='_compute_info_requisicion_html', sanitize=False)

    @api.model
    def _info_titulo(self, texto, nota=''):
        out = Markup('<div style="font-weight:500;margin:12px 0 4px">%s</div>') % texto
        if nota:
            out += Markup('<div style="opacity:.7;font-size:12px;margin:0 0 4px">%s</div>') % nota
        return out

    @api.model
    def _info_tabla(self, titulo, filas, nota='', cabeceras=('Dato', 'Valor')):
        """`filas` = [(etiqueta, valor, estilo)]: estilo 'total' = negrita con línea arriba. Valor None omite la fila."""
        cuerpo = Markup('')
        for fila in filas:
            etiqueta, valor = fila[0], fila[1]
            estilo = fila[2] if len(fila) > 2 else ''
            if valor is None:
                continue
            st = 'font-weight:500;border-top:2px solid currentColor;' if estilo == 'total' else ''
            cuerpo += Markup('<tr style="%s"><td style="width:50%%;opacity:.85">%s</td><td>%s</td></tr>') % (
                st, escape(etiqueta), valor)
        return self._info_titulo(titulo, nota) + Markup(
            '<table class="table table-sm" style="max-width:560px;font-size:13px"><thead><tr><th>%s</th><th>%s</th></tr></thead>'
            '<tbody>%s</tbody></table>') % (cabeceras[0], cabeceras[1], cuerpo)

    def _info_texto(self, campo):
        valor = self[campo]
        definicion = self._fields[campo]
        if definicion.type == 'selection':
            return dict(definicion._description_selection(self.env)).get(valor, '-') if valor else '-'
        if definicion.type == 'many2one':
            return valor.display_name if valor else '-'
        return valor or '-'

    def _info_dinero(self, campo):
        return Markup('<span style="white-space:nowrap">%s</span>') % formatLang(
            self.env, self[campo] or 0.0, currency_obj=self.currency_id)

    @api.depends('tipo', 'state', 'costo_pagos', 'costo_facturas', 'facturas_con_iva', 'costo_traslados', 'costo_real',
                 'costo_por_justificar', 'departamento', 'puesto', 'telefono', 'correo', 'user_id', 'tipo_cuenta',
                 'cuenta_acreditar', 'banco', 'community_url', 'enterprise_url')
    def _compute_info_requisicion_html(self):
        for rec in self:
            html = Markup('')
            if rec.tipo == 'anticipo_viaticos' and rec.state != 'borrador':
                html += rec._info_tabla('Datos del solicitante', [
                    ('Usuario', rec._info_texto('user_id')),
                    ('Departamento', rec._info_texto('departamento')),
                    ('Puesto', rec._info_texto('puesto')),
                    ('Teléfono', rec._info_texto('telefono')),
                    ('Correo', rec._info_texto('correo')),
                ])
            if rec.tipo in ('anticipo_viaticos', 'anticipo_materiales'):
                viaticos = rec.tipo == 'anticipo_viaticos'
                html += rec._info_tabla('Cuenta de depósito', [
                    ('Tipo de cuenta', rec._info_texto('tipo_cuenta')),
                    ('Cuenta a acreditar', rec._info_texto('cuenta_acreditar') if viaticos else None),
                    ('Banco', rec._info_texto('banco') if viaticos else None),
                ])
            if rec.costo_facturas or rec.costo_pagos or rec.costo_traslados:
                html += rec._info_tabla('Costo real de la requisición', [
                    ('Pagos registrados', rec._info_dinero('costo_pagos')),
                    ('Facturas vinculadas (base sin IVA)', rec._info_dinero('costo_facturas')),
                    ('Facturas vinculadas (con IVA)', rec._info_dinero('facturas_con_iva') if rec.facturas_con_iva else None),
                    ('Traslados de bodega', rec._info_dinero('costo_traslados')),
                    ('Costo real', rec._info_dinero('costo_real'), 'total'),
                    ('Por justificar (pagado - facturado)',
                     rec._info_dinero('costo_por_justificar') if rec.facturas_con_iva else None),
                ], nota='Cuenta lo MAYOR entre lo facturado y lo pagado, más los traslados de bodega. Lo que se pidió no cuenta.')
            if rec.community_url or rec.enterprise_url:
                html += rec._info_tabla('Vínculo Community / Enterprise', [
                    ('Requisición en Community', Markup('<a href="%s" target="_blank">Ver en Community</a>') % rec.community_url
                     if rec.community_url else None),
                    ('Requisición en Enterprise', Markup('<a href="%s" target="_blank">Ver en Enterprise</a>') % rec.enterprise_url
                     if rec.enterprise_url else None),
                ])
            rec.info_requisicion_html = html
