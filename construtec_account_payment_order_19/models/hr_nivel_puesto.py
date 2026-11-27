# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Nivel de puesto (2026-11-24): catálogo con el costo promedio de nómina de cada nivel.

Vive en el módulo compartido para existir igual en Enterprise y en Community. En Enterprise el costo se
CALCULA (construtec_hr_payroll_19, al validar recibos); en Community es un espejo que trae la sincronización
de empleados y sirve para costear el trabajo de un técnico en un ticket. Cada Puesto (`hr.job`) tiene UN nivel;
un nivel puede agrupar varios puestos. Los costos son del grupo "Costos de personal"."""
from odoo import api, fields, models

GRUPO_COSTOS = 'construtec_account_payment_order_19.group_costos_personal'


class HrNivelPuesto(models.Model):
    _name = 'hr.nivel.puesto'
    _description = 'Nivel de puesto'
    _order = 'name'

    name = fields.Char(string='Nivel de puesto', required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', string='Compañía', default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id', string='Moneda')
    job_ids = fields.One2many('hr.job', 'nivel_puesto_id', string='Puestos')
    job_count = fields.Integer(string='Puestos', compute='_compute_job_count')
    enterprise_nivel_ref = fields.Char(
        string='Referencia en Enterprise', index=True, copy=False, readonly=True,
        help='Id del nivel en Enterprise: solo lo usa la sincronización de Community para no duplicarlo.')

    # Costo promedio vigente = el del último período de nómina validado (se calcula en Enterprise).
    costo_promedio = fields.Monetary(
        string='Costo promedio mensual', currency_field='currency_id', groups=GRUPO_COSTOS, readonly=True,
        help='Lo que cuesta al mes, en promedio, una persona de este nivel en la última nómina validada: '
             'salario + bonificaciones + cargas patronales + reservas.')
    costo_promedio_dia = fields.Monetary(
        string='Costo promedio por día', currency_field='currency_id', groups=GRUPO_COSTOS, readonly=True,
        help='Costo promedio mensual entre los días hábiles por mes de la compañía (22 por defecto). Es la '
             'tarifa con la que se costea el trabajo de un técnico en un ticket.')
    costo_promedio_hora = fields.Monetary(
        string='Costo promedio por hora', currency_field='currency_id', groups=GRUPO_COSTOS, readonly=True,
        help='Costo promedio por día entre las horas por día de la compañía (8 por defecto).')
    salario_promedio = fields.Monetary(
        string='Salario promedio', currency_field='currency_id', groups=GRUPO_COSTOS, readonly=True)
    bonificacion_fija_promedio = fields.Monetary(
        string='Bonificación fija promedio', currency_field='currency_id', groups=GRUPO_COSTOS, readonly=True)
    bonificacion_incentivo_promedio = fields.Monetary(
        string='Bonificación incentivo promedio', currency_field='currency_id', groups=GRUPO_COSTOS,
        readonly=True)
    cargas_patronales_promedio = fields.Monetary(
        string='Cargas patronales promedio', currency_field='currency_id', groups=GRUPO_COSTOS, readonly=True,
        help='IGSS patronal (con su complemento), IRTRA e INTECAP.')
    reservas_promedio = fields.Monetary(
        string='Reservas promedio', currency_field='currency_id', groups=GRUPO_COSTOS, readonly=True,
        help='Aguinaldo, bono 14, indemnización y vacaciones.')
    empleados_promedio = fields.Integer(string='Personas en el promedio', groups=GRUPO_COSTOS, readonly=True)
    periodo_desde = fields.Date(string='Período desde', groups=GRUPO_COSTOS, readonly=True)
    periodo_hasta = fields.Date(string='Período hasta', groups=GRUPO_COSTOS, readonly=True)

    _name_uniq = models.Constraint(
        'unique(name, company_id)', 'Ya existe un nivel de puesto con ese nombre en la compañía.')

    @api.depends('job_ids')
    def _compute_job_count(self):
        for nivel in self:
            nivel.job_count = len(nivel.job_ids)


class HrJob(models.Model):
    _inherit = 'hr.job'

    nivel_puesto_id = fields.Many2one(
        'hr.nivel.puesto', string='Nivel de puesto', index=True, ondelete='set null',
        help='Cada puesto tiene un solo nivel; varios puestos pueden compartirlo. De él sale el costo '
             'promedio con el que se costea el trabajo de un técnico. Se define en Enterprise.')
