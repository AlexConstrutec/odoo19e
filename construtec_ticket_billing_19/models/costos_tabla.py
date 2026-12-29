# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Tablas HTML de costos del ticket (2026-12-04). El MISMO archivo vive en `construtec_helpdesk_field_service` (Community) y en
`construtec_ticket_billing_19` (espejo de Enterprise) para que se vean igual en las dos instalaciones: no editar uno sin el otro.

Los nombres de campo de costo, margen y precio son los mismos en el ticket y en su espejo; lo que cambia (plan, hijos)
llega por parametro."""
from markupsafe import Markup, escape
from odoo.tools.misc import formatLang

SUB = 'opacity:.75;'
PRECIO = ('costo_general', 'margen_monto', 'precio_sin_iva', 'iva_monto', 'precio_total')


def _fmt(env, rec, valor):
    return formatLang(env, valor or 0.0, currency_obj=rec.currency_id)


def _fila(celdas, estilo='', sangria=False, fuerte=False):
    st = estilo + ('font-weight:500;' if fuerte else '')
    out = Markup('<tr style="%s">') % st
    for i, c in enumerate(celdas):
        alin = '' if i == 0 else 'text-align:right;white-space:nowrap;'
        pad = 'padding-left:22px;' if (i == 0 and sangria) else ''
        out += Markup('<td style="%s%s">%s</td>') % (alin, pad, c)
    return out + Markup('</tr>')


def _tabla(cabeceras, cuerpo, ancho='760px', fuente='13px'):
    th = Markup('').join(
        Markup('<th style="%s">%s</th>') % ('' if i == 0 else 'text-align:right;white-space:nowrap;', h)
        for i, h in enumerate(cabeceras))
    return Markup('<table class="table table-sm" style="max-width:%s;font-size:%s"><thead><tr>%s</tr></thead>'
                  '<tbody>%s</tbody></table>') % (ancho, fuente, th, cuerpo)


def _titulo(texto, nota=''):
    out = Markup('<div style="font-weight:500;margin:12px 0 4px">%s</div>') % texto
    if nota:
        out += Markup('<div style="opacity:.7;font-size:12px;margin:0 0 4px">%s</div>') % nota
    return out


def _filas(env, rec, conceptos, valores, total):
    """Filas por concepto. `valores(campo_propio, campo_proyecto)` devuelve la tupla de celdas numericas.
    Cuando un concepto tiene sub-conceptos (nivel 1) y no suman el concepto, agrega 'Otros tipos' con la diferencia."""
    cuerpo = Markup('')
    i = 0
    while i < len(conceptos):
        etiqueta, propio, proyecto, nivel = conceptos[i]
        hijos = []
        j = i + 1
        while j < len(conceptos) and conceptos[j][3] == 1:
            hijos.append(conceptos[j])
            j += 1
        cuerpo += _fila([escape(etiqueta)] + [_fmt(env, rec, v) for v in valores(propio, proyecto)], fuerte=bool(hijos))
        if hijos:
            sumas = [0.0] * len(valores(propio, proyecto))
            for h in hijos:
                vals = valores(h[1], h[2])
                sumas = [a + b for a, b in zip(sumas, vals)]
                cuerpo += _fila([escape(h[0])] + [_fmt(env, rec, v) for v in vals], estilo=SUB, sangria=True)
            dif = [a - b for a, b in zip(valores(propio, proyecto), sumas)]
            if any(abs(d) > 0.005 for d in dif):
                cuerpo += _fila([escape('Otros tipos')] + [_fmt(env, rec, d) for d in dif], estilo=SUB, sangria=True)
        i = j
    etiqueta, propio, proyecto = total
    cuerpo += _fila([escape(etiqueta)] + [_fmt(env, rec, v) for v in valores(propio, proyecto)],
                    estilo='border-top:2px solid currentColor;', fuerte=True)
    return cuerpo


def desglose_ticket(env, rec, conceptos):
    """Tabla del ticket: de que se compone su Costo Total, como se forma el costo de las requisiciones y el precio de venta."""
    total_valor = rec['costo_general'] or 0.0

    def valores(propio, proyecto):
        v = rec[propio] or 0.0
        return (v, (v / total_valor * 100.0) if total_valor else 0.0)

    # el porcentaje no es dinero: se arma aparte
    cuerpo = Markup('')
    i = 0
    while i < len(conceptos):
        etiqueta, propio, proyecto, nivel = conceptos[i]
        hijos = []
        j = i + 1
        while j < len(conceptos) and conceptos[j][3] == 1:
            hijos.append(conceptos[j])
            j += 1

        def celdas(campo):
            v = rec[campo] or 0.0
            pct = (v / total_valor * 100.0) if total_valor else 0.0
            return [_fmt(env, rec, v), Markup('%.1f %%') % pct]

        cuerpo += _fila([escape(etiqueta)] + celdas(propio), fuerte=bool(hijos))
        if hijos:
            suma = 0.0
            for h in hijos:
                suma += rec[h[1]] or 0.0
                cuerpo += _fila([escape(h[0])] + celdas(h[1]), estilo=SUB, sangria=True)
            dif = (rec[propio] or 0.0) - suma
            if abs(dif) > 0.005:
                pct = (dif / total_valor * 100.0) if total_valor else 0.0
                cuerpo += _fila([escape('Otros tipos'), _fmt(env, rec, dif), Markup('%.1f %%') % pct], estilo=SUB, sangria=True)
        i = j
    resto = total_valor - sum(rec[c[1]] or 0.0 for c in conceptos if c[3] == 0)
    if abs(resto) > 0.005:
        pct = (resto / total_valor * 100.0) if total_valor else 0.0
        cuerpo += _fila([escape('Ajuste según cálculo de Community'), _fmt(env, rec, resto),
                         Markup('%.1f %%') % pct], estilo=SUB)
    cuerpo += _fila([escape('Costo Total'), _fmt(env, rec, total_valor), Markup('100.0 %')],
                    estilo='border-top:2px solid currentColor;', fuerte=True)
    html = _titulo('Costo del ticket', 'Suma de lo que costó: plan, requisiciones de pago (lo facturado o pagado), trabajos y vehículo.')
    html += _tabla(['Concepto', 'Monto', '% del costo'], cuerpo, ancho='520px')

    pct = rec['margen_porcentaje'] if 'margen_porcentaje' in rec._fields else 0.0
    precio = Markup('')
    precio += _fila([escape('Costo Total'), _fmt(env, rec, total_valor)])
    precio += _fila([escape('Margen%s' % ((' (%.2f %%)' % pct) if pct else '')), _fmt(env, rec, rec['margen_monto'])])
    precio += _fila([escape('Precio sin IVA'), _fmt(env, rec, rec['precio_sin_iva'])], fuerte=True)
    precio += _fila([escape('IVA'), _fmt(env, rec, rec['iva_monto'])])
    precio += _fila([escape('Precio total'), _fmt(env, rec, rec['precio_total'])],
                    estilo='border-top:2px solid currentColor;', fuerte=True)
    html += _titulo('Precio de venta')
    html += _tabla(['Concepto', 'Monto'], precio, ancho='520px')

    fuente = Markup('')
    fuente += _fila([escape('Facturas vinculadas (base sin IVA)'), _fmt(env, rec, rec['costo_facturas'])])
    fuente += _fila([escape('Pagos registrados'), _fmt(env, rec, rec['costo_pagos'])])
    fuente += _fila([escape('Traslados de bodega'), _fmt(env, rec, rec['costo_traslados'])])
    if rec['costo_por_justificar']:
        fuente += _fila([escape('Por justificar (pagado - facturado)'), _fmt(env, rec, rec['costo_por_justificar'])])
    html += _titulo('Cómo se formó el costo de las requisiciones',
                    'Cada requisición cuenta lo MAYOR entre lo facturado y lo pagado, más los traslados de bodega. '
                    'Lo que se pidió no cuenta: solo importa el dinero que salió o la factura por pagar.')
    html += _tabla(['Fuente', 'Monto (suma de las requisiciones)'], fuente, ancho='520px')
    return html


def desglose_proyecto(env, rec, hijos, conceptos):
    """Dos tablas del ticket padre: por concepto (propio / hijos / total) y por ticket (padre e hijos con su desglose)."""
    def valores(propio, proyecto):
        p = rec[propio] or 0.0
        t = rec[proyecto] or 0.0
        return (p, t - p, t)

    cuerpo = _filas(env, rec, conceptos, valores, ('Costo Total', 'costo_general', 'costo_proyecto'))
    html = _titulo('Costos del proyecto por concepto',
                   'El ticket padre suma lo suyo más lo de cada ticket hijo, concepto por concepto.')
    html += _tabla(['Concepto', 'Propio (padre)', 'Tickets hijos', 'Total del proyecto'], cuerpo)

    columnas = [(c[0], c[1], c[2], c[3]) for c in conceptos]
    cab = ['Ticket'] + [('· ' if c[3] == 1 else '') + c[0] for c in columnas] + ['Costo Total']
    filas = Markup('')
    filas += _fila([escape('Padre: %s (propio)' % (rec.number or ''))] + [_fmt(env, rec, rec[c[1]]) for c in columnas]
                   + [_fmt(env, rec, rec['costo_general'])], fuerte=True)
    for h in hijos:
        nombre = '%s %s' % (h.number or '', (h.name or '')[:28])
        filas += _fila([escape('Hijo: ' + nombre.strip())] + [_fmt(env, rec, h[c[1]]) for c in columnas]
                       + [_fmt(env, rec, h['costo_general'])])
    filas += _fila([escape('Total del proyecto')] + [_fmt(env, rec, rec[c[2]]) for c in columnas] + [_fmt(env, rec, rec['costo_proyecto'])],
                   estilo='border-top:2px solid currentColor;', fuerte=True)
    html += _titulo('Costos del proyecto por ticket', 'Cada ticket (padre e hijos) con su propio desglose.')
    html += _tabla(cab, filas, ancho='100%', fuente='12px')
    return html
