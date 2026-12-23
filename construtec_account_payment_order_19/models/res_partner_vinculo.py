"""Vínculo de ida y vuelta entre Community y Enterprise para contactos y empleados (2026-12-23).

Reglas: cada lado guarda el id y el enlace del otro; antes de crear se busca por ese vínculo; un registro de
un lado tiene una sola pareja; al unificar o archivar un duplicado el vínculo pasa al que se conserva.
Community manda: es quien envía su id a Enterprise (Enterprise no empuja nada hacia Community).
Este archivo es igual en las dos ediciones."""
import re
import unicodedata

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

ENLACE = '%s/web#id=%s&model=%s&view_type=form'


def _clave_nombre(nombre):
    """Mismo nombre sin tildes, mayúsculas, comas ni orden de las palabras."""
    texto = unicodedata.normalize('NFKD', nombre or '').encode('ascii', 'ignore').decode()
    return ' '.join(sorted(re.sub(r'[,]', ' ', texto.lower()).split()))


class ResPartner(models.Model):
    _inherit = 'res.partner'

    community_partner_ref = fields.Integer(string='ID en Community', index=True, copy=False, readonly=True)
    community_base_url = fields.Char(string='Servidor Community', copy=False, readonly=True)
    community_url = fields.Char(string='Ver en Community', compute='_compute_vinculo_urls')
    enterprise_url = fields.Char(string='Ver en Enterprise', compute='_compute_vinculo_urls')
    community_link_state = fields.Selection(
        [('pendiente', 'Pendiente'), ('enviado', 'Vinculado en ambos lados'), ('error', 'Error')],
        string='Vínculo en Enterprise', copy=False, readonly=True)
    community_link_error = fields.Char(string='Detalle del error de vínculo', copy=False, readonly=True)

    @api.depends('community_partner_ref', 'community_base_url', 'enterprise_partner_ref')
    @api.depends_context('company')
    def _compute_vinculo_urls(self):
        company = self.env.company.sudo()
        enterprise = (company.payment_order_sync_url or '').rstrip('/')
        solicitante = company.payment_order_role == 'solicitante'
        for partner in self:
            partner.community_url = ENLACE % (
                partner.community_base_url, partner.community_partner_ref, 'res.partner'
            ) if partner.community_base_url and partner.community_partner_ref else False
            partner.enterprise_url = ENLACE % (
                enterprise, partner.enterprise_partner_ref, 'res.partner'
            ) if solicitante and enterprise and partner.enterprise_partner_ref else False

    @api.constrains('enterprise_partner_ref', 'community_partner_ref', 'active')
    def _check_una_sola_pareja(self):
        for campo in ('enterprise_partner_ref', 'community_partner_ref'):
            for partner in self.filtered(lambda p: p.active and p[campo]):
                otro = self.sudo().search([(campo, '=', partner[campo]), ('id', '!=', partner.id)], limit=1)
                if otro:
                    raise ValidationError(self.env._(
                        '«%(a)s» y «%(b)s» no pueden apuntar al mismo contacto del otro servidor.',
                        a=partner.display_name, b=otro.display_name))

    def write(self, vals):
        if 'enterprise_partner_ref' in vals:
            cambian = self.filtered(lambda p: p.enterprise_partner_ref != (vals['enterprise_partner_ref'] or 0))
            res = super().write(vals)
            if cambian:
                super(ResPartner, cambian).write({'community_link_state': 'pendiente', 'community_link_error': False})
            return res
        return super().write(vals)

    # ---- Enterprise: recibe el vínculo que manda Community ----

    def _check_puede_vincular(self):
        if not (self.env.su or self.env.user.has_group('base.group_partner_manager')
                or self.env.user.has_group(
                    'construtec_account_payment_order_19.group_payment_order_sync_integration')):
            raise AccessError(self.env._('No tiene permiso para vincular contactos con Community.'))

    @api.model
    def construtec_vincular_community(self, base_url, contactos, empleados):
        """`contactos`/`empleados`: lista de [id de aquí, id en Community]. Devuelve los que no existen."""
        self._check_puede_vincular()
        faltan = {'contactos': [], 'empleados': []}
        for clave, modelo, campo in (('contactos', 'res.partner', 'community_partner_ref'),
                                     ('empleados', 'hr.employee', 'community_employee_ref')):
            Modelo = self.env[modelo].sudo().with_context(active_test=False, skip_partner_push=True,
                                                          skip_personal_data_push=True)
            for propio, ajeno in (contactos if clave == 'contactos' else empleados):
                registro = Modelo.browse(int(propio)).exists()
                if not registro:
                    faltan[clave].append(int(propio))
                    continue
                Modelo.search([(campo, '=', int(ajeno)), ('community_base_url', '=', base_url),
                               ('id', '!=', registro.id)]).write({campo: 0})
                if registro[campo] != int(ajeno) or registro.community_base_url != base_url:
                    registro.write({campo: int(ajeno), 'community_base_url': base_url})
        return faltan

    @api.model
    def construtec_vinculos_community(self, base_url, ids):
        """De esos contactos de aquí, cuáles ya tienen pareja en Community: [[id de aquí, id allá]]."""
        self._check_puede_vincular()
        partners = self.sudo().with_context(active_test=False).search(
            [('id', 'in', ids), ('community_partner_ref', '!=', 0), ('community_base_url', '=', base_url)])
        return [[p.id, p.community_partner_ref] for p in partners]

    # ---- Archivar duplicados pasando el vínculo al que se conserva ----

    def _tiene_historial(self):
        self.ensure_one()
        for modelo in ('account.payment.order', 'helpdesk.ticket', 'helpdesk.ticket.intervention'):
            if modelo in self.env and self.env[modelo].sudo().with_context(active_test=False).search_count(
                    [('partner_id', '=', self.id)], limit=1):
                return True
        return False

    def action_construtec_archivar_duplicados(self):
        """De los contactos seleccionados archiva los duplicados. Se conserva el que tiene usuario o
        empleado; el vínculo con el otro servidor y el correo/teléfono que le falten pasan a él."""
        self._check_puede_vincular()
        Partner = self.env['res.partner'].sudo().with_context(skip_partner_push=True)
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        Employees = self.env['hr.employee'].sudo().with_context(active_test=False)
        con_persona = set(Users.search([]).partner_id.ids)
        con_persona |= set(Employees.search([('work_contact_id', '!=', False)]).work_contact_id.ids)
        principales = {}
        for partner in Partner.browse(list(con_persona)).exists().filtered(lambda p: p.active):
            principales.setdefault(_clave_nombre(partner.name), []).append(partner)

        grupos = {}
        for partner in self.sudo().filtered(lambda p: p.active and not p.is_company):
            grupos.setdefault(_clave_nombre(partner.name), []).append(partner)

        archivados, omitidos = 0, []
        for clave, seleccion in grupos.items():
            conservar = principales.get(clave, [])
            if len(conservar) != 1:
                omitidos.append(self.env._('%s: no hay un único contacto con usuario o empleado',
                                           seleccion[0].name))
                continue
            conservar = Partner.browse(conservar[0].id)
            for dup in (Partner.browse(p.id) for p in seleccion if p.id != conservar.id):
                ref, propio = dup.enterprise_partner_ref, conservar.enterprise_partner_ref
                nit, otro_nit = self._nit_normalizado(dup.vat), self._nit_normalizado(conservar.vat)
                if ref and propio and ref != propio:
                    omitidos.append(self.env._('%s: está ligado a otro contacto de Enterprise', dup.name))
                elif nit and otro_nit and nit != otro_nit:
                    omitidos.append(self.env._('%s: tiene un NIT distinto', dup.name))
                elif dup._tiene_historial():
                    omitidos.append(self.env._('%s: tiene requisiciones o tickets', dup.name))
                else:
                    datos = {campo: dup[campo] for campo in ('email', 'phone') if dup[campo] and not conservar[campo]}
                    if ref:
                        dup.write({'enterprise_partner_ref': 0})
                        if not propio:
                            datos['enterprise_partner_ref'] = ref
                    dup.write({'active': False})
                    if datos:
                        conservar.write(datos)
                    archivados += 1

        mensaje = self.env._('%s contactos archivados.', archivados)
        if omitidos:
            mensaje += ' ' + self.env._('Sin tocar: %s', '; '.join(omitidos[:15]))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': self.env._('Duplicados'), 'message': mensaje, 'sticky': True,
                       'type': 'warning' if omitidos else 'success',
                       'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}},
        }


