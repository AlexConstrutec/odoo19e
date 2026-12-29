"""Cálculo de los libros de Compras y Ventas. No genera archivos: entrega filas normalizadas
y páginas (folios), que usan igual el Excel y el PDF."""
from datetime import datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta

from odoo import api, models
from odoo.tools import float_round

TZ_GT = pytz.timezone('America/Guatemala')
MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre',
         'Octubre', 'Noviembre', 'Diciembre']
PEQUENO = ('FPEQ', 'FCAP', 'FAPE')
# Impuestos específicos del DTE: no forman parte de la base del IVA.
ARBITRIOS = (
    'monto_petroleo', 'monto_turismo_hospedaje', 'monto_turismo_pasajes', 'monto_timbre_prensa',
    'monto_bomberos', 'monto_tasa_municipal', 'monto_bebidas_alcoholicas', 'monto_tabaco',
    'monto_cemento', 'monto_bebidas_no_alcoholicas', 'monto_tarifa_portuaria',
)
ROWS_PER_PAGE = 45

# (clave, título, grupo, subgrupo, ancho Excel)
TEXT_COLUMNS = [
    ('fecha', 'Fecha', None, None, 9),
    ('establecimiento', 'Estab.', None, None, 5),
    ('tipo', 'Tipo', None, None, 5),
    ('estado', 'Est.', None, None, 3.5),
    ('serie', 'Serie', None, None, 9),
    ('numero', 'Número', None, None, 11),
    ('nit', 'NIT / DPI', None, None, 10),
    ('nombre', 'Nombre', None, None, 28),
]
AMOUNT_COLUMNS = {
    'compras': [
        ('loc_grav_b', 'Bienes', 'Local', 'Gravadas', 9),
        ('loc_grav_s', 'Servicios', 'Local', 'Gravadas', 9),
        ('loc_exe_b', 'Bienes', 'Local', 'Exentas / no afectas', 8),
        ('loc_exe_s', 'Servicios', 'Local', 'Exentas / no afectas', 8),
        ('imp_grav_b', 'Bienes', 'Importación', 'Gravadas', 8),
        ('imp_grav_s', 'Servicios', 'Importación', 'Gravadas', 8),
        ('imp_exe_b', 'Bienes', 'Importación', 'Exentas / no afectas', 8),
        ('imp_exe_s', 'Servicios', 'Importación', 'Exentas / no afectas', 8),
        ('peq_b', 'Bienes', 'Pequeño contribuyente', None, 8),
        ('peq_s', 'Servicios', 'Pequeño contribuyente', None, 8),
        ('arbitrios', 'IDP y otros', None, None, 8),
        ('iva', 'IVA', None, None, 9),
        ('total', 'TOTAL', None, None, 10),
    ],
    'ventas': [
        ('loc_grav_b', 'Bienes', 'Precio neto local', 'Gravadas', 11),
        ('loc_grav_s', 'Servicios', 'Precio neto local', 'Gravadas', 11),
        ('loc_exe_b', 'Bienes', 'Precio neto local', 'Exentas', 10),
        ('loc_exe_s', 'Servicios', 'Precio neto local', 'Exentas', 10),
        ('exp_b', 'Bienes', 'Exportaciones', None, 10),
        ('exp_s', 'Servicios', 'Exportaciones', None, 10),
        ('arbitrios', 'Otros impuestos', None, None, 9),
        ('iva', 'IVA', None, None, 10),
        ('total', 'TOTAL', None, None, 11),
    ],
}
TITLES = {
    'compras': 'LIBRO DE COMPRAS Y SERVICIOS RECIBIDOS',
    'ventas': 'LIBRO DE VENTAS Y SERVICIOS PRESTADOS',
}


def _gt_date(dt):
    """Fecha del documento en hora de Guatemala (los DTE se guardan en UTC)."""
    return pytz.utc.localize(dt).astimezone(TZ_GT).date() if dt else False


def _r(value):
    return float_round(value or 0.0, precision_digits=2)


