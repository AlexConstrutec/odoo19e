from odoo import fields, models


class FiscalBookIssue(models.Model):
    _name = 'construtec.fiscal.book.issue'
    _description = 'Libro fiscal emitido (control de folios)'
    _order = 'date_from desc, id desc'

    company_id = fields.Many2one('res.company', string='Compañía', required=True, index=True)
    book = fields.Selection([('compras', 'Compras'), ('ventas', 'Ventas')], string='Libro', required=True)
    date_from = fields.Date(string='Del', required=True)
    date_to = fields.Date(string='Al', required=True)
    folio_start = fields.Integer(string='Folio inicial', required=True)
    folio_end = fields.Integer(string='Folio final', required=True)
    journal_ids = fields.Many2many('account.journal', string='Diarios')
    document_count = fields.Integer(string='Documentos')
    amount_iva = fields.Float(string='IVA', digits=(16, 2))
    amount_total = fields.Float(string='Total', digits=(16, 2))
    attachment = fields.Binary(string='Archivo', attachment=True)
    attachment_name = fields.Char(string='Nombre del archivo')
