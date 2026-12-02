# License LGPL-3.0
"""Propuestas de horas extra que llegan de Community (etapa 4, 2026-12-02).

Community calcula las horas extra de los técnicos con la jornada de su puesto y las valida el jefe de técnicos; lo
aprobado llega aquí como **propuesta** (upsert por `origin_ref`, el id del registro en Community). Recursos Humanos la
aprueba (escogiendo la jornada de hora extra) o la rechaza con motivo; **solo al aprobar se crea el `hr.overtime` real**
que alimenta la nómina. La decisión regresa a Community, que la jala por `search_read`."""
from odoo import api, fields, models
from odoo.exceptions import UserError

RRHH_GROUP = 'hr.group_hr_user'


class HrOvertimePropuesta(models.Model):
    _name = 'hr.overtime.propuesta'
    _description = 'Propuesta de horas extra (desde Community)'
    _inherit = ['mail.thread']
    _order = 'fecha desc, id desc'

    name = fields.Char(compute='_compute_name', store=True)
    origin_ref = fields.Char(string='Referencia en Community', required=True, index=True, copy=False, readonly=True)
    origin_base_url = fields.Char(readonly=True, copy=False)
    community_url = fields.Char(string='Ver en Community', compute='_compute_community_url')
    employee_id = fields.Many2one('hr.employee', string='Empleado', required=True, index=True, readonly=True)
    fecha = fields.Date(string='Día', required=True, readonly=True)
    horas_calculadas = fields.Float(string='Horas calculadas por el sistema', readonly=True, digits=(16, 2))
    horas_propuestas = fields.Float(string='Horas aprobadas por el jefe', readonly=True, digits=(16, 2))
    detalle = fields.Text(string='Períodos trabajados', readonly=True)
    tickets = fields.Char(string='Tickets', readonly=True)
    jefe = fields.Char(string='Aprobó el jefe', readonly=True)
    puesto = fields.Char(string='Puesto', readonly=True)
    jornada_origen = fields.Char(string='Jornada del puesto', readonly=True)
    state = fields.Selection(
        [('pendiente', 'Pendiente de RRHH'), ('aprobada', 'Aprobada'), ('rechazada', 'Rechazada')],
        string='Estado', default='pendiente', required=True, readonly=True, copy=False, index=True, tracking=True)
    shift_id = fields.Many2one('hr.overtime.shift', string='Jornada de hora extra', tracking=True,
                               help='Define cómo se paga esa hora extra. Obligatoria para aprobar.')
    shift_name = fields.Char(related='shift_id.name', string='Nombre de la jornada de hora extra')
    horas_aprobadas = fields.Float(string='Horas que se pagan', digits=(16, 2), tracking=True,
                                   help='Por defecto las que aprobó el jefe; Recursos Humanos puede ajustarlas.')
    overtime_id = fields.Many2one('hr.overtime', string='Horas extra de nómina', readonly=True, copy=False)
    motivo = fields.Char(string='Motivo (si se rechaza)')
    resolucion_fecha = fields.Datetime(string='Resuelta el', readonly=True, copy=False)
    resuelto_por = fields.Many2one('res.users', string='Resolvió', readonly=True, copy=False)

    _origin_uniq = models.Constraint(
        'unique(origin_ref)', 'Ya existe una propuesta con esa referencia de Community.')

    @api.depends('employee_id', 'fecha')
    def _compute_name(self):
        for rec in self:
            rec.name = '%s - %s' % (rec.employee_id.name or '', rec.fecha or '')

    @api.depends('origin_ref', 'origin_base_url')
    def _compute_community_url(self):
        for rec in self:
            base = (rec.origin_base_url or '').rstrip('/')
            rec.community_url = (
                '%s/web#id=%s&model=construtec.horas.extra&view_type=form' % (base, rec.origin_ref)
                if base and rec.origin_ref else False)

    # ------------------------------------------------------------------ lo que llama Community
    @api.model
    def sync_from_community(self, vals):
        """Upsert por `origin_ref`. Una propuesta que RRHH ya resolvió no se vuelve a tocar (devuelve su estado)."""
        vals = dict(vals or {})
        ref = str(vals.get('origin_ref') or '')
        if not ref:
            raise UserError(self.env._('Falta la referencia de Community (origin_ref).'))
        empleado = self.env['hr.employee'].sudo().with_context(active_test=False).browse(
            int(vals.get('employee_ref') or 0)).exists()
        if not empleado:
            raise UserError(self.env._(
                'No existe en Enterprise el empleado %s (referencia %s).', vals.get('employee_name'),
                vals.get('employee_ref')))
        existente = self.sudo().search([('origin_ref', '=', ref)], limit=1)
        if existente and existente.state != 'pendiente':
            return {'id': existente.id, 'state': existente.state}
        datos = {
            'origin_base_url': vals.get('origin_base_url') or False, 'employee_id': empleado.id,
            'fecha': vals.get('fecha'), 'horas_calculadas': vals.get('horas_calculadas') or 0.0,
            'horas_propuestas': vals.get('horas_propuestas') or 0.0, 'detalle': vals.get('detalle') or False,
            'tickets': vals.get('tickets') or False, 'jefe': vals.get('jefe') or False,
            'puesto': vals.get('puesto') or False, 'jornada_origen': vals.get('jornada') or False}
        if existente:
            existente.write(dict(datos, horas_aprobadas=datos['horas_propuestas']))
            rec = existente
        else:
            rec = self.sudo().create(dict(datos, origin_ref=ref, horas_aprobadas=datos['horas_propuestas']))
            rec.message_post(body=self.env._(
                'Propuesta recibida de Community: %(h)s horas extra del %(f)s, aprobadas por %(j)s.',
                h=rec.horas_propuestas, f=rec.fecha, j=rec.jefe or '-'))
        return {'id': rec.id, 'state': rec.state}

    # ------------------------------------------------------------------ decisión de Recursos Humanos
    def _validar_rrhh(self):
        if not self.env.user.has_group(RRHH_GROUP):
            raise UserError(self.env._('Solo Recursos Humanos puede resolver propuestas de horas extra.'))

    def action_aprobar(self):
        self._validar_rrhh()
        for rec in self.filtered(lambda r: r.state == 'pendiente'):
            if not rec.shift_id:
                raise UserError(self.env._('Elige la jornada de hora extra antes de aprobar.'))
            if rec.horas_aprobadas <= 0 or rec.horas_aprobadas > 24:
                raise UserError(self.env._('Las horas que se pagan deben ser mayores que 0 y no más de 24.'))
            overtime = self.env['hr.overtime'].create({
                'employee_id': rec.employee_id.id, 'date': rec.fecha, 'shift_id': rec.shift_id.id,
                'number_of_hours': rec.horas_aprobadas})
            rec.write({'state': 'aprobada', 'overtime_id': overtime.id, 'motivo': False,
                       'resolucion_fecha': fields.Datetime.now(), 'resuelto_por': self.env.user.id})
            rec.message_post(body=self.env._('Aprobada por %(u)s: %(h)s horas, jornada %(s)s.',
                                             u=self.env.user.name, h=rec.horas_aprobadas, s=rec.shift_id.name))
        return True

    def action_rechazar(self):
        self._validar_rrhh()
        for rec in self.filtered(lambda r: r.state == 'pendiente'):
            if not (rec.motivo or '').strip():
                raise UserError(self.env._('Escribe el motivo del rechazo.'))
            rec.write({'state': 'rechazada', 'resolucion_fecha': fields.Datetime.now(),
                       'resuelto_por': self.env.user.id})
            rec.message_post(body=self.env._('Rechazada por %(u)s: %(m)s', u=self.env.user.name, m=rec.motivo))
        return True
