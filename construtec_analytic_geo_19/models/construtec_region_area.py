# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Áreas dibujadas en el mapa que delimitan cada región.

La región de una cuenta analítica se deduce de su coordenada: se busca en qué área cae el punto.
Las áreas **se dibujan solo en Enterprise** (maestro); Community las jala en la sincronización de
ubicaciones y no las edita. Las áreas no pueden traslaparse; pueden compartir borde.
"""
import json
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

EPS = 1e-9


# ---------------------------------------------------------------------------- geometría pura
def parse_points(text):
    """'[[lat, lng], ...]' -> lista de (lat, lng); lanza ValueError si no es un polígono válido."""
    try:
        data = json.loads(text or "[]")
        pts = [(float(p[0]), float(p[1])) for p in data]
    except (TypeError, ValueError, IndexError, KeyError):
        raise ValueError("Formato de puntos inválido")
    if len(pts) < 3:
        raise ValueError("Un área necesita al menos 3 puntos")
    return pts


def _bbox(pts):
    lats = [p[0] for p in pts]
    lngs = [p[1] for p in pts]
    return min(lats), min(lngs), max(lats), max(lngs)


def _on_segment(p, a, b):
    cross = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    if abs(cross) > EPS:
        return False
    return (min(a[0], b[0]) - EPS <= p[0] <= max(a[0], b[0]) + EPS
            and min(a[1], b[1]) - EPS <= p[1] <= max(a[1], b[1]) + EPS)


def _on_boundary(p, pts):
    return any(_on_segment(p, pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts)))


def point_in_polygon(p, pts):
    """Dentro o sobre el borde (ray casting)."""
    if _on_boundary(p, pts):
        return True
    inside = False
    x, y = p[0], p[1]
    n = len(pts)
    j = n - 1
    for i in range(n):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _strictly_inside(p, pts):
    return point_in_polygon(p, pts) and not _on_boundary(p, pts)


def _orient(a, b, c):
    v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return 0 if abs(v) <= EPS else (1 if v > 0 else -1)


def _proper_cross(a, b, c, d):
    o1, o2, o3, o4 = _orient(a, b, c), _orient(a, b, d), _orient(c, d, a), _orient(c, d, b)
    return o1 * o2 < 0 and o3 * o4 < 0


def polygons_overlap(a, b):
    """True si dos polígonos comparten área (compartir solo un borde o un vértice no cuenta)."""
    ba, bb = _bbox(a), _bbox(b)
    if ba[2] <= bb[0] + EPS or bb[2] <= ba[0] + EPS or ba[3] <= bb[1] + EPS or bb[3] <= ba[1] + EPS:
        return False
    for i in range(len(a)):
        for j in range(len(b)):
            if _proper_cross(a[i], a[(i + 1) % len(a)], b[j], b[(j + 1) % len(b)]):
                return True
    for p in a:
        if _strictly_inside(p, b):
            return True
    for p in b:
        if _strictly_inside(p, a):
            return True
    # puntos medios de los bordes (cubre polígonos iguales o con vértices en común)
    for poly, other in ((a, b), (b, a)):
        for i in range(len(poly)):
            q, r = poly[i], poly[(i + 1) % len(poly)]
            mid = ((q[0] + r[0]) / 2.0, (q[1] + r[1]) / 2.0)
            if _strictly_inside(mid, other):
                return True
    # mismo conjunto de vértices = mismo polígono
    return {(round(x, 8), round(y, 8)) for x, y in a} == {(round(x, 8), round(y, 8)) for x, y in b}


# ---------------------------------------------------------------------------- modelo
class ConstrutecRegionArea(models.Model):
    _name = "construtec.region.area"
    _description = "Área de una región (dibujada en el mapa)"
    _order = "region_id, name"

    name = fields.Char(string="Nombre del área", required=True)
    region_id = fields.Many2one("construtec.region", string="Región", required=True,
                                ondelete="cascade", index=True)
    points = fields.Text(
        string="Puntos", help="Vértices del área, [[lat, lng], ...]. Se dibujan en el mapa.")
    active = fields.Boolean(default=True)
    is_master = fields.Boolean(compute="_compute_is_master")

    _name_uniq = models.Constraint(
        "unique(name)", "Ya existe un área con ese nombre (se emparejan por nombre entre bases).")

    # -------------------------------------------------------------------- maestro / réplica
    @api.model
    def _geo_is_replica(self):
        """Community (Solicitante) solo recibe las áreas; Enterprise es quien las dibuja."""
        company = self.env.company
        return company.payment_order_role == "solicitante"

    def _compute_is_master(self):
        replica = self._geo_is_replica()
        for rec in self:
            rec.is_master = not replica

    def _check_master(self):
        if self.env.context.get("construtec_geo_skip"):
            return
        if self._geo_is_replica():
            raise UserError(
                "Las áreas de las regiones se dibujan en Enterprise; aquí se reciben "
                "automáticamente con la sincronización de ubicaciones.")

    @api.model_create_multi
    def create(self, vals_list):
        self._check_master()
        return super().create(vals_list)

    def write(self, vals):
        self._check_master()
        return super().write(vals)

    def unlink(self):
        self._check_master()
        return super().unlink()

    # -------------------------------------------------------------------- validaciones
    @api.constrains("points")
    def _check_points(self):
        for rec in self:
            try:
                parse_points(rec.points)
            except ValueError as exc:
                raise ValidationError(f"Área «{rec.name}»: {exc}.")

    @api.constrains("points", "active")
    def _check_no_overlap(self):
        if self.env.context.get("construtec_geo_skip"):
            return
        others = self.sudo().search([("id", "not in", self.ids)])
        parsed = {o.id: parse_points(o.points) for o in others if o.points}
        for rec in self.filtered("active"):
            mine = parse_points(rec.points)
            for other in others:
                if other.id in parsed and polygons_overlap(mine, parsed[other.id]):
                    raise ValidationError(
                        f"El área «{rec.name}» se traslapa con «{other.name}» ({other.region_id.name}). "
                        "Las áreas no pueden compartir superficie: ajuste el borde para que "
                        "termine donde empieza la otra (los puntos del borde se pegan solos "
                        "a los vértices vecinos).")

    # -------------------------------------------------------------------- detección
    @api.model
    def _geo_cache(self):
        """[(region_id, bbox, puntos)] de las áreas activas, para clasificar muchos puntos."""
        cache = []
        for area in self.sudo().search([("active", "=", True)], order="id"):
            if not area.points:
                continue
            try:
                pts = parse_points(area.points)
            except ValueError:
                continue
            cache.append((area.region_id.id, _bbox(pts), pts))
        return cache

    @api.model
    def _geo_detect(self, lat, lng, cache=None):
        """id de la región cuya área contiene el punto; False si cae fuera de todas."""
        cache = self._geo_cache() if cache is None else cache
        for region_id, bb, pts in cache:
            if bb[0] <= lat <= bb[2] and bb[1] <= lng <= bb[3] and point_in_polygon((lat, lng), pts):
                return region_id
        return False

    @api.model
    def _geo_areas_exist(self):
        return bool(self.sudo().search_count([("active", "=", True)]))

    # -------------------------------------------------------------------- acciones
    def action_reclassify(self):
        return self.env["construtec.region.reclassify.wizard"].action_open()

    @api.model
    def geo_map_data(self, exclude_id=False):
        """Para el mapa: las demás áreas (gris) y los puntos de las cuentas con coordenada."""
        areas = self.sudo().search_read(
            [("id", "!=", exclude_id or 0), ("active", "=", True)], ["name", "region_id", "points"])
        Account = self.env["account.analytic.account"].sudo()
        accounts = Account.search_read(
            [("geo_latitude", "!=", 0), ("geo_longitude", "!=", 0), ("plan_id", "in", Account._geo_plan_ids())],
            ["name", "geo_latitude", "geo_longitude", "region_id"], limit=5000)
        return {"areas": areas, "accounts": accounts}


class ConstrutecRegion(models.Model):
    _inherit = "construtec.region"

    area_ids = fields.One2many("construtec.region.area", "region_id", string="Áreas")
    area_count = fields.Integer(compute="_compute_area_count")

    def _compute_area_count(self):
        data = self.env["construtec.region.area"]._read_group(
            [("region_id", "in", self.ids)], ["region_id"], ["__count"])
        counts = {region.id: count for region, count in data}
        for rec in self:
            rec.area_count = counts.get(rec.id, 0)

    def action_open_areas(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": f"Áreas de {self.name}",
            "res_model": "construtec.region.area", "view_mode": "list,form",
            "domain": [("region_id", "=", self.id)], "context": {"default_region_id": self.id},
        }
