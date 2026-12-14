# License LGPL-3.0
"""Costo promedio por nivel de puesto, calculado con la nómina (2026-11-24).

El catálogo (`hr.nivel.puesto`) y el campo `hr.job.nivel_puesto_id` viven en `construtec_account_payment_order_19`
para existir también en Community. Aquí está lo que solo tiene sentido con nómina: al validar los recibos de un
período se promedia lo que cuesta el personal de cada nivel (salario, bonificación fija, bonificación incentivo,
cargas patronales y reservas), por mes, por día y por hora, y cada período queda en un historial."""
import logging
from collections import defaultdict

from odoo import fields, models

_logger = logging.getLogger(__name__)

# Reglas de nómina que alimentan cada componente (códigos de `hr.salary.rule`).
CODIGOS_COSTO = {
    'salario': ('BASIC',),
    'bonificacion_fija': ('BOFIJ',),
    'bonificacion_incentivo': ('BONIN',),
    'cargas_patronales': ('IGSS PAT', 'CIGSSPAT', 'IRTRA', 'INTECAP'),
    'reservas': ('BONO14', 'AGUINALDO', 'INDM', 'VACAC'),
}
COMPONENTES = tuple(CODIGOS_COSTO)
# La bonificación fija SÍ suma al costo del nivel (decisión del usuario 2026-11-30). Se puede excluir desde la
# compañía ("Costo de personal") si algún día se prefiere no contar un monto que varía de persona a persona.
COMPONENTE_VARIABLE = 'bonificacion_fija'
# Estados de recibo que cuentan (2026-11-30). Se incluyen los que ya se generaron aunque todavía no estén
# validados/contabilizados (Borrador), para poder costear al personal mientras la nómina no se cierra. Un recibo
# cancelado nunca cuenta. Las estructuras "Histórico Excel" (nómina cargada del pasado) tampoco cuentan.
ESTADOS_COSTO = ('draft', 'validated', 'paid')
# Un recibo se considera prorrateado (ingreso a media quincena, ausencias, suspensión) si su salario es menor que
# el sueldo del contrato para ese período por más de este margen; entonces se lleva a un período completo.
TOLERANCIA_PRORRATEO = 1.02
DIAS_MES_DEFECTO = 22.0
HORAS_DIA_DEFECTO = 8.0