class FiscalBookEngine(models.AbstractModel):
    _name = 'construtec.fiscal.book.engine'
    _description = 'Cálculo de libros fiscales'

    # ------------------------------------------------------------------ filas
    def _empty_row(self, book):
        row = {key: '' for key, *_ in TEXT_COLUMNS}
        row.update({key: 0.0 for key, *_ in AMOUNT_COLUMNS[book]})
        row.update({'date': False, 'autorizacion': '', 'partner_id': False,
                    'vinculo': 'local', 'referencia': ''})
        return row

    def _row_from_document(self, book, doc, move, company, warnings):
        row = self._empty_row(book)
        # El vendedor/comprador real: en compras normales es el emisor; en la Factura
        # Especial la emite Construtec y el vendedor viene como receptor.
        use_emisor = book == 'compras' and doc.direction == 'recibida'
        nit = doc.nit_emisor if use_emisor else doc.nit_receptor
        name = doc.nombre_emisor if use_emisor else doc.nombre_receptor
        partner = (move.partner_id if move else doc.partner_id)
        date = _gt_date(doc.fecha_certificacion)
        row.update({
            'date': date,
            'fecha': date.strftime('%d/%m/%Y'),
            'establecimiento': doc.codigo_establecimiento or company.codigo_establecimiento or '',
            'tipo': doc.tipo_dte,
            'estado': 'A' if doc.anulado else 'E',
            'serie': doc.serie or '',
            'numero': doc.numero_documento or '',
            'autorizacion': doc.numero_autorizacion or '',
            'nit': nit or partner.vat or '',
            'nombre': name or partner.name or '',
            'partner_id': partner.id,
            'referencia': move.name if move else '',
            'vinculo': (move.construtec_vinculo_venta if move else False) or 'local',
        })
        if doc.anulado:
            return row
        sign = -1.0 if doc.tipo_dte == 'NCRE' else 1.0
        rate = 1.0
        if doc.moneda_codigo and doc.moneda_codigo != company.currency_id.name:
            if move and move.currency_id != company.currency_id and move.amount_total:
                rate = abs(move.amount_total_signed / move.amount_total)
            else:
                warnings['moneda'].append(row['referencia'] or row['numero'])
        importacion = ((move.sat_tipo_compra if move else False) or doc.tipo_compra) == 'importacion'
        exportacion = book == 'ventas' and (
            doc.tipo_dte == 'FEXP' or (doc.exportacion or '').strip().lower() in ('si', 'sí'))
        # IVA, impuestos específicos y total salen del encabezado del DTE (lo certificado); las
        # líneas solo sirven para repartir la base entre bienes/servicios y gravado/exento. Las
        # líneas importadas con versiones viejas del lector traen IVA o base de combustible mal.
        pequeno = book == 'compras' and doc.tipo_dte in PEQUENO
        iva = 0.0 if pequeno else doc.monto_iva
        arbitrios = sum(doc[f] for f in ARBITRIOS)
        fixed, shared = {}, {}
        for line in doc.line_ids:
            kind = 's' if line.bien_o_servicio == 'S' else 'b'
            gravada = bool(iva) and abs(line.monto_iva) > 0.001
            if pequeno:
                key = 'peq_' + kind
            elif exportacion:
                key = 'exp_' + kind
            else:
                key = '%s_%s_%s' % ('imp' if importacion else 'loc', 'grav' if gravada else 'exe', kind)
            if gravada:
                shared[key] = shared.get(key, 0.0) + max(line.monto_sin_iva, 0.0)
            else:
                fixed[key] = fixed.get(key, 0.0) + line.monto_total
        base = doc.monto_total - iva - arbitrios
        if not doc.line_ids:
            shared = {('peq_s' if pequeno else 'exp_s' if exportacion else
                       '%s_%s_s' % ('imp' if importacion else 'loc', 'grav' if iva else 'exe')): 1.0}
        # Con líneas gravadas, lo exento va tal cual y lo demás se reparte entre las gravadas;
        # sin gravadas, todo el total neto se reparte entre las exentas.
        if shared:
            resto = base - sum(fixed.values())
            weights = shared
            amounts = dict(fixed)
        else:
            resto, weights, amounts = base, fixed, {}
        total_weight = sum(weights.values())
        keys = list(weights)
        pending = _r(resto)
        for index, key in enumerate(keys):
            part = pending if index == len(keys) - 1 else _r(
                resto * (weights[key] / total_weight if total_weight else 1.0 / len(keys)))
            pending = _r(pending - part)
            amounts[key] = amounts.get(key, 0.0) + part
        for key, value in amounts.items():
            row[key] = sign * rate * value
        row['iva'] = sign * rate * iva
        row['arbitrios'] = sign * rate * arbitrios
        self._close_row(book, row)
        gravado = sum(row[k] for k in row if '_grav_' in k)
        if iva and not exportacion and abs(gravado * 0.12 - row['iva']) > max(0.10, abs(row['iva']) * 0.005):
            warnings['cuadre'].append('%s %s (base %.2f, IVA %.2f)' % (
                row['serie'], row['numero'], gravado, row['iva']))
        return row

    def _row_from_move(self, book, move, company):
        """Factura sin Documento SAT: se toma de la contabilidad."""
        row = self._empty_row(book)
        date = move.invoice_date or move.date
        refund = move.move_type in ('in_refund', 'out_refund')
        row.update({
            'date': date,
            'fecha': date.strftime('%d/%m/%Y'),
            'establecimiento': company.codigo_establecimiento or '',
            'tipo': move.sat_tipo_dte or ('NCRE' if refund else 'FACT'),
            'estado': 'E',
            'serie': move.fel_serie or '',
            'numero': move.fel_numero or move.ref or move.name,
            'autorizacion': move.fel_numero_autorizacion or '',
            'nit': move.partner_id.vat or '',
            'nombre': move.partner_id.name or '',
            'partner_id': move.partner_id.id,
            'referencia': move.name,
            'vinculo': move.construtec_vinculo_venta or 'local',
        })
        sign = -1.0 if refund else 1.0
        rate = abs(move.amount_total_signed / move.amount_total) if move.amount_total else 1.0
        iva_lines = move.line_ids.filtered(
            lambda l: l.tax_line_id and l.tax_line_id.amount == 12 and l.tax_line_id.amount_type == 'percent')
        for line in move.invoice_line_ids.filtered(lambda l: l.display_type == 'product'):
            service = line.sat_bien_o_servicio == 'S' or (
                not line.sat_bien_o_servicio and line.product_id.type == 'service')
            kind = 's' if service else 'b'
            gravada = any(t.amount == 12 and t.amount_type == 'percent' for t in line.tax_ids)
            if book == 'compras' and row['tipo'] in PEQUENO:
                key = 'peq_' + kind
            else:
                key = '%s_%s_%s' % ('imp' if move.sat_tipo_compra == 'importacion' else 'loc',
                                    'grav' if gravada else 'exe', kind)
            row[key] += sign * rate * line.price_subtotal
        row['iva'] = sign * sum(abs(l.balance) for l in iva_lines)
        otros = move.line_ids.filtered(
            lambda l: l.tax_line_id and l not in iva_lines and l.tax_line_id.amount > 0)
        row['arbitrios'] = sign * sum(abs(l.balance) for l in otros)
        self._close_row(book, row)
        return row

    def _close_row(self, book, row):
        keys = [k for k, *_ in AMOUNT_COLUMNS[book] if k != 'total']
        for key in keys:
            row[key] = _r(row[key])
        row['total'] = _r(sum(row[k] for k in keys))

    # ------------------------------------------------------------- selección
    def _move_domain(self, book, company, date_from, date_to, journals):
        types = ('in_invoice', 'in_refund') if book == 'compras' else ('out_invoice', 'out_refund')
        return [('company_id', '=', company.id), ('move_type', 'in', types),
                ('date', '>=', date_from), ('date', '<=', date_to), ('journal_id', 'in', journals.ids)]

    def _utc_range(self, date_from, date_to):
        def utc(day):
            return TZ_GT.localize(datetime.combine(day, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
        return utc(date_from), utc(date_to + timedelta(days=1))

    def _rows_compras(self, company, date_from, date_to, journals, warnings):
        Move = self.env['account.move']
        domain = self._move_domain('compras', company, date_from, date_to, journals)
        rows = []
        seen = set()
        limite = date_from.replace(day=1) - relativedelta(months=2)
        for move in Move.search(domain + [('state', '=', 'posted')]):
            doc = move.sat_document_id
            if doc.tipo_dte == 'CIVA':
                warnings['constancias'].append(move.name)
                continue
            if doc:
                if doc.id in seen:
                    warnings['duplicado'].append('%s %s' % (doc.serie, doc.numero_documento))
                    continue
                seen.add(doc.id)
                row = self._row_from_document('compras', doc, move, company, warnings)
                if doc.anulado:
                    warnings['anulada_contabilizada'].append(move.name)
            else:
                row = self._row_from_move('compras', move, company)
                warnings['sin_dte'].append(move.name)
            if row['date'] < limite:
                warnings['fuera_plazo'].append('%s (%s)' % (move.name, row['fecha']))
            rows.append(row)
        drafts = Move.search_count(domain + [('state', '=', 'draft')])
        if drafts:
            warnings['borrador'].append(str(drafts))
        start, end = self._utc_range(date_from, date_to)
        pending = self.env['construtec.sat.document'].search([
            ('company_id', '=', company.id), ('anulado', '!=', True), ('move_id', '=', False),
            ('fecha_certificacion', '>=', start), ('fecha_certificacion', '<', end),
            ('tipo_dte', '!=', 'CIVA'),
            '|', ('direction', '=', 'recibida'), ('tipo_dte', '=', 'FESP')])
        if pending:
            warnings['pendientes'].append('%d documentos, Q%s' % (
                len(pending), '{:,.2f}'.format(sum(pending.mapped('monto_total')))))
        return rows

    def _rows_ventas(self, company, date_from, date_to, journals, warnings):
        """Las ventas van en el mes en que se emitió el DTE, esté o no contabilizado."""
        start, end = self._utc_range(date_from, date_to)
        docs = self.env['construtec.sat.document'].search([
            ('company_id', '=', company.id), ('direction', '=', 'emitida'),
            ('tipo_dte', 'not in', ('FESP', 'CIVA')),
            ('fecha_certificacion', '>=', start), ('fecha_certificacion', '<', end)])
        rows = []
        for doc in docs:
            move = doc.move_id if doc.move_id.state == 'posted' else doc.move_id.browse()
            if move and move.journal_id not in journals:
                continue
            if not move and not doc.anulado:
                warnings['sin_contabilizar'].append('%s %s' % (doc.serie, doc.numero_documento))
            rows.append(self._row_from_document('ventas', doc, move, company, warnings))
        domain = self._move_domain('ventas', company, date_from, date_to, journals)
        for move in self.env['account.move'].search(
                domain + [('state', '=', 'posted'), ('sat_document_id', '=', False)]):
            rows.append(self._row_from_move('ventas', move, company))
            warnings['sin_dte'].append(move.name)
        return rows

    # ------------------------------------------------------------- resultado
    @api.model
    def build(self, book, company, date_from, date_to, journals, folio_start=1, filters=None):
        """`filters` (partner_id, serie, numero, autorizacion) produce un listado, no el libro."""
        env = self.with_company(company).env
        engine = env[self._name]
        warnings = {k: [] for k in (
            'pendientes', 'borrador', 'sin_contabilizar', 'cuadre', 'fuera_plazo', 'anulada_contabilizada',
            'sin_dte', 'duplicado', 'moneda', 'constancias')}
        method = engine._rows_compras if book == 'compras' else engine._rows_ventas
        rows = method(company, date_from, date_to, journals, warnings)
        if filters:
            if filters.get('partner_id'):
                rows = [r for r in rows if r['partner_id'] == filters['partner_id']]
            for field in ('serie', 'numero', 'autorizacion'):
                value = (filters.get(field) or '').strip().lower()
                if value:
                    rows = [r for r in rows if value in (r[field] or '').lower()]
        rows.sort(key=lambda r: (r['date'], r['serie'], r['numero']))

        keys = [k for k, *_ in AMOUNT_COLUMNS[book]]
        totals = dict.fromkeys(keys, 0.0)
        pages = []
        chunks = [rows[i:i + ROWS_PER_PAGE] for i in range(0, len(rows), ROWS_PER_PAGE)] or [[]]
        for index, chunk in enumerate(chunks):
            vienen = dict(totals) if index else None
            for row in chunk:
                for key in keys:
                    totals[key] = _r(totals[key] + row[key])
            pages.append({'folio': folio_start + index, 'rows': chunk, 'vienen': vienen,
                          'van': dict(totals), 'last': index == len(chunks) - 1})
        by_type, linked = engine._summaries(book, rows)
        # El resumen va en una hoja propia cuando no cabe en la última.
        summary_lines = len(by_type) + len(linked) + 6
        summary_new_page = len(pages[-1]['rows']) + summary_lines > ROWS_PER_PAGE
        return {
            'book': book,
            'title': TITLES[book],
            'company': company.nombre_legal or company.name,
            'nit': company.vat or '',
            'period': 'Del %d de %s de %d al %d de %s de %d' % (
                date_from.day, MESES[date_from.month - 1], date_from.year,
                date_to.day, MESES[date_to.month - 1], date_to.year),
            'consulta': filters is not None,
            'columns': TEXT_COLUMNS + AMOUNT_COLUMNS[book],
            'text_keys': [c[0] for c in TEXT_COLUMNS],
            'amount_keys': keys,
            'rows': rows,
            'pages': pages,
            'totals': totals,
            'by_type': by_type,
            'linked': linked,
            'summary_new_page': summary_new_page,
            'folio_end': pages[-1]['folio'] + (1 if summary_new_page else 0),
            'warnings': warnings,
        }

    def _summaries(self, book, rows):
        def add(bucket, label, base, iva, total):
            item = bucket.setdefault(label, {'label': label, 'count': 0, 'base': 0.0, 'iva': 0.0, 'total': 0.0})
            item['count'] += 1
            item['base'] = _r(item['base'] + base)
            item['iva'] = _r(item['iva'] + iva)
            item['total'] = _r(item['total'] + total)

        by_type, linked = {}, {}
        amounts = [k for k, *_ in AMOUNT_COLUMNS[book] if k not in ('iva', 'total', 'arbitrios')]
        names = {'local': 'ventas locales', 'exportacion': 'exportación', 'exenta': 'personas exentas'}
        for row in rows:
            label = row['tipo'] + (' anuladas' if row['estado'] == 'A' else '')
            add(by_type, label, sum(row[k] for k in amounts), row['iva'], row['total'])
            if book != 'compras' or row['estado'] == 'A':
                continue
            for suffix, kind in (('_b', 'bienes'), ('_s', 'servicios')):
                for prefix, origin in (('loc', 'Compras locales'), ('imp', 'Importaciones'), ('peq', 'Compras locales')):
                    keys = [k for k in amounts if k.startswith(prefix) and k.endswith(suffix)]
                    base = sum(row[k] for k in keys)
                    if not base:
                        continue
                    total_grav = sum(row[k] for k in amounts if '_grav_' in k)
                    grav = sum(row[k] for k in keys if '_grav_' in k)
                    iva = row['iva'] * grav / total_grav if total_grav else 0.0
                    extra = ' de pequeño contribuyente' if prefix == 'peq' else ''
                    add(linked, '%s de %s%s - %s' % (origin, kind, extra, names[row['vinculo']]),
                        base, iva, base + iva)
        return ([by_type[k] for k in sorted(by_type)], [linked[k] for k in sorted(linked)])
