# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
import logging
import unicodedata

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.addons.construtec_analytic_geo_19.tools.maps import maps_links
from odoo.addons.construtec_account_payment_order_19.tools.enterprise_sync_api import (
    EnterpriseSyncError, _jsonrpc, authenticate)

_logger = logging.getLogger(__name__)

GEO_FIELDS = ("region_id", "geo_latitude", "geo_longitude")
# La ubicación geográfica (coordenada, región, mapa) solo aplica a las cuentas de este plan.
GEO_PLAN_NAME = "ubicacion cliente"


def _norm(texto):
    """Minúsculas y sin tildes, para reconocer el plan aunque se escriba «Ubicación Cliente»."""
    texto = unicodedata.normalize("NFD", texto or "")
    return "".join(c for c in texto if unicodedata.category(c) != "Mn").strip().lower()


class AccountAnalyticAccount(models.Model):
    _inherit = "account.analytic.account"

    region_id = fields.Many2one(
        "construtec.region", string="Región", index=True, ondelete="restrict",
        help="Región de la ubicación (ruta de los tickets). Se empareja por nombre entre "
             "Community y Enterprise.")
    geo_latitude = fields.Float(string="Latitud", digits=(10, 7))
    geo_longitude = fields.Float(string="Longitud", digits=(10, 7))
    geo_map = fields.Char(
        string="Mapa", compute="_compute_geo_map", readonly=False,
        help="Solo sostiene el widget del mapa (no guarda nada): el pin se coloca con un clic. "
             "`readonly=False` es indispensable: un campo calculado es de solo lectura por "
             "defecto y el widget del mapa no deja seleccionar en solo lectura.")
    geo_write_date = fields.Datetime(
        string="Ubicación editada", readonly=True, copy=False,
        help="Cuándo se editó por última vez región/coordenada, en cualquiera de las dos "
             "bases. Si se edita en las dos antes de sincronizar, gana la edición más reciente.")
    geo_sync_state = fields.Selection(
        [("ok", "Sincronizada"), ("pending", "Pendiente de enviar"), ("error", "Error al enviar")],
        string="Estado de ubicación", default="ok", readonly=True, copy=False)
    geo_sync_error = fields.Char(string="Error de sincronización", readonly=True, copy=False)

    geo_applies = fields.Boolean(
        string="Usa ubicación geográfica", compute="_compute_geo_applies",
        help="Solo las cuentas del plan «UBICACION CLIENTE» llevan coordenada, región y mapa.")

    @api.depends("plan_id", "plan_id.name")
    def _compute_geo_applies(self):
        for rec in self:
            rec.geo_applies = _norm(rec.plan_id.name) == GEO_PLAN_NAME

    @api.model
    def _geo_plan_ids(self):
        """Ids de los planes de ubicación de cliente (normalmente uno)."""
        planes = self.env["account.analytic.plan"].sudo().search([])
        return planes.filtered(lambda p: _norm(p.name) == GEO_PLAN_NAME).ids

    def geo_maps_links(self):
        """Enlaces para abrir la ubicación en Google Maps / Waze / la app de mapas del teléfono
        (los usan los portales y el botón «Abrir en mapas»). Solo cuentas del plan «UBICACION CLIENTE»; sin coordenada busca por el nombre."""
        self.ensure_one()
        if not self.sudo().geo_applies:
            return {}
        # Sin coordenada se busca por nombre + código (así el botón no desaparece mientras nadie fije el pin).
        texto = " ".join(x for x in (self.name, self.code) if x)
        return maps_links(self.geo_latitude, self.geo_longitude, self.name, query=texto)

    def _compute_geo_map(self):
        for rec in self:
            rec.geo_map = False

    # ---------------------------------------------------------------- edición local
    def _geo_has_point(self, vals=None):
        """¿Tiene coordenada (la que se escribe, o la ya guardada)?"""
        self.ensure_one()
        vals = vals or {}
        lat = vals.get("geo_latitude", self.geo_latitude)
        lng = vals.get("geo_longitude", self.geo_longitude)
        return bool(lat or lng)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get("construtec_geo_skip"):
            Area = self.env["construtec.region.area"]
            cache = Area._geo_cache()
            for vals in vals_list:
                if cache and (vals.get("geo_latitude") or vals.get("geo_longitude")):
                    # la región se deduce de la coordenada (no se elige a mano)
                    vals["region_id"] = Area._geo_detect(
                        vals.get("geo_latitude") or 0.0, vals.get("geo_longitude") or 0.0, cache)
                if any(vals.get(f) for f in GEO_FIELDS):
                    vals.setdefault("geo_write_date", fields.Datetime.now())
                    vals.setdefault("geo_sync_state", self._geo_pending_state())
        return super().create(vals_list)

    def write(self, vals):
        if self.env.context.get("construtec_geo_skip") or not any(f in vals for f in GEO_FIELDS):
            return super().write(vals)
        Area = self.env["construtec.region.area"]
        cache = Area._geo_cache()
        coord_changed = "geo_latitude" in vals or "geo_longitude" in vals
        base = dict(vals, geo_write_date=fields.Datetime.now(),
                    geo_sync_state=self._geo_pending_state(), geo_sync_error=False)
        if not cache:
            return super().write(base)
        if "region_id" in vals and not self.env.context.get("construtec_geo_region_auto"):
            for rec in self:
                if rec._geo_has_point(vals):
                    raise UserError(
                        "La región de una cuenta con coordenada no se cambia a mano: se deduce del "
                        "área del mapa donde cae el punto. Para cambiarla, mueva la coordenada o "
                        "ajuste las áreas de las regiones.")
        if not coord_changed:
            return super().write(base)
        # La coordenada cambió: cada cuenta toma la región del área donde cae.
        res = True
        for rec in self:
            v = dict(base)
            v.pop("region_id", None)
            if rec._geo_has_point(vals):
                v["region_id"] = Area._geo_detect(
                    vals.get("geo_latitude", rec.geo_latitude) or 0.0,
                    vals.get("geo_longitude", rec.geo_longitude) or 0.0, cache)
            res = super(AccountAnalyticAccount, rec).write(v) and res
        return res

    @api.model
    def _geo_pending_state(self):
        """Solo la instalación Solicitante (Community) envía; Enterprise espera a que la jalen."""
        company = self.env.company
        if company.payment_order_role == "solicitante" and company.payment_order_sync_enabled:
            return "pending"
        return "ok"

    def _geo_payload(self):
        self.ensure_one()
        return {
            "region_name": self.region_id.name or False,
            "latitude": self.geo_latitude,
            "longitude": self.geo_longitude,
            "geo_write_date": self.geo_write_date and fields.Datetime.to_string(self.geo_write_date) or False,
        }

    def _geo_apply(self, payload):
        """Aplica un payload recibido (sin disparar de nuevo la lógica de edición local)."""
        self.ensure_one()
        region = self.env["construtec.region"]._find_or_create_by_name(payload.get("region_name"))
        lat = payload.get("latitude") or 0.0
        lng = payload.get("longitude") or 0.0
        region_id = region.id or False
        Area = self.env["construtec.region.area"]
        if (lat or lng) and Area._geo_areas_exist():
            # con áreas definidas, la región siempre se deduce de la coordenada
            region_id = Area._geo_detect(lat, lng)
        self.sudo().with_context(construtec_geo_skip=True).write({
            "region_id": region_id,
            "geo_latitude": lat,
            "geo_longitude": lng,
            "geo_write_date": payload.get("geo_write_date") or False,
            "geo_sync_state": "ok",
            "geo_sync_error": False,
        })

    # ---------------------------------------------------------------- lado Enterprise (RPC)
    def sync_geo_from_community(self, payload):
        """Método whitelisted, llamado por JSON-RPC desde Community: aplica la ubicación SOLO
        si la edición de Community es más reciente que la de aquí. Devuelve si se aplicó y,
        si no, la ubicación vigente de aquí para que Community la adopte (gana la más reciente)."""
        self.ensure_one()
        mine = self.geo_write_date
        theirs = fields.Datetime.to_datetime(payload.get("geo_write_date")) if payload.get("geo_write_date") else False
        if theirs and (not mine or theirs >= mine):
            self._geo_apply(payload)
            return {"applied": True}
        return dict(self._geo_payload(), applied=False)

    # ---------------------------------------------------------------- lado Community (cron)
    @api.model
    def _cron_sync_geo(self):
        """Solo Community (rol Solicitante con sync activa): 1) empuja lo pendiente/con error,
        2) jala la ubicación de Enterprise y la adopta si es más reciente que la local. Por
        cuenta: nunca aborta el lote entero por una falla."""
        for company in self.env["res.company"].sudo().search([]):
            if company.payment_order_role != "solicitante" or not company.payment_order_sync_enabled:
                continue
            try:
                company._geo_sync_company()
            except EnterpriseSyncError as exc:
                _logger.warning("Sincronización de ubicación falló para %s: %s", company.name, exc)

    @api.model
    def _geo_rpc(self, company, model, method, args, kwargs=None):
        uid = authenticate(company.payment_order_sync_url, company.payment_order_sync_db,
                           company.payment_order_sync_login, company.payment_order_sync_api_key)
        return _jsonrpc(
            company.payment_order_sync_url, "object", "execute_kw",
            [company.payment_order_sync_db, uid, company.payment_order_sync_api_key,
             model, method, args, kwargs or {}])