class HrNivelPuesto(models.Model):
    _inherit = 'hr.nivel.puesto'

    costo_ids = fields.One2many('hr.nivel.puesto.costo', 'nivel_id', string='Historial por período')

    def _factor_mensual(self, date_from, date_to):
        """Cuántos recibos como este caben en un mes: 2 si es quincena, 1 si es mensual."""
        dias = (date_to - date_from).days + 1
        if 13 <= dias <= 16:
            return 2.0
        if 27 <= dias <= 31:
            return 1.0
        return 30.0 / dias if dias > 0 else 1.0

    def _divisores(self, company):
        """Días hábiles por mes y horas por día de la compañía (módulo compartido; 22 y 8 por defecto)."""
        company = company.sudo()
        dias = company['costo_dias_mes'] if 'costo_dias_mes' in company._fields else 0.0
        horas = company['costo_horas_dia'] if 'costo_horas_dia' in company._fields else 0.0
        return dias or DIAS_MES_DEFECTO, horas or HORAS_DIA_DEFECTO

    def _escala_prorrateo(self, slip, salario, factor):
        """Cuánto hay que multiplicar un recibo para llevarlo a un período completo (>= 1). El sueldo completo
        del período es el sueldo mensual del contrato entre cuántos recibos caben en el mes. Un recibo de salario
        completo (o sin sueldo de contrato) no se toca; nunca se reduce."""
        sueldo = slip.version_id.wage if 'version_id' in slip._fields else 0.0
        if not sueldo or not salario or not factor:
            return 1.0
        escala = (sueldo / factor) / salario
        return escala if escala > TOLERANCIA_PRORRATEO else 1.0

    def _dominio_recibos(self):
        """Recibos que alimentan el costo: no cancelados y fuera de las estructuras históricas."""
        return [
            ('state', 'in', ESTADOS_COSTO),
            ('struct_id.name', 'not ilike', 'Histórico'),
            ('struct_id.name', 'not ilike', 'Historico')]

    def _recalcular_periodo(self, date_from, date_to):
        """Toma por nivel, de TODOS los recibos de ese período ya generados (Borrador, Validado o Pagado; ver
        ESTADOS_COSTO) y que no sean de una estructura histórica (no solo los de una nómina: cada departamento
        tiene la suya y un nivel puede estar en varias). Solo cuentan recibos con salario base calculado, o sea,
        la nómina regular y no las de horas extra, bonificaciones o prestaciones, ni un borrador sin calcular.
        Si entra algún recibo en Borrador el promedio del período queda marcado "provisional". Un recibo
        prorrateado (ingreso a media quincena, ausencias) se lleva a un período completo (`_escala_prorrateo`)
        para que no baje el promedio; el historial cuenta cuántos se normalizaron.
        Devuelve cuántos niveles se actualizaron."""
        slips = self.env['hr.payslip'].sudo().search(
            [('date_from', '=', date_from), ('date_to', '=', date_to)] + self._dominio_recibos())
        por_nivel = defaultdict(list)
        provisional = defaultdict(bool)
        prorrateados = defaultdict(int)
        for slip in slips:
            nivel = slip.employee_id.sudo().job_id.nivel_puesto_id
            if not nivel:
                continue
            valores = {
                componente: sum(slip.line_ids.filtered(lambda l, c=codigos: l.code in c).mapped('total'))
                for componente, codigos in CODIGOS_COSTO.items()}
            if not valores['salario']:
                continue
            factor = self._factor_mensual(slip.date_from, slip.date_to)
            escala = self._escala_prorrateo(slip, valores['salario'], factor)
            por_nivel[nivel].append({c: v * factor * escala for c, v in valores.items()})
            provisional[nivel] = provisional[nivel] or slip.state == 'draft'
            prorrateados[nivel] += escala > 1.0
        for nivel, filas in por_nivel.items():
            nivel._guardar_promedio(date_from, date_to, filas, provisional[nivel], prorrateados[nivel])
        return len(por_nivel)

    def _guardar_promedio(self, date_from, date_to, filas, provisional=False, prorrateados=0):
        """Guarda el costo del nivel para el período. Desde 2026-12-14 NO se promedia: el nivel toma el costo
        de la persona que MÁS cuesta (indicación de la gerencia). Los campos siguen llamándose "promedio" para no
        romper la sincronización con Community, pero llevan el valor más alto. También guarda la base de la hora
        extra de esa persona: (salario + bonificación fija + bonificación incentivo) / 30 / 8, la misma base que
        usan las jornadas de horas extra; Community la multiplica por el factor de la jornada."""
        self.ensure_one()
        n = len(filas)
        company = (self.company_id or self.env.company).sudo()
        excluir_variable = (company['costo_nivel_excluir_bonificacion_fija']
                            if 'costo_nivel_excluir_bonificacion_fija' in company._fields else False)

        def _mensual(f):
            return sum(v for c, v in f.items() if c != COMPONENTE_VARIABLE or not excluir_variable)

        promedio = max(filas, key=_mensual)
        mensual = _mensual(promedio)
        dias, horas = self._divisores(self.company_id or self.env.company)
        hora_extra_base = (promedio['salario'] + promedio['bonificacion_fija']
                           + promedio['bonificacion_incentivo']) / 30.0 / 8.0
        vals = {
            'empleados': n, 'provisional': provisional, 'prorrateados': prorrateados, 'costo_mensual': mensual, 'costo_dia': mensual / dias,
            'costo_hora': mensual / dias / horas, 'hora_extra_base': hora_extra_base,
            **{c: promedio[c] for c in COMPONENTES}}
        linea = self.sudo().costo_ids.filtered(lambda l: l.date_from == date_from and l.date_to == date_to)
        if linea:
            linea.write(vals)
        else:
            self.env['hr.nivel.puesto.costo'].sudo().create(
                dict(vals, nivel_id=self.id, date_from=date_from, date_to=date_to))
        # El nivel muestra el período más reciente; recalcular uno viejo no lo pisa.
        nivel = self.sudo()
        if not nivel.periodo_hasta or date_to >= nivel.periodo_hasta:
            nivel.write({
                'costo_promedio': mensual, 'costo_promedio_dia': vals['costo_dia'],
                'costo_promedio_hora': vals['costo_hora'], 'empleados_promedio': n,
                'hora_extra_base': hora_extra_base,
                'salario_promedio': promedio['salario'],
                'bonificacion_fija_promedio': promedio['bonificacion_fija'],
                'bonificacion_incentivo_promedio': promedio['bonificacion_incentivo'],
                'cargas_patronales_promedio': promedio['cargas_patronales'],
                'reservas_promedio': promedio['reservas'],
                'periodo_desde': date_from, 'periodo_hasta': date_to})

    def action_recalcular(self):
        """Recalcula con el período más reciente que tenga recibos generados de personal con nivel de puesto
        (aunque estén en Borrador, ver ESTADOS_COSTO) y que de verdad dé un cálculo: si el más nuevo solo
        tiene borradores sin calcular, sigue con el anterior."""
        recibos = self.env['hr.payslip'].sudo().search(
            [('employee_id.job_id.nivel_puesto_id', 'in', (self or self.search([])).ids)] + self._dominio_recibos(),
            order='date_to desc, id desc')
        periodos = []
        for recibo in recibos:
            periodo = (recibo.date_from, recibo.date_to)
            if periodo not in periodos:
                periodos.append(periodo)
        usados = []
        for date_from, date_to in periodos[:6]:
            if self._recalcular_periodo(date_from, date_to):
                usados.append((date_from, date_to))
        objetivo = self or self.search([])
        sin_calculo = objetivo.filtered(lambda n: not n.periodo_hasta)
        if not usados:
            mensaje = self.env._(
                'No hay recibos calculados de personal con nivel de puesto (revisa que los puestos tengan '
                'nivel, que los recibos estén calculados y que no sean de una estructura histórica).')
            tipo = 'warning'
        else:
            mensaje = self.env._(
                'Costo promedio calculado con %(n)s período(s), el más reciente %(a)s a %(b)s (incluye recibos '
                'generados aunque no estén validados).', n=len(usados), a=usados[0][0], b=usados[0][1])
            tipo = 'success'
            if sin_calculo:
                mensaje += ' ' + self.env._('Sin cálculo todavía: %s.', ', '.join(sin_calculo.mapped('name')))
                tipo = 'warning'
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'message': mensaje, 'type': tipo, 'sticky': False}}