class BasePartnerMergeAutomaticWizard(models.TransientModel):
    _inherit = 'base.partner.merge.automatic.wizard'

    @api.model
    def _update_values(self, src_partners, dst_partner):
        """Al unificar, el vínculo pasa al contacto que se conserva (y se suelta antes en los demás)."""
        campos = ('enterprise_partner_ref', 'community_partner_ref')
        heredado = {}
        for campo in campos:
            valores = [p[campo] for p in src_partners if p[campo]]
            if not valores:
                continue
            if not dst_partner[campo]:
                heredado[campo] = valores[0]
            src_partners.sudo().with_context(skip_partner_push=True).write({campo: 0})
        res = super()._update_values(src_partners, dst_partner)
        if heredado:
            dst_partner.sudo().with_context(skip_partner_push=True).write(heredado)
        return res


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    community_employee_ref = fields.Integer(
        string='ID en Community', index=True, copy=False, readonly=True, groups='hr.group_hr_user')
    community_base_url = fields.Char(
        string='Servidor Community', copy=False, readonly=True, groups='hr.group_hr_user')
    community_url = fields.Char(string='Ver en Community', compute='_compute_vinculo_urls', compute_sudo=True,
                                groups='hr.group_hr_user')
    enterprise_url = fields.Char(string='Ver en Enterprise', compute='_compute_vinculo_urls', compute_sudo=True,
                                 groups='hr.group_hr_user')
    community_link_state = fields.Selection(
        [('pendiente', 'Pendiente'), ('enviado', 'Vinculado en ambos lados'), ('error', 'Error')],
        string='Vínculo en Enterprise', copy=False, readonly=True, groups='hr.group_hr_user')

    @api.depends('community_employee_ref', 'community_base_url', 'enterprise_employee_ref')
    @api.depends_context('company')
    def _compute_vinculo_urls(self):
        company = self.env.company.sudo()
        enterprise = (company.payment_order_sync_url or '').rstrip('/')
        solicitante = company.payment_order_role == 'solicitante'
        for employee in self:
            employee.community_url = ENLACE % (
                employee.community_base_url, employee.community_employee_ref, 'hr.employee'
            ) if employee.community_base_url and employee.community_employee_ref else False
            ref = employee.enterprise_employee_ref
            employee.enterprise_url = ENLACE % (
                enterprise, ref, 'hr.employee') if solicitante and enterprise and ref else False
