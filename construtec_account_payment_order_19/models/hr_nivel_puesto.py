# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Nivel de puesto (2026-11-24): catálogo con el costo promedio de nómina de cada nivel.

Vive en el módulo compartido para existir igual en Enterprise y en Community. En Enterprise el costo se
CALCULA (construtec_hr_payroll_19, al validar recibos); en Community es un espejo que trae la sincronización
de empleados y sirve para costear el trabajo de un técnico en un ticket. Cada Puesto (`hr.job`) tiene UN nivel;
un nivel puede agrupar varios puestos. Los costos son del grupo "Costos de personal"."""
from odoo import api, fields, models
from odoo.exceptions import UserError

GRUPO_COSTOS = 'construtec_account_payment_order_19.group_costos_personal'
# Contexto con el que la sincronización de Community (el único que puede escribir ahí) pasa el candado.
CTX_SYNC = 'construtec_nivel_sync'


def _enterprise_manda(env):
    """En Community (rol Solicitante) los niveles de puesto son un espejo: manda Enterprise."""
    return env.company.payment_order_role == 'solicitante' and not env.context.get(CTX_SYNC)


def _bloquear_si_espejo(env):
    if _enterprise_manda(env):
        raise UserError(env._(
            'Los niveles de puesto se administran en Enterprise y llegan aquí con la sincronización. '
            'Cámbialo allá y usa "Sincronizar ahora".'))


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
        string='Costo mensual (el más alto)', currency_field='currency_id', groups=GRUPO_COSTOS, readonly=True,
        help='Lo que cuesta al mes la persona que MÁS cuesta de este nivel en la última nómina (ya no se '
             'promedia, desde 2026-12-14): salario + bonificaciones + cargas patronales + reservas.')
    costo_promedio_dia = fields.Monetary(
        string='Costo por día (el más alto)', currency_field='currency_id', groups=GRUPO_COSTOS, readonly=True,
        help='Costo promedio mensual entre los días hábiles por mes de la compañía (22 por defecto). Es la '
             'tarifa con la que se costea el trabajo de un técnico en un ticket.')
    costo_promedio_hora = fields.Monetary(
        string='Costo por hora (el más alto)', currency_field='currency_id', groups=GRUPO_COSTOS, readonly=True,
        help='Costo promedio por día entre las horas por día de la compañía (8 por defecto).')
    hora_extra_base = fields.Monetary(
        string='Base de hora extra', currency_field='currency_id', groups=GRUPO_COSTOS, readonly=True,
        help='(Salario + bonificación fija + bonificación incentivo) / 30 / 8 de la persona que más cuesta del '
             'nivel. Multiplicada por el factor de la jornada (Diurna 1, Nocturna 1.5, Fin de semana 1.5, '
             'Asueto 2) da la tarifa de la hora extra.')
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

    solo_lectura = fields.Boolean(compute='_compute_solo_lectura')

    _name_uniq = models.Constraint(
        'unique(name, company_id)', 'Ya existe un nivel de puesto con ese nombre en la compañía.')

    def _compute_solo_lectura(self):
        espejo = _enterprise_manda(self.env)
        for nivel in self:
            nivel.solo_lectura = espejo

    @api.model_create_multi
    def create(self, vals_list):
        _bloquear_si_espejo(self.env)
        return super().create(vals_list)

    def write(self, vals):
        _bloquear_si_espejo(self.env)
        return super().write(vals)

    def unlink(self):
        _bloquear_si_espejo(self.env)
        return super().unlink()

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
    nivel_solo_lectura = fields.Boolean(compute='_compute_nivel_solo_lectura')

    def _compute_nivel_solo_lectura(self):
        espejo = _enterprise_manda(self.env)
        for puesto in self:
            puesto.nivel_solo_lectura = espejo

    @api.model_create_multi
    def create(self, vals_list):
        if any(v.get('nivel_puesto_id') for v in vals_list):
            _bloquear_si_espejo(self.env)
        return super().create(vals_list)

    def write(self, vals):
        if 'nivel_puesto_id' in vals:
            _bloquear_si_espejo(self.env)
        return super().write(vals)


class HrHoraExtraJornada(models.Model):
    """Jornadas de hora extra y su factor (Diurna 1, Nocturna 1.5, Fin de semana 1.5, Asueto 2), 2026-12-14.
    En Enterprise el factor vive en `hr.overtime.shift` (nómina); este catálogo es el espejo que Community trae
    con la sincronización de niveles para calcular la tarifa de hora extra en el cotizador."""
    _name = 'hr.hora.extra.jornada'
    _description = 'Jornada de hora extra (factor)'
    _order = 'factor, name'

    name = fields.Char(string='Jornada', required=True)
    factor = fields.Float(string='Factor', digits=(6, 2), required=True, default=1.0)
    active = fields.Boolean(default=True)
    enterprise_ref = fields.Char(string='Referencia en Enterprise', index=True, copy=False, readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        _bloquear_si_espejo(self.env)
        return super().create(vals_list)

    def write(self, vals):
        _bloquear_si_espejo(self.env)
        return super().write(vals)

    def unlink(self):
        _bloquear_si_espejo(self.env)
        return super().unlink()
