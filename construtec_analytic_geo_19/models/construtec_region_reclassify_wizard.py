# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
from odoo import api, fields, models
from odoo.exceptions import UserError


class ConstrutecRegionReclassifyWizard(models.TransientModel):
    _name = "construtec.region.reclassify.wizard"
    _description = "Reclasificar cuentas analíticas por región"

    total_con_coordenada = fields.Integer(readonly=True)
    total_cambian = fields.Integer(string="Cambiarán de región", readonly=True)
    total_sin_region = fields.Integer(string="Quedarán sin región (fuera de toda área)", readonly=True)
    total_sin_coordenada = fields.Integer(string="Sin coordenada (conservan su región)", readonly=True)
    detalle = fields.Text(string="Cambios", readonly=True)
    aplicado = fields.Boolean(readonly=True)

    @api.model
    def action_open(self):
        if self.env["construtec.region.area"]._geo_is_replica():
            raise UserError("La reclasificación se hace en Enterprise; Community recibe el resultado "
                            "con la sincronización.")
        wiz = self.create(self._preview_vals())
        return {
            "type": "ir.actions.act_window", "name": "Reclasificar cuentas por región",
            "res_model": self._name, "res_id": wiz.id, "view_mode": "form", "target": "new",
        }

    @api.model
    def _plan(self):
        """[(cuenta, region_actual_id, region_nueva_id)] solo de cuentas con coordenada."""
        Area = self.env["construtec.region.area"]
        cache = Area._geo_cache()
        Account = self.env["account.analytic.account"].sudo().with_context(active_test=False)
        # Solo las cuentas del plan «UBICACION CLIENTE» llevan región por coordenada.
        accounts = Account.search([("plan_id", "in", Account._geo_plan_ids())])
        plan = []
        for acc in accounts:
            if not (acc.geo_latitude or acc.geo_longitude):
                continue
            plan.append((acc, acc.region_id.id, Area._geo_detect(acc.geo_latitude, acc.geo_longitude, cache)))
        return plan, len(accounts) - len(plan)

    @api.model
    def _preview_vals(self):
        plan, sin_coord = self._plan()
        cambian = [(a, o, n) for a, o, n in plan if o != n]
        names = {r.id: r.name for r in self.env["construtec.region"].sudo().with_context(active_test=False).search([])}
        lines = [f"{a.display_name}: {names.get(o, 'sin región')} -> {names.get(n, 'sin región')}"
                 for a, o, n in cambian[:200]]
        if len(cambian) > 200:
            lines.append(f"... y {len(cambian) - 200} más")
        return {
            "total_con_coordenada": len(plan), "total_cambian": len(cambian),
            "total_sin_region": len([1 for a, o, n in plan if not n]),
            "total_sin_coordenada": sin_coord, "detalle": "\n".join(lines),
        }

    @api.model
    def _reclassify(self, sync_now=True):
        """Aplica la región deducida a cada cuenta con coordenada. `sync_now=True` (Enterprise,
        maestro): marca la edición como reciente para que Community la adopte al jalar. En
        Community solo se recalcula localmente (Enterprise manda), sin marcar nada como pendiente."""
        plan, _sin = self._plan()
        n = 0
        for acc, actual, nueva in plan:
            if actual == nueva:
                continue
            vals = {"region_id": nueva}
            if sync_now:
                vals["geo_write_date"] = fields.Datetime.now()
            acc.with_context(construtec_geo_skip=True).write(vals)
            n += 1
        return n

    def action_apply(self):
        self.ensure_one()
        if self.env["construtec.region.area"]._geo_is_replica():
            raise UserError("La reclasificación se hace en Enterprise.")
        n = self._reclassify(sync_now=True)
        self.write(dict(self._preview_vals(), aplicado=True))
        return {
            "type": "ir.actions.client", "tag": "display_notification",
            "params": {"title": "Reclasificación terminada", "message": f"{n} cuentas cambiaron de región.",
                       "type": "success", "next": {"type": "ir.actions.act_window_close"}},
        }