class ResCompany(models.Model):
    _inherit = "res.company"

    def _geo_sync_company(self):
        self.ensure_one()
        Account = self.env["account.analytic.account"].sudo()
        # 0) jalar las áreas de las regiones (Enterprise las dibuja; aquí solo se reciben)
        try:
            self._geo_pull_areas()
        except EnterpriseSyncError as exc:
            _logger.warning("No se pudieron jalar las áreas de regiones (¿Enterprise sin actualizar?): %s", exc)
        # 1) empujar
        for acc in Account.search([("geo_sync_state", "in", ("pending", "error")),
                                   ("enterprise_analytic_ref", "!=", False)]):
            try:
                res = Account._geo_rpc(
                    self, "account.analytic.account", "sync_geo_from_community",
                    [[int(acc.enterprise_analytic_ref)], acc._geo_payload()])
                if res.get("applied"):
                    acc.with_context(construtec_geo_skip=True).write(
                        {"geo_sync_state": "ok", "geo_sync_error": False})
                else:
                    acc._geo_apply(res)  # Enterprise tenía una edición más reciente
            except EnterpriseSyncError as exc:
                acc.with_context(construtec_geo_skip=True).write(
                    {"geo_sync_state": "error", "geo_sync_error": str(exc)[:250]})
        # 2) jalar
        remotos = Account._geo_rpc(
            self, "account.analytic.account", "search_read",
            [[("geo_write_date", "!=", False)]],
            {"fields": ["geo_latitude", "geo_longitude", "geo_write_date", "region_id"]})
        for rem in remotos:
            acc = Account.search([("enterprise_analytic_ref", "=", str(rem["id"]))], limit=1)
            if not acc or acc.geo_sync_state != "ok":
                continue
            theirs = fields.Datetime.to_datetime(rem["geo_write_date"])
            if not acc.geo_write_date or theirs > acc.geo_write_date:
                acc._geo_apply({
                    "region_name": rem["region_id"] and rem["region_id"][1] or False,
                    "latitude": rem["geo_latitude"], "longitude": rem["geo_longitude"],
                    "geo_write_date": rem["geo_write_date"]})

    def _geo_pull_areas(self):
        """Réplica local de las áreas de Enterprise: crea/actualiza por nombre y quita las que ya
        no existen allá. Si algo cambió, reclasifica las cuentas locales con coordenada."""
        self.ensure_one()
        Area = self.env["construtec.region.area"].sudo().with_context(
            construtec_geo_skip=True, active_test=False)
        remotas = self.env["account.analytic.account"]._geo_rpc(
            self, "construtec.region.area", "search_read", [[("active", "in", (True, False))]],
            {"fields": ["name", "region_id", "points", "active"], "context": {"active_test": False}})
        changed = False
        vistos = set()
        for rem in remotas:
            vistos.add(rem["name"])
            region = self.env["construtec.region"]._find_or_create_by_name(
                rem["region_id"] and rem["region_id"][1])
            vals = {"name": rem["name"], "region_id": region.id, "points": rem["points"] or False,
                    "active": rem["active"]}
            local = Area.search([("name", "=", rem["name"])], limit=1)
            if not local:
                Area.create(vals)
                changed = True
            elif any((local[k].id if k == "region_id" else local[k]) != v for k, v in vals.items()):
                local.write(vals)
                changed = True
        sobran = Area.search([("name", "not in", list(vistos))])
        if sobran:
            sobran.unlink()
            changed = True
        if changed:
            self.env["construtec.region.reclassify.wizard"]._reclassify(sync_now=False)
