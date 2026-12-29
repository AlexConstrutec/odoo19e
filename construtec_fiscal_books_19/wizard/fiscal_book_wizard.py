import base64
import io

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models.fiscal_book import MESES

WARNING_LABELS = {
    'pendientes': 'Documentos SAT recibidos sin contabilizar (no entran al libro y no dan crédito fiscal)',
    'borrador': 'Facturas en borrador en el período (no entran al libro)',
    'sin_contabilizar': 'Ventas certificadas sin factura contabilizada (sí entran al libro)',
    'cuadre': 'Documentos cuyo IVA no es el 12% de la base gravada (revisar)',
    'fuera_plazo': 'Compras de más de dos meses antes del período (art. 20 Ley del IVA)',
    'anulada_contabilizada': 'Facturas contabilizadas cuyo DTE está anulado (salen en cero)',
    'sin_dte': 'Facturas sin Documento SAT (tomadas de la contabilidad)',
    'duplicado': 'Documentos SAT con más de una factura (se incluyen una vez)',
    'moneda': 'Documentos en otra moneda sin tipo de cambio en la factura',
    'constancias': 'Constancias de IVA omitidas del libro de compras',
}


class FiscalBookWizard(models.TransientModel):
    _name = 'construtec.fiscal.book.wizard'
    _description = 'Informes formales'

    company_id = fields.Many2one('res.company', string='Compañía', required=True,
                                 default=lambda self: self.env.company)
    book = fields.Selection([('compras', 'Libro de Compras'), ('ventas', 'Libro de Ventas')],
                            string='Libro', required=True, default='compras')
    date_from = fields.Date(string='Del', required=True, default=lambda self: self._previous_month())
    date_to = fields.Date(string='Al', required=True,
                          default=lambda self: self._previous_month() + relativedelta(months=1, days=-1))
    con_encabezado = fields.Boolean(string='Con encabezado y folio', default=True)
    journal_ids = fields.Many2many('account.journal', string='Diarios',
                                   compute='_compute_journal_ids', store=True, readonly=False)
    journal_type = fields.Char(compute='_compute_journal_type')
    output = fields.Selection([('xlsx', 'Excel'), ('pdf', 'PDF')], string='Formato', required=True,
                              default='xlsx')
    folio_start = fields.Integer(string='Folio inicial', compute='_compute_folio_start', store=True,
                                 readonly=False)
    partner_id = fields.Many2one('res.partner', string='Proveedor / Cliente')
    serie = fields.Char(string='Serie FEL')
    numero = fields.Char(string='Número FEL')
    autorizacion = fields.Char(string='No. Autorización')
    preview = fields.Html(string='Revisión', readonly=True, sanitize=False)
    data = fields.Binary(string='Archivo', readonly=True)
    name = fields.Char(string='Nombre del archivo', readonly=True)

    def _previous_month(self):
        return fields.Date.context_today(self).replace(day=1) - relativedelta(months=1)

    @api.depends('book')
    def _compute_journal_type(self):
        for wizard in self:
            wizard.journal_type = 'purchase' if wizard.book == 'compras' else 'sale'

    @api.depends('book', 'company_id')
    def _compute_journal_ids(self):
        for wizard in self:
            wizard.journal_ids = self.env['account.journal'].search([
                ('company_id', '=', wizard.company_id.id),
                ('type', '=', 'purchase' if wizard.book == 'compras' else 'sale')])

    @api.depends('book', 'company_id', 'date_from', 'date_to')
    def _compute_folio_start(self):
        """Reimpresión del mismo período: mismo folio. Período nuevo: el siguiente libre."""
        Issue = self.env['construtec.fiscal.book.issue']
        for wizard in self:
            base = [('company_id', '=', wizard.company_id.id), ('book', '=', wizard.book)]
            same = Issue.search(base + [('date_from', '=', wizard.date_from), ('date_to', '=', wizard.date_to)],
                                order='id desc', limit=1)
            last = Issue.search(base, order='folio_end desc', limit=1)
            wizard.folio_start = same.folio_start if same else (last.folio_end + 1 if last else 1)

    def _filters(self):
        """Con cualquier búsqueda el resultado es un listado parcial, no el libro."""
        self.ensure_one()
        filters = {'partner_id': self.partner_id.id, 'serie': (self.serie or '').strip(),
                   'numero': (self.numero or '').strip(), 'autorizacion': (self.autorizacion or '').strip()}
        return filters if any(filters.values()) else None

    def _get_book(self):
        self.ensure_one()
        if self.company_id not in self.env.companies:
            raise UserError('No tiene acceso a esa compañía.')
        if not self.journal_ids:
            raise UserError('Seleccione al menos un diario.')
        if self.date_to < self.date_from:
            raise UserError('La fecha "Al" debe ser igual o posterior a la fecha "Del".')
        if self.date_from.year != self.date_to.year:
            raise UserError('Las fechas deben ser del mismo año.')
        book = self.env['construtec.fiscal.book.engine'].build(
            self.book, self.company_id, self.date_from, self.date_to, self.journal_ids,
            folio_start=max(self.folio_start, 1), filters=self._filters())
        book['header'] = self.con_encabezado and not book['consulta']
        return book

    def _preview_html(self, book):
        money = '{:,.2f}'.format
        html = Markup('<p><b>%s documentos</b> · IVA Q%s · Total Q%s · %s folio(s)</p>') % (
            len(book['rows']), money(book['totals']['iva']), money(book['totals']['total']),
            book['folio_end'] - book['pages'][0]['folio'] + 1)
        items = Markup()
        for key, values in book['warnings'].items():
            if not values:
                continue
            detail = ', '.join(values[:8]) + (' … (%d en total)' % len(values) if len(values) > 8 else '')
            items += Markup('<li><b>%s:</b> %s</li>') % (WARNING_LABELS[key], detail)
        if items:
            return html + Markup('<div class="alert alert-warning"><ul class="mb-0">%s</ul></div>') % items
        return html + Markup('<div class="alert alert-success">Sin observaciones.</div>')

    def _reopen(self):
        return {'type': 'ir.actions.act_window', 'name': 'Informes formales', 'res_model': self._name,
                'res_id': self.id, 'view_mode': 'form', 'target': 'new'}

    def action_review(self):
        self.ensure_one()
        self.write({'preview': self._preview_html(self._get_book()), 'data': False, 'name': False})
        return self._reopen()

    def action_generate(self):
        self.ensure_one()
        book = self._get_book()
        date_from, date_to = self.date_from, self.date_to
        label = 'Compras' if self.book == 'compras' else 'Ventas'
        prefix = 'Listado' if book['consulta'] else 'Libro'
        period = date_from.strftime('%Y-%m')
        if (date_to.year, date_to.month) != (date_from.year, date_from.month):
            period += ' a ' + date_to.strftime('%Y-%m')
        filename = '%s de %s %s.%s' % (prefix, label, period, self.output)
        if self.output == 'xlsx':
            content = self._render_xlsx(book)
        else:
            content = self.env['ir.actions.report']._render_qweb_pdf(
                'construtec_fiscal_books_19.action_report_fiscal_book', res_ids=self.ids,
                data={'wizard_id': self.id})[0]
        data = base64.b64encode(content)
        if book['header']:
            self.env['construtec.fiscal.book.issue'].create({
                'company_id': self.company_id.id, 'book': self.book,
                'date_from': date_from, 'date_to': date_to,
                'folio_start': book['pages'][0]['folio'], 'folio_end': book['folio_end'],
                'journal_ids': [(6, 0, self.journal_ids.ids)], 'document_count': len(book['rows']),
                'amount_iva': book['totals']['iva'], 'amount_total': book['totals']['total'],
                'attachment': data, 'attachment_name': filename,
            })
        self.write({'preview': self._preview_html(book), 'data': data, 'name': filename})
        return self._reopen()

    # ------------------------------------------------------------------ Excel
    def _render_xlsx(self, book):
        import xlsxwriter
        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {'in_memory': True})
        base = {'font_name': 'Arial', 'font_size': 7}

        def fmt(**extra):
            return workbook.add_format(dict(base, **extra))

        title = fmt(bold=True, align='center', font_size=9)
        center = fmt(align='center')
        right_bold = fmt(bold=True, align='right')
        head = fmt(bold=True, align='center', valign='vcenter', border=1, bg_color='#DDEBF7', text_wrap=True)
        text = fmt(border=1)
        money = fmt(border=1, num_format='#,##0.00;-#,##0.00')
        money_bold = fmt(border=1, bold=True, num_format='#,##0.00;-#,##0.00')
        label = fmt(border=1, bold=True, align='right')

        sheet = workbook.add_worksheet('Libro' if not book['consulta'] else 'Listado')
        sheet.set_landscape()
        sheet.set_paper(5)  # oficio / legal
        sheet.set_margins(0.25, 0.25, 0.3, 0.3)
        sheet.fit_to_pages(1, 0)
        sheet.set_default_row(9.6)
        columns = book['columns']
        last = len(columns) - 1
        first_amount = len(book['text_keys'])
        for index, column in enumerate(columns):
            sheet.set_column(index, index, column[4])

        def header(row, folio):
            if book['header']:
                sheet.write(row, last, 'Folio: %s' % folio, right_bold)
                row += 1
            if book['header'] or book['consulta']:
                heading = book['title'] if book['header'] else 'LISTADO FILTRADO (no es el libro) - ' + book['title']
                for value, style in ((heading, title), (book['company'], title),
                                     ('NIT: %s' % book['nit'], center), (book['period'], center),
                                     ('Cifras expresadas en quetzales', center)):
                    sheet.merge_range(row, 0, row, last, value, style)
                    row += 1
            # Encabezado de columnas en tres niveles, combinando las celdas repetidas.
            levels = [[c[2] or c[1], c[3] or (c[1] if c[2] else c[2] or c[1]), c[1]] for c in columns]
            done = set()
            for level in range(3):
                for col in range(len(columns)):
                    if (level, col) in done:
                        continue
                    value = levels[col][level]
                    end_col = col
                    while (end_col + 1 < len(columns) and columns[col][2]
                           and columns[end_col + 1][2] == columns[col][2]
                           and levels[end_col + 1][:level + 1] == levels[col][:level + 1]):
                        end_col += 1
                    end_level = level
                    while end_level < 2 and levels[col][end_level + 1] == value:
                        end_level += 1
                    for lv in range(level, end_level + 1):
                        for c in range(col, end_col + 1):
                            done.add((lv, c))
                    if end_level > level or end_col > col:
                        sheet.merge_range(row + level, col, row + end_level, end_col, value, head)
                    else:
                        sheet.write(row + level, col, value, head)
            return row + 3

        def totals_line(row, caption, values):
            sheet.merge_range(row, 0, row, first_amount - 1, caption, label)
            for offset, key in enumerate(book['amount_keys']):
                sheet.write_number(row, first_amount + offset, values[key], money_bold)

        row = 0
        breaks = []
        for page in book['pages']:
            if row:
                breaks.append(row)
            row = header(row, page['folio'])
            if page['vienen']:
                totals_line(row, 'VIENEN', page['vienen'])
                row += 1
            for line in page['rows']:
                for index, key in enumerate(book['text_keys']):
                    value = line[key]
                    if key == 'nombre':
                        value = value[:42]
                    sheet.write_string(row, index, str(value), text)
                for offset, key in enumerate(book['amount_keys']):
                    sheet.write_number(row, first_amount + offset, line[key], money)
                row += 1
            totals_line(row, 'TOTALES' if page['last'] else 'VAN', page['van'])
            row += 2

        if book['summary_new_page']:
            breaks.append(row)
            if book['header']:
                sheet.write(row, last, 'Folio: %s' % book['folio_end'], right_bold)
                row += 2
        for caption, items in (('RESUMEN POR TIPO DE DOCUMENTO', book['by_type']),
                               ('RESUMEN DEL PERÍODO (art. 38 Reglamento del IVA)', book['linked'])):
            if not items:
                continue
            sheet.merge_range(row, 0, row, first_amount + 2, caption, head)
            row += 1
            sheet.merge_range(row, 0, row, first_amount - 2, 'Concepto', head)
            for col, value in enumerate(('Docs.', 'Base', 'IVA', 'Total'), first_amount - 1):
                sheet.write(row, col, value, head)
            row += 1
            for item in items:
                sheet.merge_range(row, 0, row, first_amount - 2, item['label'], text)
                sheet.write_number(row, first_amount - 1, item['count'], text)
                for col, key in enumerate(('base', 'iva', 'total'), first_amount):
                    sheet.write_number(row, col, item[key], money)
                row += 1
            row += 1
        sheet.set_h_pagebreaks(breaks)
        workbook.close()
        return buffer.getvalue()


class ReportFiscalBook(models.AbstractModel):
    _name = 'report.construtec_fiscal_books_19.report_fiscal_book'
    _description = 'PDF de libros fiscales'

    @api.model
    def _get_report_values(self, docids, data=None):
        wizard = self.env['construtec.fiscal.book.wizard'].browse(docids or (data or {}).get('wizard_id'))
        return {
            'doc_ids': wizard.ids,
            'doc_model': wizard._name,
            'docs': wizard,
            'book': wizard._get_book(),
            'money': '{:,.2f}'.format,
        }
