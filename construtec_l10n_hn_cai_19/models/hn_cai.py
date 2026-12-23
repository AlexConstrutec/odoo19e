import re

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

# Códigos de tipo de documento fiscal (segmento 3 de la numeración de 16 dígitos).
DOCUMENT_TYPES = [
    ('01', '01 - Factura'),
    ('06', '06 - Nota de crédito'),
]
# Datos que ya no se pueden cambiar cuando el CAI tiene documentos emitidos.
LOCKED_FIELDS = {
    'name', 'company_id', 'journal_id', 'document_type', 'establishment',
    'emission_point', 'range_from', 'date_limit',
}


class ConstrutecHnCai(models.Model):
    _name = 'construtec.hn.cai'
    _description = 'CAI autorizado por el SAR (Honduras)'
    _order = 'company_id, journal_id, document_type, date_limit, range_from'
    _check_company_auto = True

    name = fields.Char('CAI', required=True, copy=False)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    journal_id = fields.Many2one(
        'account.journal', 'Diario de ventas', required=True, check_company=True,
        domain="[('type', '=', 'sale')]")
    document_type = fields.Selection(DOCUMENT_TYPES, 'Tipo de documento', required=True, default='01')
    establishment = fields.Char('Establecimiento', size=3, required=True, default='000')
    emission_point = fields.Char('Punto de emisión', size=3, required=True, default='001')
    range_from = fields.Integer('Correlativo inicial', required=True, default=1)
    range_to = fields.Integer('Correlativo final', required=True)
    next_number = fields.Integer(
        'Siguiente correlativo', copy=False,
        help='Se llena solo con el correlativo inicial. Súbalo si ya se emitieron documentos fuera de Odoo.')
    date_limit = fields.Date('Fecha límite de emisión', required=True)
    range_display = fields.Char('Rango autorizado', compute='_compute_range_display')
    remaining = fields.Integer('Disponibles', compute='_compute_state')
    state = fields.Selection(
        [('open', 'Vigente'), ('expired', 'Vencido'), ('exhausted', 'Agotado')],
        'Estado', compute='_compute_state')
    move_ids = fields.One2many('account.move', 'hn_cai_id', 'Documentos')
    move_count = fields.Integer(compute='_compute_move_count')

    _range_check = models.Constraint(
        'CHECK (range_from > 0 AND range_to >= range_from AND range_to <= 99999999)',
        'El rango autorizado no es válido (de 1 a 99999999, inicial menor o igual al final).')

    def _format_number(self, number):
        self.ensure_one()
        return f'{self.establishment}-{self.emission_point}-{self.document_type}-{number:08d}'

    @api.depends('establishment', 'emission_point', 'document_type', 'range_from', 'range_to')
    def _compute_range_display(self):
        for cai in self:
            cai.range_display = f'{cai._format_number(cai.range_from)} a {cai._format_number(cai.range_to)}'

    @api.depends('next_number', 'range_to', 'date_limit')
    def _compute_state(self):
        for cai in self:
            cai.remaining = max(cai.range_to - cai.next_number + 1, 0)
            if not cai.remaining:
                cai.state = 'exhausted'
            elif cai.date_limit and cai.date_limit < fields.Date.context_today(cai):
                cai.state = 'expired'
            else:
                cai.state = 'open'

    @api.depends('move_ids')
    def _compute_move_count(self):
        for cai in self:
            cai.move_count = len(cai.move_ids)

    @api.constrains('establishment', 'emission_point')
    def _check_codes(self):
        for cai in self:
            if not all(re.fullmatch(r'\d{3}', code or '') for code in (cai.establishment, cai.emission_point)):
                raise ValidationError('Establecimiento y punto de emisión deben tener 3 dígitos.')

    @api.constrains('company_id', 'establishment', 'emission_point', 'document_type', 'range_from', 'range_to')
    def _check_overlap(self):
        for cai in self:
            if self.with_context(active_test=False).search_count([
                ('id', '!=', cai.id),
                ('company_id', '=', cai.company_id.id),
                ('establishment', '=', cai.establishment),
                ('emission_point', '=', cai.emission_point),
                ('document_type', '=', cai.document_type),
                ('range_from', '<=', cai.range_to),
                ('range_to', '>=', cai.range_from),
            ], limit=1):
                raise ValidationError('El rango se traslapa con otro CAI del mismo punto de emisión y tipo.')

    @api.constrains('next_number', 'range_from', 'range_to')
    def _check_next_number(self):
        for cai in self:
            if not cai.range_from <= cai.next_number <= cai.range_to + 1:
                raise ValidationError('El siguiente correlativo está fuera del rango autorizado.')
            used = cai.sudo().move_ids.mapped('hn_fiscal_number')
            if used and cai.next_number <= max(int(number[-8:]) for number in used):
                raise ValidationError('El siguiente correlativo ya fue usado en un documento emitido.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('next_number'):
                vals['next_number'] = vals.get('range_from', 1)
        return super().create(vals_list)

    def write(self, vals):
        if LOCKED_FIELDS & set(vals) and self.sudo().move_ids:
            raise UserError('Este CAI ya tiene documentos emitidos; solo puede archivarlo o registrar uno nuevo.')
        return super().write(vals)

    def action_view_moves(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Documentos emitidos',
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('hn_cai_id', '=', self.id)],
            'context': {'create': False},
        }
