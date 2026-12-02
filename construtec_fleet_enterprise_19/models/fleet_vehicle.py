from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError


class FleetVehicle(models.Model):
    _inherit = 'fleet.vehicle'

    cargo_km = fields.Monetary(
        string='Cargo por kilómetro', currency_field='currency_id', tracking=True,
        help='Monto por kilómetro recorrido que se carga al ticket. Ya incluye todo (combustible, manejo, '
             'desgaste y una cierta depreciación). Lo define Finanzas; la depreciación contable es otra cosa.')
    cargo_km_fecha = fields.Date(
        string='Cargo revisado el', readonly=True, copy=False,
        help='Fecha en que Finanzas fijó o cambió por última vez el cargo por kilómetro.')
    parqueo_lat = fields.Float(string='Parqueo: latitud', digits=(10, 7), tracking=True)
    parqueo_lng = fields.Float(string='Parqueo: longitud', digits=(10, 7), tracking=True)
    parqueo_mapa = fields.Char(string='Mapa del parqueo', compute='_compute_parqueo_mapa')
    odometro_inicial = fields.Float(
        string='Odómetro inicial',
        help='Lectura con la que el vehículo entra al sistema. Community la usa como base para estimar el '
             'odómetro con los recorridos por GPS cuando el técnico no captura la lectura.')

    @api.depends('parqueo_lat', 'parqueo_lng')
    def _compute_parqueo_mapa(self):
        for rec in self:
            rec.parqueo_mapa = (
                'https://www.openstreetmap.org/?mlat=%s&mlon=%s#map=17/%s/%s'
                % (rec.parqueo_lat, rec.parqueo_lng, rec.parqueo_lat, rec.parqueo_lng)
                if rec.parqueo_lat or rec.parqueo_lng else False)

    @api.constrains('parqueo_lat', 'parqueo_lng', 'cargo_km', 'odometro_inicial')
    def _check_flota_valores(self):
        for rec in self:
            if not -90 <= rec.parqueo_lat <= 90 or not -180 <= rec.parqueo_lng <= 180:
                raise ValidationError(self.env._('La ubicación GPS del parqueo está fuera de rango.'))
            if bool(rec.parqueo_lat) != bool(rec.parqueo_lng):
                raise ValidationError(self.env._('Captura latitud y longitud del parqueo, o deja las dos vacías.'))
            if rec.cargo_km < 0 or rec.odometro_inicial < 0:
                raise ValidationError(self.env._('El cargo por kilómetro y el odómetro inicial no pueden ser negativos.'))

    def _check_finanzas_cargo(self, vals):
        if 'cargo_km' in vals and not self.env.su and not self.env.user.has_group('account.group_account_manager'):
            raise AccessError(self.env._('Solo Finanzas (Asesor de contabilidad) puede definir el cargo por kilómetro.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_finanzas_cargo(vals)
            if vals.get('cargo_km'):
                vals['cargo_km_fecha'] = fields.Date.context_today(self)
        return super().create(vals_list)

    def write(self, vals):
        self._check_finanzas_cargo(vals)
        if 'cargo_km' in vals:
            vals = dict(vals, cargo_km_fecha=fields.Date.context_today(self))
        return super().write(vals)
