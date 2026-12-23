from odoo import api, fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = 'account.move'

    hn_requires_cai = fields.Boolean(compute='_compute_hn_requires_cai')
    hn_cai_id = fields.Many2one(
        'construtec.hn.cai', 'CAI', readonly=True, copy=False, index='btree_not_null', ondelete='restrict')
    hn_fiscal_number = fields.Char('Número fiscal (HN)', readonly=True, copy=False, tracking=True)
    hn_exempt_po = fields.Char('Orden de compra exenta', copy=False)
    hn_exoneration_cert = fields.Char('Constancia de registro de exonerado', copy=False)
    hn_sag_number = fields.Char('Registro SAG', copy=False)

    _hn_fiscal_number_unique = models.UniqueIndex(
        '(company_id, hn_fiscal_number) WHERE hn_fiscal_number IS NOT NULL',
        'Ya existe un documento con ese número fiscal.')

    @api.depends('move_type', 'journal_id.hn_use_cai', 'company_id.account_fiscal_country_id')
    def _compute_hn_requires_cai(self):
        for move in self:
            move.hn_requires_cai = (
                move.move_type in ('out_invoice', 'out_refund')
                and move.journal_id.hn_use_cai
                and move.company_id.account_fiscal_country_id.code == 'HN')

    def _post(self, soft=True):
        posted = super()._post(soft=soft)
        for move in posted.sorted(lambda m: (m.invoice_date or m.date, m.id)):
            if move.hn_requires_cai and not move.hn_fiscal_number:
                move._hn_assign_number()
        return posted

    def _hn_assign_number(self):
        self.ensure_one()
        document_type = '06' if self.move_type == 'out_refund' else '01'
        cai = self.env['construtec.hn.cai'].sudo().search([
            ('company_id', '=', self.company_id.id),
            ('journal_id', '=', self.journal_id.id),
            ('document_type', '=', document_type),
            ('date_limit', '>=', self.invoice_date),
        ], order='date_limit, range_from').filtered(lambda c: c.next_number <= c.range_to)[:1]
        if not cai:
            raise UserError(
                'No hay un CAI vigente con correlativos disponibles para %s en el diario "%s" a la fecha %s.' % (
                    'notas de crédito' if document_type == '06' else 'facturas',
                    self.journal_id.display_name, self.invoice_date))
        cai.lock_for_update()
        cai.invalidate_recordset(['next_number'])
        number = cai.next_number
        self.sudo().write({'hn_cai_id': cai.id, 'hn_fiscal_number': cai._format_number(number)})
        cai.next_number = number + 1

    @api.ondelete(at_uninstall=False)
    def _unlink_except_hn_numbered(self):
        if any(move.hn_fiscal_number for move in self):
            raise UserError('No se puede eliminar un documento con número fiscal; cancélelo.')

    def _get_name_invoice_report(self):
        self.ensure_one()
        if self.hn_cai_id:
            return 'construtec_l10n_hn_cai_19.report_invoice_document'
        return super()._get_name_invoice_report()

    # ------------------------------------------------------------------ Impresión

    def _hn_report_amounts(self):
        """Importes del pie de la factura, en la moneda del documento."""
        self.ensure_one()
        amounts = dict.fromkeys(
            ('exempt', 'exonerated', 'taxed_15', 'taxed_18', 'isv_15', 'isv_18', 'discount'), 0.0)
        is_exonerated = bool(self.hn_exoneration_cert or self.hn_exempt_po)
        for line in self.invoice_line_ids.filtered(lambda l: l.display_type == 'product'):
            rates = [t.amount for t in line.tax_ids.flatten_taxes_hierarchy() if t.amount_type == 'percent']
            if 15.0 in rates:
                amounts['taxed_15'] += line.price_subtotal
            elif 18.0 in rates:
                amounts['taxed_18'] += line.price_subtotal
            else:
                amounts['exonerated' if is_exonerated else 'exempt'] += line.price_subtotal
            if 0 < line.discount < 100:
                amounts['discount'] += line.price_subtotal / (1 - line.discount / 100) - line.price_subtotal
        for tax_line in self.line_ids.filtered('tax_line_id'):
            for rate, key in ((15.0, 'isv_15'), (18.0, 'isv_18')):
                if tax_line.tax_line_id.amount == rate:
                    amounts[key] += abs(tax_line.amount_currency)
        return amounts

    def _hn_amount_in_words(self):
        self.ensure_one()
        lang = self.env['res.lang'].search([('code', '=like', 'es%')], limit=1).code
        currency = self.currency_id.with_context(lang=lang or self.env.lang)
        return currency.amount_to_text(self.amount_total)