class ResCompany(models.Model):
    _inherit = 'res.company'

    costo_nivel_excluir_bonificacion_fija = fields.Boolean(
        string='Excluir la bonificación fija del costo por nivel', default=False,
        groups='construtec_account_payment_order_19.group_costos_personal',
        help='Por defecto el costo promedio de un nivel de puesto es salario + bonificación fija + bonificación '
             'incentivo + cargas patronales + reservas. Actívalo para NO contar la bonificación fija (varía mucho '
             'de persona a persona). Después usa "Recalcular" en los niveles.')


class HrNivelPuestoCosto(models.Model):
    _name = 'hr.nivel.puesto.costo'
    _description = 'Costo promedio de un nivel de puesto en un período de nómina'
    _order = 'date_to desc, id desc'

    nivel_id = fields.Many2one('hr.nivel.puesto', string='Nivel de puesto', required=True,
                               ondelete='cascade', index=True)
    currency_id = fields.Many2one(related='nivel_id.currency_id')
    date_from = fields.Date(string='Desde', required=True)
    date_to = fields.Date(string='Hasta', required=True)
    empleados = fields.Integer(string='Personas', help='Cuántos recibos entraron en el promedio.')
    prorrateados = fields.Integer(
        string='Prorrateados', help='Cuántos de esos recibos eran prorrateados (ingreso a media quincena, '
        'ausencias, suspensión) y se llevaron a un período completo antes de promediar.')
    provisional = fields.Boolean(
        string='Provisional',
        help='Entró al menos un recibo todavía en Borrador (generado pero no validado). Al validar la nómina '
             'se recalcula solo y deja de ser provisional.')
    salario = fields.Monetary(string='Salario', currency_field='currency_id')
    bonificacion_fija = fields.Monetary(string='Bonificación fija', currency_field='currency_id')
    bonificacion_incentivo = fields.Monetary(string='Bonificación incentivo', currency_field='currency_id')
    cargas_patronales = fields.Monetary(string='Cargas patronales', currency_field='currency_id')
    reservas = fields.Monetary(string='Reservas', currency_field='currency_id')
    costo_mensual = fields.Monetary(string='Costo mensual', currency_field='currency_id')
    costo_dia = fields.Monetary(string='Costo por día', currency_field='currency_id')
    costo_hora = fields.Monetary(string='Costo por hora', currency_field='currency_id')
    hora_extra_base = fields.Monetary(string='Base hora extra', currency_field='currency_id')

    _periodo_uniq = models.Constraint(
        'unique(nivel_id, date_from, date_to)', 'Ya hay un promedio de ese nivel para ese período.')


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    def action_payslip_done(self):
        """Al validar recibos se recalcula el promedio de cada nivel para los períodos afectados. Es un
        cálculo auxiliar: si fallara, la nómina se valida igual."""
        res = super().action_payslip_done()
        try:
            # Punto de guardado: un error de SQL aquí no debe abortar la transacción de la nómina.
            with self.env.cr.savepoint():
                for date_from, date_to in {(s.date_from, s.date_to) for s in self}:
                    self.env['hr.nivel.puesto'].sudo()._recalcular_periodo(date_from, date_to)
        except Exception:  # noqa: BLE001 - nunca bloquear la validación de la nómina
            _logger.exception('No se pudo recalcular el costo promedio por nivel de puesto')
        return res
