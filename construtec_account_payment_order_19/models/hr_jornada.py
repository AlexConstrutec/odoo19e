# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Jornada normal de trabajo por puesto (2026-11-30).

Catálogo de jornadas (un renglón por día de la semana con hora de entrada y de salida); cada Puesto (`hr.job`)
tiene UNA. Lo trabajado fuera de la jornada del puesto es hora extra (se detecta en Community con las tareas de los
tickets, ver `construtec_helpdesk_contrata_portal_19`). Vive en el módulo compartido para existir en Enterprise y
en Community; **manda Enterprise**: en Community es un espejo de solo lectura que escribe la sincronización de
empleados (mismo patrón que los niveles de puesto)."""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

# Contexto con el que la sincronización de Community pasa el candado de solo lectura.
CTX_SYNC = 'construtec_jornada_sync'
DIAS = [('0', 'Lunes'), ('1', 'Martes'), ('2', 'Miércoles'), ('3', 'Jueves'), ('4', 'Viernes'),
        ('5', 'Sábado'), ('6', 'Domingo')]  # misma numeración que date.weekday()


def _espejo(env):
    """En Community (rol Solicitante) las jornadas son un espejo: manda Enterprise."""
    return env.company.payment_order_role == 'solicitante' and not env.context.get(CTX_SYNC)


def _bloquear_si_espejo(env):
    if _espejo(env):
        raise UserError(env._(
            'Las jornadas de trabajo se administran en Enterprise y llegan aquí con la sincronización. '
            'Cámbialo allá y usa "Sincronizar ahora".'))


class HrJornada(models.Model):
    _name = 'hr.jornada'
    _description = 'Jornada normal de trabajo'
    _order = 'name'

    name = fields.Char(string='Jornada', required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', string='Compañía', default=lambda self: self.env.company)
    linea_ids = fields.One2many('hr.jornada.linea', 'jornada_id', string='Días de la jornada', copy=True)
    job_ids = fields.One2many('hr.job', 'jornada_id', string='Puestos')
    job_count = fields.Integer(string='Puestos', compute='_compute_job_count')
    horas_semana = fields.Float(string='Horas por semana', compute='_compute_horas_semana')
    resumen = fields.Char(string='Resumen', compute='_compute_horas_semana')
    enterprise_jornada_ref = fields.Char(
        string='Referencia en Enterprise', index=True, copy=False, readonly=True,
        help='Id de la jornada en Enterprise: solo lo usa la sincronización de Community para no duplicarla.')
    solo_lectura = fields.Boolean(compute='_compute_solo_lectura')

    _name_uniq = models.Constraint(
        'unique(name, company_id)', 'Ya existe una jornada con ese nombre en la compañía.')

    @api.depends('job_ids')
    def _compute_job_count(self):
        for jornada in self:
            jornada.job_count = len(jornada.job_ids)

    @api.depends('linea_ids.dia_semana', 'linea_ids.hora_inicio', 'linea_ids.hora_fin')
    def _compute_horas_semana(self):
        dias = dict(DIAS)
        for jornada in self:
            lineas = jornada.linea_ids.sorted(lambda l: l.dia_semana)
            jornada.horas_semana = sum(max(l.hora_fin - l.hora_inicio, 0.0) for l in lineas)
            jornada.resumen = ', '.join(
                '%s %s-%s' % (dias[l.dia_semana][:3], _hhmm(l.hora_inicio), _hhmm(l.hora_fin)) for l in lineas
            ) or False

    def _compute_solo_lectura(self):
        espejo = _espejo(self.env)
        for jornada in self:
            jornada.solo_lectura = espejo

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

    def _intervalo_del_dia(self, weekday):
        """(hora_inicio, hora_fin) de ese día de la semana (0 = lunes), o None si el día no es laborable.
        Gancho de la etapa de horas extra: lo que se trabaja fuera de este intervalo es hora extra."""
        self.ensure_one()
        linea = self.sudo().linea_ids.filtered(lambda l: l.dia_semana == str(weekday))[:1]
        return (linea.hora_inicio, linea.hora_fin) if linea else None


def _hhmm(valor):
    horas, minutos = divmod(round((valor or 0.0) * 60), 60)
    return '%02d:%02d' % (horas, minutos)


class HrJornadaLinea(models.Model):
    _name = 'hr.jornada.linea'
    _description = 'Día de una jornada de trabajo'
    _order = 'jornada_id, dia_semana'

    jornada_id = fields.Many2one('hr.jornada', string='Jornada', required=True, ondelete='cascade', index=True)
    dia_semana = fields.Selection(DIAS, string='Día', required=True)
    hora_inicio = fields.Float(string='Entrada', required=True, default=8.0,
                               help='Hora de entrada (24 h; 8.5 = 08:30).')
    hora_fin = fields.Float(string='Salida', required=True, default=17.0,
                            help='Hora de salida (24 h; 17.5 = 17:30). Todo lo trabajado antes de la entrada o '
                                 'después de la salida es hora extra; un día sin renglón no es laborable.')

    _dia_uniq = models.Constraint(
        'unique(jornada_id, dia_semana)', 'Cada día de la semana solo puede aparecer una vez en la jornada.')

    @api.constrains('hora_inicio', 'hora_fin')
    def _check_horas(self):
        for linea in self:
            if not (0.0 <= linea.hora_inicio < linea.hora_fin <= 24.0):
                raise ValidationError(self.env._(
                    'La salida debe ser después de la entrada y ambas entre 00:00 y 24:00 (%s).',
                    linea.jornada_id.name))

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


class HrJob(models.Model):
    _inherit = 'hr.job'

    jornada_id = fields.Many2one(
        'hr.jornada', string='Jornada normal', index=True, ondelete='set null',
        help='Jornada normal de trabajo del puesto. Lo trabajado fuera de ella es hora extra. Se define en '
             'Enterprise.')
    jornada_solo_lectura = fields.Boolean(compute='_compute_jornada_solo_lectura')

    def _compute_jornada_solo_lectura(self):
        espejo = _espejo(self.env)
        for puesto in self:
            puesto.jornada_solo_lectura = espejo

    @api.model_create_multi
    def create(self, vals_list):
        if any(v.get('jornada_id') for v in vals_list):
            _bloquear_si_espejo(self.env)
        return super().create(vals_list)

    def write(self, vals):
        if 'jornada_id' in vals:
            _bloquear_si_espejo(self.env)
        return super().write(vals)
