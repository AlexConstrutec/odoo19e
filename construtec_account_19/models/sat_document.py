import base64
import logging
from xml.dom import minidom

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_is_zero, float_round

_logger = logging.getLogger(__name__)

TIPO_DTE_SELECTION = [
    ('FACT', 'FACT: Factura'),
    ('FCAM', 'FCAM: Factura Cambiaria'),
    ('FESP', 'FESP: Factura Especial'),
    ('FPEQ', 'FPEQ: Factura Pequeño Contribuyente'),
    ('FCAP', 'FCAP: Factura Cambiaria Pequeño Contribuyente'),
    ('NABN', 'NABN: Nota de Abono'),
    ('NCRE', 'NCRE: Nota de Crédito'),
    ('NDEB', 'NDEB: Nota de Débito'),
    ('RECI', 'RECI: Recibo'),
    ('CIVA', 'CIVA: Constancia de IVA'),
    ('FAPE', 'FAPE: Factura de Pequeño Contribuyente Especial'),
    # Los siguientes no se han visto todavía en un documento real (a diferencia
    # de los de arriba, verificados contra XML reales) - agregados por
    # adelantado según el catálogo público de la SAT para evitar el mismo
    # fallo de "Wrong value for tipo_dte" si aparecen. La SAT sigue agregando
    # tipos con el tiempo (p.ej. Decreto 31-2024), así que esta lista puede
    # seguir quedando corta - si falla uno nuevo, se agrega igual que estos.
    ('FEXP', 'FEXP: Factura Electrónica de Exportación'),
    ('RDON', 'RDON: Recibo por Donación'),
    ('RSP', 'RSP: Recibo por Servicios Profesionales'),
    ('NENV', 'NENV: Nota de Envío'),
    ('RECC', 'RECC: Recibo de Caja Chica'),
    ('REPA', 'REPA: Recibo de Pago'),
    ('CRET', 'CRET: Comprobante de Retención'),
]

# Solo la Nota de Crédito se contabiliza como in_refund/out_refund (disminuye lo adeudado).
# La Nota de Débito NO es un refund: aumenta lo adeudado, así que se contabiliza como una
# factura/bill normal adicional (in_invoice/out_invoice) - igual que Odoo maneja sus notas de
# débito nativas via el wizard de "Debit Note" (crea una factura nueva, no una nota de crédito).
TIPOS_DTE_NOTA_CREDITO = ('NCRE',)

# La Factura Especial (FESP) es un caso real confirmado con el contador: la ley
# obliga al comprador YA INSCRITO ante la SAT a generar/certificar él mismo el
# DTE cuando compra a alguien sin NIT/no inscrito (el vendedor no puede emitir
# su propia factura) - por eso Construtec aparece como nit_emisor y el
# documento cae del lado direction='emitida' (ver _sat_nits_permitidos, que ya
# filtra correctamente por nit_emisor en ese caso). Pero económicamente sigue
# siendo una COMPRA: debe convertirse a factura de proveedor (in_invoice), no
# de cliente, y sus impuestos deben buscarse como 'purchase', no 'sale'.
# nit_receptor (de donde ya se resolvía partner_id para 'emitida') sigue
# siendo el vendedor real en este tipo de documento, así que la resolución de
# partner_id no cambia - solo el tipo de factura/impuesto resultante.
TIPOS_DTE_FACTURA_ESPECIAL = ('FESP',)

BIEN_O_SERVICIO_SELECTION = [('B', 'Bien'), ('S', 'Servicio')]

# Clasificación para el Libro de Compras y Servicios Recibidos que se presenta a
# la SAT (Reglamento de la Ley del IVA, Acuerdo Gubernativo 5-2013): una compra
# "Local" se respalda con un DTE normal (factura, factura especial, etc. - todo
# lo que este módulo importa desde Agencia Virtual), mientras que una
# "Importación" se respalda con una Declaración Aduanera de Importación (DAI/
# póliza), un documento de Aduanas que NO es un DTE y que este módulo/bot no
# descarga (no aparece en la consulta de documentos de Agencia Virtual). Por
# eso el default es 'local' - prácticamente todo lo que llega por este canal
# lo es - y queda editable a mano para el caso ocasional de una importación que
# el contador necesite marcar así para su propio Libro de Compras.
TIPO_COMPRA_SELECTION = [('local', 'Compra Local'), ('importacion', 'Importación')]


# Plan analítico oficial de áreas (decisión del usuario, 2026-11-16).
AREA_PLAN_NAME = "AREAS CONSTRUTEC"

class ConstructecSatDocument(models.Model):
    _name = 'construtec.sat.document'
    _description = 'Documento SAT (DTE) importado desde Agencia Virtual'
    _order = 'fecha_certificacion desc'

    direction = fields.Selection([
        ('recibida', 'Recibida'),
        ('emitida', 'Emitida'),
    ], string='Dirección', required=True)
    numero_autorizacion = fields.Char(
        string='No. Autorización SAT', required=True, copy=False, index=True,
        help='UUID de autorización del DTE, tal como lo certifica la SAT. Es el identificador '
             'único usado para evitar reimportar el mismo documento.')
    tipo_dte = fields.Selection(TIPO_DTE_SELECTION, string='Tipo DTE', required=True)
    tipo_compra = fields.Selection(
        TIPO_COMPRA_SELECTION, string='Tipo de Compra', default='local',
        help='Para el Libro de Compras y Servicios Recibidos que se presenta a la SAT. Ver '
             'comentario de TIPO_COMPRA_SELECTION en el código - por defecto "Local" porque este '
             'módulo solo importa DTE (nunca una Declaración Aduanera de Importación).')
    numero_autorizacion_referencia = fields.Char(
        string='No. Autorización Documento de Referencia',
        help='Solo en Notas de Crédito/Débito (NCRE/NDEB): número de autorización del documento '
             'que esta nota corrige, tal como lo trae el complemento "Notas" del propio DTE. Se '
             'usa para vincular la nota con la factura ya convertida en Odoo, si ya existe.')
    motivo_ajuste_nota = fields.Char(
        string='Motivo de Ajuste', help='Campo "MotivoAjuste" del complemento de la nota, informativo.')
    serie = fields.Char(string='Serie')
    numero_documento = fields.Char(string='Número de Documento')
    fecha_certificacion = fields.Datetime(string='Fecha de Certificación', required=True)
    fecha_vencimiento = fields.Date(
        string='Fecha de Vencimiento',
        help='Solo en Factura Cambiaria (FCAM/FCAP): fecha límite de pago tal como viene en el '
             'complemento "Cambiaria" del propio XML (cfc:AbonosFacturaCambiaria/cfc:Abono/'
             'cfc:FechaVencimiento - si trae varios abonos/cuotas, se toma la fecha MÁS TARDÍA). '
             'Editable a mano por si el documento no la trae o hay que corregirla. Al convertir a '
             'factura, reemplaza el default de invoice_date_due (que si no, usa la misma fecha de '
             'certificación).')
    nit_emisor = fields.Char(string='NIT Emisor')
    nombre_emisor = fields.Char(string='Nombre Emisor')
    nit_receptor = fields.Char(string='NIT Receptor')
    nombre_receptor = fields.Char(string='Nombre Receptor')
    partner_id = fields.Many2one(
        'res.partner', string='Contacto',
        help='Resuelto por NIT (emisor si es Recibida, receptor si es Emitida). Revisa/corrige '
             'antes de convertir a factura si no es el contacto correcto.')
    nit_contacto = fields.Char(
        related='partner_id.vat', string='NIT', store=True,
        help='NIT del Contacto ya resuelto (partner_id) - a diferencia de nit_emisor/nit_receptor, '
             'este siempre es "el NIT de la otra parte" sin importar la dirección del documento.')
    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, default=lambda self: self.env.company.id)
    currency_id = fields.Many2one(
        'res.currency', string='Moneda', default=lambda self: self.env.company.currency_id.id)
    moneda_codigo = fields.Char(
        string='Código Moneda DTE',
        help='Código de moneda tal como viene en el DTE (ej. GTQ), informativo - no cambia '
             'currency_id automáticamente.')
    monto_total = fields.Monetary(string='Monto Total', currency_field='currency_id')
    monto_iva = fields.Monetary(string='Monto IVA', currency_field='currency_id')
    monto_petroleo = fields.Monetary(string='Impuesto Petróleo', currency_field='currency_id')
    monto_turismo_hospedaje = fields.Monetary(string='Impuesto Turismo Hospedaje', currency_field='currency_id')
    monto_turismo_pasajes = fields.Monetary(string='Impuesto Turismo Pasajes', currency_field='currency_id')
    monto_timbre_prensa = fields.Monetary(string='Timbre de Prensa', currency_field='currency_id')
    monto_bomberos = fields.Monetary(string='Impuesto Bomberos', currency_field='currency_id')
    monto_tasa_municipal = fields.Monetary(string='Tasa Municipal', currency_field='currency_id')
    monto_bebidas_alcoholicas = fields.Monetary(string='Impuesto Bebidas Alcohólicas', currency_field='currency_id')
    monto_tabaco = fields.Monetary(string='Impuesto Tabaco', currency_field='currency_id')
    monto_cemento = fields.Monetary(string='Impuesto Cemento', currency_field='currency_id')
    monto_bebidas_no_alcoholicas = fields.Monetary(
        string='Impuesto Bebidas No Alcohólicas', currency_field='currency_id')
    monto_tarifa_portuaria = fields.Monetary(string='Tarifa Portuaria', currency_field='currency_id')
    monto_retencion_isr_fesp = fields.Monetary(
        string='Retención ISR (Factura Especial)', currency_field='currency_id',
        help='Solo en Factura Especial (FESP): "RetencionISR" del complemento '
             'RetencionesFacturaEspecial del propio XML - 5% de la base imponible, obligado por '
             'ley. No confundir con las Constancias de Retención de IVA/ISR (modelo separado, '
             'construtec.sat.retention) - ese caso depende del régimen del vendedor y nunca se '
             'puede inferir del documento; este SÍ, porque la ley lo fija siempre igual.')
    monto_retencion_iva_fesp = fields.Monetary(
        string='Retención IVA (Factura Especial)', currency_field='currency_id',
        help='Solo en Factura Especial (FESP): "RetencionIVA" del complemento - coincide con el '
             'IVA total del documento (se retiene el 100%, ya que el vendedor sin NIT no puede '
             'cobrarlo/remitirlo él mismo).')
    monto_neto_pagado_fesp = fields.Monetary(
        string='Neto Pagado al Vendedor (Factura Especial)', currency_field='currency_id',
        help='Solo en Factura Especial (FESP): "TotalMenosRetenciones" del complemento - lo que '
             'realmente se le pagó en efectivo/transferencia al vendedor sin NIT, informativo.')
    codigo_establecimiento = fields.Char(string='Código Establecimiento')
    nombre_establecimiento = fields.Char(string='Nombre Establecimiento', help='Solo viene en el Excel del portal.')
    nombre_comercial_emisor = fields.Char(string='Nombre Comercial Emisor')
    direccion_emisor = fields.Char(string='Dirección Emisor')
    nit_certificador = fields.Char(string='NIT Certificador')
    nombre_certificador = fields.Char(string='Nombre Certificador')
    clasificacion_emisor = fields.Char(string='Clasificación Emisor', help='Solo viene en el Excel del portal.')
    exportacion = fields.Char(string='Exportación', help='Solo viene en el Excel del portal.')
    estado_sat = fields.Char(
        string='Estado en SAT',
        help='Vigente/Anulado según el Excel del portal al momento de importar. No se actualiza '
             'solo - si la SAT anula el documento después de importado, hay que reimportar el '
             'Excel de ese rango para refrescarlo.')
    anulado = fields.Boolean(string='Anulado')
    fecha_anulacion = fields.Datetime(string='Fecha de Anulación')
    xml_attachment_id = fields.Many2one('ir.attachment', string='XML', copy=False)
    xml_content = fields.Text(
        string='Contenido XML', compute='_compute_xml_content', store=True,
        help='Respaldo del XML certificado (formateado con sangría para que sea legible), '
             'guardado en este mismo registro - sobrevive aunque se borre xml_attachment_id (el '
             'adjunto real), ya que se calcula UNA VEZ al fijar el adjunto y no se vuelve a tocar '
             'si luego el adjunto desaparece. store=True también hace que se rellene solo, vía '
             '-u, en los documentos ya existentes que todavía conserven su adjunto.')
    etiquetas_no_reconocidas = fields.Char(
        string='Etiquetas No Reconocidas en XML', copy=False,
        help='Etiquetas que SÍ aparecen en el XML de este documento pero que este módulo '
             'todavía no lee/guarda en ningún campo (ver _ETIQUETAS_CONOCIDAS en '
             'sat_document_import.py) - vacío si el documento no trae nada fuera de lo ya '
             'capturado. Filtra la lista por "no está vacío" para encontrar documentos con '
             'datos potencialmente sin aprovechar. Se recalcula al usar "Rectificar desde XML".')
    pdf_attachment_id = fields.Many2one('ir.attachment', string='PDF', copy=False)
    cuenta_analitica_id = fields.Many2one('account.analytic.account', string='Cuenta Analítica')
    # Área de negocio: cuenta del plan analítico "AREAS CONSTRUTEC", independiente de cuenta_analitica_id, que es la
    # UBICACIÓN del cliente (sincronizada desde Community). Plan oficial "AREAS CONSTRUTEC".
    # Si el documento se vincula a una Requisición con ticket, hereda ubicación y área del ticket
    # (sat_document_ticket_analytic.py). Solo clasifica el documento;
    # no genera ni modifica asientos contables.
    area_negocio_id = fields.Many2one(
        'account.analytic.account', string='Área de Negocio', index=True,
        domain=lambda self: self._sat_area_negocio_domain(),
        help='Unidad de negocio (Infraestructura, Care, Energy, IT, Forniture, Backoffice). '
             'Cuenta del plan analítico "Área de Negocio", aparte de la cuenta analítica de '
             'ubicación.')
    cuenta_contable_id = fields.Many2one('account.account', string='Cuenta Contable')
    line_ids = fields.One2many('construtec.sat.document.line', 'document_id', string='Líneas')
    state = fields.Selection([
        ('pendiente', 'Pendiente'),
        ('convertido_factura', 'Convertido a Factura'),
        ('convertido_orden_compra', 'Convertido a Orden de Compra'),
        ('convertido_pedido_venta', 'Convertido a Pedido de Venta'),
    ], string='Estado', default='pendiente', copy=False)
    move_id = fields.Many2one('account.move', string='Factura Generada', readonly=True, copy=False)
    move_amount_residual = fields.Monetary(
        string='Saldo Pendiente de la Factura', related='move_id.amount_residual', store=True,
        currency_field='currency_id',
        help='Saldo pendiente de pago de la factura ya generada - mecanismo nativo de Odoo '
             '(account.move.amount_residual), sin ningún cálculo propio. Se sincroniza hacia '
             'Community vía construtec_sat_catalog_sync_19.construtec.sat.invoice.mirror, para '
             'que un jefe de técnicos pueda ver el saldo real al pedir un Pago Directo - ver '
             'construtec_account_payment_order_19 (Community) para el consumidor.')
    move_payment_state = fields.Selection(
        related='move_id.payment_state', store=True, string='Estado de Pago de la Factura')
    # Sin lista de opciones propia a propósito - Odoo la ignora en un campo `related` (toma la
    # del campo de origen automáticamente) y la advierte en el log al iniciar
    # ("selection attribute will be ignored as the field is related") - bug real encontrado en
    # el primer `-u` real en producción, nunca se manifestó en las pruebas locales porque no
    # generan ese WARNING de arranque.
    payment_order_id = fields.Many2one(
        'account.payment.order', string='Requisición de Pago (Solicitud)', copy=False,
        help='Candado mientras este documento sigue Pendiente (sin convertir a factura real) - '
             'una Requisición de Pago tipo Pago Directo, sincronizada desde Community, lo reclama '
             'aquí para evitar que otra Solicitud pida el pago del mismo documento antes de que '
             'el Contador lo apruebe/convierta. Una vez convertido a factura '
             '(state=convertido_factura), el candado real pasa a account.move.payment_order_id '
             '(construtec_account_payment_order_19) y este campo deja de tener efecto - ver '
             'write() más abajo y account_payment_order_sat_document.py.')
    payment_order_compartido_ids = fields.Many2many(
        'account.payment.order', 'account_payment_order_sat_doc_compartido_rel', 'document_id',
        'order_id', string='Requisiciones que lo Comparten', copy=False,
        help='Requisiciones vivas que usan este documento sin ser su dueña (payment_order_id).')
    payment_order_ids = fields.Many2many(
        'account.payment.order', string='Historial de Requisiciones de Pago', copy=False,
        help='Todas las Requisiciones de Pago que alguna vez reclamaron este documento mientras seguía '
             'Pendiente (ver payment_order_id) - a diferencia de ese campo, este nunca se limpia. '
             'Una vez convertido a factura, el historial de pagos reales sigue en '
             'account.move.payment_order_ids (construtec_account_payment_order_19), donde la '
             'factura resultante puede seguir pasando por varias Órdenes si se paga en abonos.')
    # Campos que la vista compartida de construtec_account_payment_order_19 usa en los pickers de
    # Documentos SAT (Pago Directo / Facturas de Gastos). En Community son columnas que llena la
    # sincronización; aquí se calculan en vivo desde los datos reales (nunca se guardan).
    partner_name = fields.Char(related='partner_id.name', string='Contacto (Nombre)')
    linked_order_name = fields.Char(
        string='Ya Vinculada A', compute='_compute_linked_order_name',
        search='_search_linked_order_name',
        help='Requisición de Pago que ya tiene tomado este documento (pendiente, o su factura si '
             'ya se convirtió). Vacío si ninguna.')
    disponible_pago = fields.Boolean(
        string='Disponible para Pago', compute='_compute_disponible_pago',
        search='_search_disponible_pago',
        help='Documento de compra que se puede pedir a pagar: pendiente, o ya convertido en una '
             'factura de proveedor publicada que no está pagada.')
    purchase_order_id = fields.Many2one(
        'purchase.order', string='Orden de Compra Generada', readonly=True, copy=False)
    sale_order_id = fields.Many2one(
        'sale.order', string='Pedido de Venta Generado', readonly=True, copy=False)

    _numero_autorizacion_uniq = models.Constraint(
        'unique(numero_autorizacion, company_id)',
        'Ya existe un documento SAT importado con este número de autorización para esta compañía.',
    )

    @api.model
    def _sat_area_negocio_domain(self):
        """Cuentas del plan oficial de áreas, "AREAS CONSTRUTEC" (el mismo que usan los equipos y
        los tickets). Se busca por nombre: es un plan creado a mano en Enterprise."""
        plan = self.env['account.analytic.plan'].sudo().search(
            [('name', '=', AREA_PLAN_NAME)], limit=1)
        return [('plan_id', '=', plan.id)] if plan else [('id', '=', False)]

    @api.depends('xml_attachment_id')
    def _compute_xml_content(self):
        """Lee xml_attachment_id.raw (bytes crudos, ya resueltos por Odoo sin importar si el
        adjunto está en filestore o en la base de datos) y lo reformatea con sangría para que
        sea legible en pantalla - el XML que certifica la SAT viene sin espacios/saltos de
        línea entre etiquetas. Si el reformateo falla (XML mal formado, poco probable ya que
        es el mismo que se parseó al importar), se muestra el texto tal cual en vez de nada.

        Real caso detectado: al menos un documento ya existente se quedó SIN xml_attachment_id
        (el adjunto se perdió/borró). Por eso, si NO hay adjunto, este método simplemente no
        toca xml_content - un compute stored en Odoo solo pisa el valor de un registro cuando
        LE ASIGNA algo explícitamente, así que omitir la asignación aquí deja intacto el
        respaldo que ya se había guardado la primera vez (cuando sí existía el adjunto), en vez
        de borrarlo por accidente si xml_attachment_id se pone en False más adelante."""
        for document in self:
            attachment = document.xml_attachment_id
            if not attachment:
                continue
            crudo = attachment.raw or b''
            try:
                texto = crudo.decode('utf-8')
            except UnicodeDecodeError:
                texto = crudo.decode('utf-8', errors='replace')
            try:
                document.xml_content = minidom.parseString(texto).toprettyxml(indent='  ')
            except Exception:
                document.xml_content = texto

    @api.onchange('cuenta_contable_id')
    def _onchange_cuenta_contable_id(self):
        """Feedback inmediato en el formulario, antes de guardar - ver el write()
        de más abajo para que la herencia también aplique al guardar/editar por
        API o edición masiva en la vista lista (el onchange por sí solo no
        cubre esos casos, solo la UI). Solo rellena líneas SIN cuenta propia -
        una línea que ya tiene su propia cuenta contable prevalece sobre la del
        encabezado (pedido explícito del usuario, ver CLAUDE.md)."""
        if self.cuenta_contable_id:
            for line in self.line_ids:
                if not line.account_id:
                    line.account_id = self.cuenta_contable_id

    def _check_payment_order_disponible_pendiente(self, new_order_id):
        """Candado equivalente a account.move._check_payment_order_disponible() (ver
        construtec_account_payment_order_19), pero para un Documento SAT todavía Pendiente (sin
        move_id, así que no hay ningún account.move donde vivir ese candado todavía) - evita que
        dos Solicitudes de Pago distintas reclamen el mismo documento antes de que cualquiera lo
        convierta a factura real. Un documento ya convertido no pasa por aquí - su candado real
        es el de account.move, ya construido."""
        for document in self:
            if document.state != 'pendiente':
                continue
            if document.payment_order_id and document.payment_order_id.id != new_order_id:
                otra = document.payment_order_id
                if otra.state not in ('rechazado', 'cancelado'):
                    raise UserError(document.env._(
                        'El Documento SAT %(documento)s ya está vinculado a la Requisición de Pago '
                        '%(orden)s (estado: %(estado)s) - libéralo ahí primero.',
                        documento=document.numero_autorizacion, orden=otra.name,
                        estado=otra.state))

    def write(self, vals):
        if vals.get('payment_order_id'):
            self._check_payment_order_disponible_pendiente(vals['payment_order_id'])
        res = super().write(vals)
        if vals.get('payment_order_id'):
            self.payment_order_ids = [(4, vals['payment_order_id'])]
        if 'cuenta_contable_id' in vals:
            for document in self:
                if document.cuenta_contable_id:
                    document.line_ids.filtered(lambda l: not l.account_id).write(
                        {'account_id': document.cuenta_contable_id.id})
        return res

    @api.model
    def create_from_dte(self, vals):
        """Punto de entrada único para el API externo (n8n, script, etc.).

        `vals` trae los mismos nombres de campo que el encabezado
        (direction, numero_autorizacion, tipo_dte, serie, numero_documento,
        fecha_certificacion, nit_emisor, nombre_emisor, nit_receptor,
        nombre_receptor, monto_total, monto_iva), más:
          - `lines`: lista de dicts con los campos de
            construtec.sat.document.line (descripcion, cantidad,
            precio_unitario, monto_descuento, monto_iva, monto_total).
          - `xml_filename` / `xml_base64` y `pdf_filename` / `pdf_base64`:
            adjuntos, opcionales.

        Resuelve/crea el res.partner por NIT (emisor si la dirección es
        'recibida', receptor si es 'emitida' — mismo criterio que ya
        documentaba el CLAUDE.md del módulo), crea el encabezado con sus
        líneas y adjuntos en una sola transacción, y deja constancia en
        construtec.sat.import.log. Es idempotente: si numero_autorizacion ya
        existe, no crea nada nuevo y responde state=skipped_duplicate — así
        el llamador puede reintentar sin miedo a duplicar.

        Devuelve un dict con al menos `state` ('success' | 'skipped_duplicate' |
        'nit_no_permitido') y `document_id`. Si algo falla, registra el error
        en la bitácora y vuelve a lanzar la excepción (el llamador ve el
        fallo vía el fault de XML-RPC/JSON-RPC).
        """
        numero_autorizacion = vals.get('numero_autorizacion')
        direction = vals.get('direction')
        log_model = self.env['construtec.sat.import.log']

        existing = self.search([('numero_autorizacion', '=', numero_autorizacion)], limit=1)
        if existing:
            log_model.create({
                'numero_autorizacion': numero_autorizacion,
                'direction': direction,
                'state': 'skipped_duplicate',
                'message': self.env._('Ya existía un documento con este número de autorización.'),
                'document_id': existing.id,
            })
            return {'state': 'skipped_duplicate', 'document_id': existing.id}

        nits_permitidos = self._sat_nits_permitidos()
        nit_propio = vals.get('nit_receptor') if direction == 'recibida' else vals.get('nit_emisor')
        if nits_permitidos and (nit_propio or '').strip() not in nits_permitidos:
            log_model.create({
                'numero_autorizacion': numero_autorizacion,
                'direction': direction,
                'state': 'nit_no_permitido',
                'message': self.env._(
                    'NIT %(nit)s no está en la lista de NITs permitidos (%(permitidos)s).',
                    nit=nit_propio, permitidos=', '.join(sorted(nits_permitidos)),
                ),
            })
            return {'state': 'nit_no_permitido', 'document_id': False}

        try:
            if direction == 'recibida':
                nit_partner = vals.get('nit_emisor')
                nombre_partner = vals.get('nombre_emisor')
            else:
                nit_partner = vals.get('nit_receptor')
                nombre_partner = vals.get('nombre_receptor')
            partner = self._sat_find_or_create_partner(nit_partner, nombre_partner)

            line_ids = [(0, 0, {
                'numero_linea': line.get('numero_linea', 0),
                'bien_o_servicio': line.get('bien_o_servicio'),
                'descripcion': line.get('descripcion'),
                'cantidad': line.get('cantidad', 1.0),
                'precio_unitario': line.get('precio_unitario', 0.0),
                'monto_descuento': line.get('monto_descuento', 0.0),
                'otro_descuento': line.get('otro_descuento', 0.0),
                'monto_iva': line.get('monto_iva', 0.0),
                'monto_total': line.get('monto_total', 0.0),
                # Solo si el XML trae MontoGravable; si no, lo calcula el campo.
                **({'monto_sin_iva': line['monto_sin_iva']} if 'monto_sin_iva' in line else {}),
            }) for line in vals.get('lines', [])]

            document = self.create({
                'direction': direction,
                'numero_autorizacion': numero_autorizacion,
                'tipo_dte': vals.get('tipo_dte'),
                'numero_autorizacion_referencia': vals.get('numero_autorizacion_referencia'),
                'motivo_ajuste_nota': vals.get('motivo_ajuste_nota'),
                'serie': vals.get('serie'),
                'numero_documento': vals.get('numero_documento'),
                'fecha_certificacion': vals.get('fecha_certificacion'),
                'fecha_vencimiento': vals.get('fecha_vencimiento'),
                'etiquetas_no_reconocidas': vals.get('etiquetas_no_reconocidas'),
                'nit_emisor': vals.get('nit_emisor'),
                'nombre_emisor': vals.get('nombre_emisor'),
                'nombre_comercial_emisor': vals.get('nombre_comercial_emisor'),
                'direccion_emisor': vals.get('direccion_emisor'),
                'codigo_establecimiento': vals.get('codigo_establecimiento'),
                'nit_receptor': vals.get('nit_receptor'),
                'nombre_receptor': vals.get('nombre_receptor'),
                'nit_certificador': vals.get('nit_certificador'),
                'nombre_certificador': vals.get('nombre_certificador'),
                'moneda_codigo': vals.get('moneda_codigo'),
                'currency_id': self._sat_resolve_currency(vals.get('moneda_codigo')).id,
                'partner_id': partner.id if partner else False,
                'monto_total': vals.get('monto_total', 0.0),
                'monto_iva': vals.get('monto_iva', 0.0),
                'monto_petroleo': vals.get('monto_petroleo', 0.0),
                'monto_retencion_isr_fesp': vals.get('monto_retencion_isr_fesp', 0.0),
                'monto_retencion_iva_fesp': vals.get('monto_retencion_iva_fesp', 0.0),
                'monto_neto_pagado_fesp': vals.get('monto_neto_pagado_fesp', 0.0),
                'line_ids': line_ids,
            })

            xml_attachment = self._sat_create_attachment(
                document, vals.get('xml_filename'), vals.get('xml_base64'))
            pdf_attachment = self._sat_create_attachment(
                document, vals.get('pdf_filename'), vals.get('pdf_base64'))
            if xml_attachment or pdf_attachment:
                document.write({
                    'xml_attachment_id': xml_attachment.id if xml_attachment else False,
                    'pdf_attachment_id': pdf_attachment.id if pdf_attachment else False,
                })

            # Catálogo de referencia de precios de proveedor (ver
            # construtec.sat.product.catalog) - no debe impedir que el documento
            # SAT en sí se guarde si algo sale mal aquí (ej. carrera entre dos
            # importaciones concurrentes chocando con la restricción unique).
            catalog_model = self.env['construtec.sat.product.catalog']
            categorization_model = self.env['construtec.sat.categorization.rule']
            for line in document.line_ids:
                try:
                    catalog_model._sat_register_from_line(document, line)
                except Exception:
                    _logger.exception(
                        'No se pudo registrar en el catálogo de productos la línea "%s" del documento %s',
                        line.descripcion, numero_autorizacion,
                    )
                # Reglas de categorización (ver construtec.sat.categorization.rule):
                # solo aplican aquí las reglas SIN campo_condicion, porque los montos
                # de impuestos específicos (monto_petroleo, etc.) todavía no existen
                # en este punto - solo el Excel del portal los trae (ver
                # update_from_excel_row, que vuelve a intentarlo cuando ya están).
                try:
                    categorization_model._sat_apply_to_line(document, line)
                except Exception:
                    _logger.exception(
                        'No se pudo aplicar una regla de categorización a la línea "%s" del documento %s',
                        line.descripcion, numero_autorizacion,
                    )

            log_model.create({
                'numero_autorizacion': numero_autorizacion,
                'direction': direction,
                'state': 'success',
                'document_id': document.id,
            })
            return {'state': 'success', 'document_id': document.id, 'partner_id': partner.id if partner else False}

        except Exception as exc:
            log_model.create({
                'numero_autorizacion': numero_autorizacion,
                'direction': direction,
                'state': 'error',
                'message': str(exc),
            })
            raise

    @api.model
    def update_from_excel_row(self, numero_autorizacion, vals):
        """Complementa un documento YA creado (por create_from_dte/create_from_dte_xml)
        con los campos que solo trae el Excel del portal - notablemente si fue
        anulado después de certificado, cosa que el XML nunca refleja. No crea
        nada nuevo: si no existe un documento con ese numero_autorizacion, no
        hace nada (silenciosamente) - el Excel es un resumen de MUCHOS
        documentos y no todos tienen por qué tener ya su XML importado.
        Devuelve True si actualizó algo, False si no encontró el documento.
        """
        document = self.search([('numero_autorizacion', '=', numero_autorizacion)], limit=1)
        if not document:
            return False
        document.write(vals)

        # Recién aquí existen de verdad los montos de impuestos específicos
        # (monto_petroleo, etc. - ver EXCEL_HEADER_MAP en sat_document_import.py),
        # así que es el momento de reintentar las reglas de categorización que
        # tienen campo_condicion - al importar el XML esos montos siempre eran
        # cero. Solo si el documento sigue pendiente: si ya se convirtió, tocar
        # line_ids aquí no cambiaría nada en la factura ya generada.
        if document.state == 'pendiente':
            categorization_model = self.env['construtec.sat.categorization.rule']
            for line in document.line_ids:
                try:
                    categorization_model._sat_apply_to_line(document, line)
                except Exception:
                    _logger.exception(
                        'No se pudo aplicar una regla de categorización a la línea "%s" del documento %s',
                        line.descripcion, numero_autorizacion,
                    )
        return True

    @api.model
    def _sat_nits_permitidos(self):
        """NIT "propio" aceptado al importar: el de la compañía activa
        (res.company.vat, la misma que se ve/edita en Ajustes > Compañías -
        no un parámetro aparte que haya que mantener sincronizado a mano). Un
        documento 'recibida' se rechaza si su nit_receptor no coincide, y uno
        'emitida' si su nit_emisor no coincide - así, si el outbox trae
        mezclados documentos de más de una cuenta SAT (ej. la personal del
        usuario y la de la empresa), solo entra a Odoo lo que de verdad es de
        esta compañía. Si la compañía no tiene NIT configurado, no se filtra
        nada.
        """
        company_vat = (self.env.company.vat or '').strip()
        return {company_vat} if company_vat else set()

    def _sat_resolve_currency(self, moneda_codigo):
        """Resuelve la res.currency real a partir del código ISO que trae el DTE
        (moneda_codigo, ej. 'USD'/'GTQ') - caso real: una factura de alquiler en
        dólares (CodigoMoneda='USD' en el XML) se estaba guardando con
        currency_id sin tocar (default = moneda de la compañía, GTQ), así que
        monto_total/monto_iva - que SÍ vienen en USD en el propio DTE - se
        mostraban con símbolo de Quetzales sin ninguna conversión: 2,750.00
        dólares se veía como "Q 2,750.00". Los montos del XML nunca se
        recalculan aquí - currency_id solo corrige CÓMO se interpretan/
        muestran, el número ya es el correcto en su propia moneda.

        Búsqueda por 'name' (el código ISO es el name de res.currency en Odoo),
        NO se activa una moneda inactiva por cuenta propia - si no la encuentra
        (código no reconocido, o la moneda existe pero está desactivada en
        Ajustes > Contabilidad > Monedas), se queda en la moneda de la
        compañía, igual que el comportamiento de siempre - nunca se adivina con
        otra moneda. El resto de la conversión contable a moneda de la
        compañía (asiento con la diferencial cambiaria si aplica) la resuelve
        el propio motor multi-moneda de Odoo al postear la factura - para eso
        hace falta tener la tasa de cambio del día cargada en esa misma
        pantalla, algo que este método no gestiona."""
        company_currency = self.env.company.currency_id
        if not moneda_codigo or moneda_codigo == company_currency.name:
            return company_currency
        currency = self.env['res.currency'].search([('name', '=', moneda_codigo)], limit=1)
        return currency or company_currency

    @api.depends('payment_order_id', 'move_id.payment_order_id')
    def _compute_linked_order_name(self):
        for document in self:
            orden = document.payment_order_id or document.move_id.payment_order_id
            document.linked_order_name = orden.name or False

    def _search_linked_order_name(self, operator, value):
        valores = set(value) if operator in ('in', 'not in') else {value}
        if valores <= {False, ''} and operator in ('=', 'in', '!=', 'not in'):
            vacio = ['&', ('payment_order_id', '=', False), '|', ('move_id', '=', False),
                     ('move_id.payment_order_id', '=', False)]
            return vacio if operator in ('=', 'in') else ['!'] + vacio
        return ['|', ('payment_order_id.name', operator, value),
                ('move_id.payment_order_id.name', operator, value)]

    @api.depends('direction', 'tipo_dte', 'state', 'move_id.move_type', 'move_id.state',
                 'move_id.payment_state')
    def _compute_disponible_pago(self):
        for document in self:
            move = document.move_id
            document.disponible_pago = document._sat_es_compra() and (
                document.state == 'pendiente'
                or (document.state == 'convertido_factura'
                    and move.move_type in ('in_invoice', 'in_refund')
                    and move.state == 'posted'
                    and move.payment_state != 'paid'))

    def _search_disponible_pago(self, operator, value):
        if operator in ('in', 'not in'):
            positivo = (True in value) == (operator == 'in')
        elif operator in ('=', '!='):
            positivo = bool(value) == (operator == '=')
        else:
            return NotImplemented
        domain = [
            '|', ('direction', '=', 'recibida'), ('tipo_dte', 'in', list(TIPOS_DTE_FACTURA_ESPECIAL)),
            '|', ('state', '=', 'pendiente'),
            '&', '&', '&', ('state', '=', 'convertido_factura'),
            ('move_id.move_type', 'in', ('in_invoice', 'in_refund')),
            ('move_id.state', '=', 'posted'),
            ('move_id.payment_state', '!=', 'paid'),
        ]
        return domain if positivo else ['!'] + domain

    def _sat_es_compra(self):
        """True si el documento debe contabilizarse como compra (factura de
        proveedor) aunque la SAT lo marque direction='emitida' - hoy, solo la
        Factura Especial (FESP, ver TIPOS_DTE_FACTURA_ESPECIAL). Centralizado
        aquí porque tanto action_convertir_a_factura como
        _sat_get_default_iva_tax necesitan el mismo criterio."""
        return self.direction == 'recibida' or self.tipo_dte in TIPOS_DTE_FACTURA_ESPECIAL

    def _sat_get_default_iva_tax(self):
        """Impuesto de IVA a asignar por defecto en action_convertir_a_factura cuando
        una línea trae monto_iva > 0 en el propio DTE pero no tiene tax_ids puesto a
        mano. Se busca por tipo/importe (12%, purchase en recibidas/FESP o sale en
        el resto de emitidas) en vez de por un external ID fijo: los impuestos que
        vienen de un account.chart.template (ej. l10n_gt) se instancian con un ID
        distinto por compañía, no hay un ID único reutilizable entre instalaciones.
        Si no encuentra ninguno (plan de cuentas de Guatemala no aplicado, o ningún
        impuesto de 12% configurado), regresa vacío - se deja sin tax_ids en vez de
        adivinar con otro impuesto, igual que el resto de este módulo.
        """
        type_tax_use = 'purchase' if self._sat_es_compra() else 'sale'
        return self.env['account.tax'].search([
            ('company_id', '=', self.company_id.id),
            ('type_tax_use', '=', type_tax_use),
            ('amount_type', '=', 'percent'),
            ('amount', '=', 12.0),
        ], limit=1)

    def _sat_get_retencion_taxes_fesp(self):
        """Impuestos de retención (ISR 5% + IVA 12%) a asignar por defecto en las líneas de
        una Factura Especial (FESP), ADEMÁS del IVA de _sat_get_default_iva_tax - a diferencia
        de una Constancia de Retención (que depende del régimen del vendedor y nunca se puede
        inferir del documento, ver construtec.sat.retention), en una FESP la ley obliga siempre
        a retener el 100% del IVA y el 5% de ISR sobre la base imponible, y el propio XML lo
        confirma (monto_retencion_isr_fesp/monto_retencion_iva_fesp, ver
        _extraer_retencion_fesp en sat_document_import.py) - por eso aquí SÍ es seguro
        auto-asignar. Se buscan por tipo/importe (purchase, -5%/-12% - los mismos
        tax_isr_withhold/tax_vat_withhold de la plantilla l10n_gt), no por un external ID fijo,
        mismo criterio que _sat_get_default_iva_tax. Vacío si el documento no trae retención
        real (monto en 0) o si esos impuestos no están configurados - nunca se adivina con
        otro impuesto."""
        if float_is_zero(self.monto_retencion_isr_fesp, precision_digits=2) and \
                float_is_zero(self.monto_retencion_iva_fesp, precision_digits=2):
            return self.env['account.tax']
        return self.env['account.tax'].search([
            ('company_id', '=', self.company_id.id),
            ('type_tax_use', '=', 'purchase'),
            ('amount_type', '=', 'percent'),
            ('amount', 'in', (-5.0, -12.0)),
        ])

    def _sat_find_or_create_partner(self, nit, name):
        if not nit:
            return self.env['res.partner']
        from .sat_document_import import _fix_mangled_accents, _refresh_learned_words
        _refresh_learned_words(self.env, max_age=86400)
        name =_fix_mangled_accents(name) if name else name
        partner = self.env['res.partner'].search([('vat', '=', nit)], limit=1)
        if partner:
            # Si el contacto quedó con "?" en lugar de tildes y ahora llega un nombre mejor
            # (sin "?"), se corrige; nunca se pisa un nombre limpio.
            if name and '?' in (partner.name or '') and '?' not in name:
                partner.sudo().write({'name': name})
            return partner
        country_gt = self.env['res.country'].search([('code', '=', 'GT')], limit=1)
        return self.env['res.partner'].create({
            'name': name or nit,
            'vat': nit,
            'country_id': country_gt.id if country_gt else False,
        })

    def _sat_create_attachment(self, document, filename, base64_data):
        if not base64_data:
            return self.env['ir.attachment']
        return self.env['ir.attachment'].create({
            'name': filename or document.numero_autorizacion,
            'datas': base64_data,
            'res_model': 'construtec.sat.document',
            'res_id': document.id,
        })

    def _sat_revertir_a_pendiente(self):
        """Si el asiento contable/orden de compra/pedido de venta generado a partir de
        este documento se borra, el documento vuelve a 'pendiente' - para que se
        pueda volver a convertir en vez de quedar con un estado "convertido" que
        apunta a un registro que ya no existe. Llamado desde los unlink() de
        account.move/purchase.order/sale.order en este módulo (cada uno tiene su
        propio sat_document_id de vuelta hacia acá) - nunca desde aquí mismo."""
        for document in self:
            if document.state == 'pendiente':
                continue
            document.write({
                'state': 'pendiente',
                'move_id': False,
                'purchase_order_id': False,
                'sale_order_id': False,
            })

    def action_convertir_a_factura(self):
        self.ensure_one()
        if self.state != 'pendiente':
            raise UserError(self.env._('Este documento ya fue convertido.'))
        if not self.partner_id:
            raise UserError(self.env._(
                'Define el Contacto (resuelto por NIT) antes de convertir a factura.'))
        if not self.line_ids:
            raise UserError(self.env._('El documento no tiene líneas que convertir.'))
        lineas_sin_cuenta = self.line_ids.filtered(lambda l: not l.account_id)
        if lineas_sin_cuenta:
            raise UserError(self.env._(
                'Completa la Cuenta Contable de todas las líneas antes de convertir.'))

        es_nota_credito = self.tipo_dte in TIPOS_DTE_NOTA_CREDITO
        es_nota_debito = self.tipo_dte == 'NDEB'
        if self._sat_es_compra():
            move_type = 'in_refund' if es_nota_credito else 'in_invoice'
        else:
            move_type = 'out_refund' if es_nota_credito else 'out_invoice'

        # NCRE/NDEB: si el DTE trae a qué documento corrige (complemento "Notas",
        # ver _extraer_referencia_nota en sat_document_import.py) y ese documento
        # ya fue convertido en Odoo, se vincula el move resultante con el original
        # (reversed_entry_id / debit_origin_id) - ver CLAUDE.md para el porqué:
        # sin esto, la nota queda como un asiento suelto que hay que conciliar a
        # mano, y no hay garantía de que el usuario le ponga los mismos impuestos
        # que la factura original. Si no se encuentra (documento fuera de rango,
        # aún no importado, o el DTE no traía el complemento), se seguía haciendo
        # lo mismo que antes: se crea igual, sin vínculo, y se avisa por chatter.
        documento_referencia = self.env['construtec.sat.document']
        if (es_nota_credito or es_nota_debito) and self.numero_autorizacion_referencia:
            documento_referencia = self.search([
                ('numero_autorizacion', '=', self.numero_autorizacion_referencia),
                ('move_id', '!=', False),
            ], limit=1)

        # Si el documento de referencia tiene un único impuesto uniforme en todas
        # sus líneas, se usa como default para las líneas de la nota que todavía
        # no tengan tax_ids propios - nunca se pisa uno ya puesto a mano, y si la
        # factura original usó impuestos distintos por línea no se adivina cuál
        # corresponde a cuál (mismo criterio de "no adivinar" del resto del
        # módulo).
        tax_ids_default = False
        if documento_referencia and documento_referencia.move_id:
            lineas_producto = documento_referencia.move_id.invoice_line_ids.filtered(
                lambda l: l.display_type == 'product')
            combinaciones_impuestos = {tuple(sorted(l.tax_ids.ids)) for l in lineas_producto}
            if len(combinaciones_impuestos) == 1:
                tax_ids_default = list(next(iter(combinaciones_impuestos)))

        invoice_line_ids = []
        for linea in self.line_ids:
            if linea.tax_ids:
                tax_ids_linea = linea.tax_ids.ids
            elif tax_ids_default:
                tax_ids_linea = tax_ids_default
            elif not float_is_zero(linea.monto_iva, precision_digits=2):
                # La línea SÍ trae IVA en el propio DTE pero nadie le puso tax_ids
                # a mano todavía - se asigna la "etiqueta" de IVA correspondiente
                # (por dirección: crédito fiscal en recibidas, IVA por pagar en
                # emitidas) buscada por importe/tipo, no por un ID fijo de plantilla
                # (los impuestos generados desde account.chart.template tienen un
                # ID distinto por compañía, no uno fijo reutilizable entre
                # instalaciones). Los demás impuestos específicos del DTE
                # (monto_petroleo, etc.) NO se traducen a account.tax a propósito -
                # ver CLAUDE.md, sección de impuestos.
                tax_ids_linea = self._sat_get_default_iva_tax().ids
                if self.tipo_dte in TIPOS_DTE_FACTURA_ESPECIAL:
                    # FESP: además del IVA, la ley obliga a retener ISR/IVA - ver
                    # _sat_get_retencion_taxes_fesp (confirmado por el propio
                    # XML, no una suposición).
                    tax_ids_linea += self._sat_get_retencion_taxes_fesp().ids
            else:
                tax_ids_linea = []
            vals = {
                'name': linea.descripcion,
                'quantity': linea.cantidad or 1.0,
                'price_unit': linea.precio_unitario,
                'account_id': linea.account_id.id,
                'tax_ids': [(6, 0, tax_ids_linea)],
                'analytic_distribution': linea.analytic_distribution,
                'sat_document_line_id': linea.id,
                'sat_bien_o_servicio': linea.bien_o_servicio,
            }
            # Descuento del DTE -> % de descuento de la línea (bug real 2026-10-13: antes se
            # ignoraba y la factura quedaba por el precio de lista, ej. Q300.93 en vez de los
            # Q285.88 certificados). El DTE trae el descuento en monto; Odoo lo pide en %.
            bruto = (linea.cantidad or 1.0) * linea.precio_unitario
            if linea.monto_descuento and not float_is_zero(bruto, precision_digits=2):
                vals['discount'] = float_round(
                    linea.monto_descuento / bruto * 100.0,
                    precision_digits=self.env['decimal.precision'].precision_get('Discount'))
            if linea.product_id:
                vals['product_id'] = linea.product_id.id
            invoice_line_ids.append((0, 0, vals))

        fecha = self.fecha_certificacion.date()
        move_vals = {
            'move_type': move_type,
            'partner_id': self.partner_id.id,
            'invoice_date': fecha,
            'invoice_date_due': self.fecha_vencimiento or fecha,
            'date': fecha,
            'currency_id': self.currency_id.id,
            'ref': self.numero_documento or self.numero_autorizacion,
            'invoice_line_ids': invoice_line_ids,
            'sat_document_id': self.id,
            'sat_tipo_dte': self.tipo_dte,
            'sat_tipo_compra': self.tipo_compra,
        }
        # Si este Documento SAT ya estaba reclamado por una Orden de Pago (candado de
        # construtec_account_payment_order_19, mientras seguía Pendiente - ver payment_order_id
        # arriba), la factura recién creada hereda ese mismo vínculo de una vez - sin esto,
        # convertir a mano desde el propio formulario del Documento SAT (en vez de vía
        # action_approve(), que antes hacía este mismo write() por separado) dejaba la factura
        # sin payment_order_id: desaparecía de la pestaña "Documentos SAT" de la Orden (su
        # cálculo depende de factura_ids, que a su vez depende de este campo) sin aparecer nunca
        # en "Facturas" tampoco - bug real reportado por el usuario 2026-09-30. Al ponerlo aquí,
        # en el ÚNICO lugar que crea la factura, cualquier camino de conversión (a mano o vía
        # Aprobar) queda cubierto por igual - action_approve() ya no necesita repetir este write.
        if self.payment_order_id:
            move_vals['payment_order_id'] = self.payment_order_id.id
        if documento_referencia and documento_referencia.move_id:
            if es_nota_credito:
                move_vals['reversed_entry_id'] = documento_referencia.move_id.id
            elif es_nota_debito:
                move_vals['debit_origin_id'] = documento_referencia.move_id.id

        move = self.env['account.move'].create(move_vals)
        # Requisiciones que compartían este documento mientras estaba Pendiente: ahora ven la factura.
        for orden in self.payment_order_compartido_ids.filtered(
                lambda o: o.state not in ('rechazado', 'cancelado')):
            if orden != move.payment_order_id:
                orden.factura_compartida_ids = [(4, move.id)]

        if (es_nota_credito or es_nota_debito) and not (documento_referencia and documento_referencia.move_id):
            move.message_post(body=self.env._(
                'No se encontró en Odoo el documento de referencia de esta nota '
                '(No. Autorización %(numero)s) - se creó sin vincular a la factura/nota '
                'original. Verifica manualmente que los impuestos coincidan y concilia '
                'a mano si corresponde.',
                numero=self.numero_autorizacion_referencia or self.env._('no informado en el DTE'),
            ))

        adjuntos = self.xml_attachment_id | self.pdf_attachment_id
        if adjuntos:
            adjuntos.write({'res_model': 'account.move', 'res_id': move.id})
        if self.pdf_attachment_id:
            move.message_main_attachment_id = self.pdf_attachment_id

        self.write({'move_id': move.id, 'state': 'convertido_factura'})

        return self.action_ver_factura()

    def action_sincronizar_a_factura(self):
        """Botón "Sincronizar a Factura" (visible solo cuando state == 'convertido_factura'):
        vuelve a copiar hacia la factura YA GENERADA los campos que el usuario puede seguir
        editando en este Documento SAT después de la conversión inicial - tipo_dte/tipo_compra
        (cabecera), bien_o_servicio y analytic_distribution (por línea, vía sat_document_line_id,
        fijado en cada línea al momento de convertir). Explícitamente NO toca account_id/tax_ids
        de las líneas de la factura ya creada - esos representan decisiones contables ya tomadas
        que esta sincronización no debe pisar (mismo criterio que action_rectificar_desde_xml).

        Deliberadamente un botón separado de action_rectificar_desde_xml (que solo actúa sobre
        documentos 'pendiente'/NCRE-NDEB y refresca desde el XML) - éste actúa sobre documentos
        YA convertidos y refresca desde los propios campos del Documento SAT, sin volver a leer
        el XML."""
        self.ensure_one()
        if self.state != 'convertido_factura' or not self.move_id:
            raise UserError(self.env._(
                'Este documento no tiene una factura generada para sincronizar.'))

        self.move_id.write({
            'sat_tipo_dte': self.tipo_dte,
            'sat_tipo_compra': self.tipo_compra,
        })
        lineas_actualizadas = 0
        for linea in self.line_ids:
            move_line = self.move_id.invoice_line_ids.filtered(
                lambda l, linea=linea: l.sat_document_line_id == linea)
            if not move_line:
                continue
            move_line.write({
                'sat_bien_o_servicio': linea.bien_o_servicio,
                'analytic_distribution': linea.analytic_distribution,
            })
            lineas_actualizadas += 1

        self.move_id.message_post(body=self.env._(
            'Sincronizado desde el Documento SAT: Tipo de Documento, Tipo de Compra, y Bien/'
            'Servicio + distribución analítica en %(cantidad)s línea(s).',
            cantidad=lineas_actualizadas,
        ))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._('Sincronizar a Factura'),
                'message': self.env._(
                    '%(cantidad)s línea(s) actualizadas en la factura.', cantidad=lineas_actualizadas),
                'type': 'success',
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_aplicar_retenciones_fesp(self):
        """Botón "Aplicar Retenciones FESP" (visible solo en Factura Especial YA convertida,
        con retención real confirmada por el XML): agrega los impuestos de retención de ISR/IVA
        (ver _sat_get_retencion_taxes_fesp) a las líneas de la factura YA GENERADA que todavía
        no los tengan - retrofit para facturas convertidas ANTES de que este módulo supiera leer
        el complemento RetencionesFacturaEspecial del XML. Las conversiones NUEVAS ya no
        necesitan este botón: action_convertir_a_factura() aplica estos impuestos automáticamente
        desde el principio.

        Deliberadamente separado de action_sincronizar_a_factura (que a propósito nunca toca
        tax_ids) - agregar un impuesto de retención SÍ es una decisión contable, pero una que la
        ley fija siempre igual para una FESP y que el propio XML confirma, así que aquí sí se
        justifica aplicarla con un botón dedicado en vez de dejarla 100% manual. Solo AGREGA
        impuestos que falten (no quita ni reemplaza tax_ids existentes) - si una línea ya trae
        ambos impuestos de retención, se deja intacta."""
        self.ensure_one()
        if self.tipo_dte not in TIPOS_DTE_FACTURA_ESPECIAL:
            raise UserError(self.env._('Esto solo aplica a Factura Especial (FESP).'))
        if self.state != 'convertido_factura' or not self.move_id:
            raise UserError(self.env._(
                'Este documento no tiene una factura generada para aplicar retenciones.'))
        retenciones = self._sat_get_retencion_taxes_fesp()
        if not retenciones:
            raise UserError(self.env._(
                'No se encontraron los impuestos de retención (purchase, -5%% o -12%%) '
                'configurados en Odoo, o el documento no trae montos de retención en el XML.'))

        lineas_actualizadas = 0
        for move_line in self.move_id.invoice_line_ids.filtered(lambda l: l.display_type == 'product'):
            faltantes = retenciones - move_line.tax_ids
            if not faltantes:
                continue
            move_line.tax_ids = [(4, tax.id) for tax in faltantes]
            lineas_actualizadas += 1

        self.move_id.message_post(body=self.env._(
            'Aplicadas las retenciones de Factura Especial (ISR %(isr)s / IVA %(iva)s) en '
            '%(cantidad)s línea(s).',
            isr=self.monto_retencion_isr_fesp, iva=self.monto_retencion_iva_fesp,
            cantidad=lineas_actualizadas,
        ))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._('Aplicar Retenciones FESP'),
                'message': self.env._(
                    '%(cantidad)s línea(s) actualizadas en la factura.', cantidad=lineas_actualizadas),
                'type': 'success',
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    @api.model
    def registrar_retencion_isr_facturas_especiales_web(
            self, numero_autorizacion, monto_retencion,
            nit_retenido=None, serie=None, numero_factura=None):
        """Punto de entrada para el bot de "Retenciones Web > Consulta constancias de
        retención > Retenciones que Declara: Facturas Especiales" (ver
        construtec_account_19/CLAUDE.md) - a diferencia de las otras 3 categorías de esa
        misma pantalla (Opcional Simplificado, Rentas de Capital Inmobiliario/Mobiliario,
        manejadas por construtec.sat.retention.emitida vía PDF), esta categoría NO tiene
        PDF descargable NI un número de constancia propio (confirmado en vivo: la tabla de
        resultados ni siquiera trae esa columna para esta categoría) - la única clave real
        es "Número de Autorización", que es EXACTAMENTE el mismo UUID ya usado como
        numero_autorizacion en este modelo. Por eso esto no crea un registro nuevo tipo
        "constancia": rellena directamente el campo monto_retencion_isr_fesp que YA existe
        aquí (normalmente poblado desde el complemento RetencionesFacturaEspecial del propio
        XML, ver _extraer_retencion_fesp) - Retenciones Web es una SEGUNDA fuente para el
        mismo dato, útil para los casos (todavía no vistos) donde el XML no lo trajera.

        Fills-blanks-only, mismo criterio que el resto del módulo: si monto_retencion_isr_fesp
        ya estaba en cero, se rellena con el valor de Retenciones Web; si ya tenía un valor y
        coincide, no hace nada; si ya tenía un valor y NO coincide, se deja constancia del
        desacuerdo en construtec.sat.import.log para revisión manual - nunca se sobreescribe
        adivinando cuál de las dos fuentes es la correcta.

        `nit_retenido`/`serie`/`numero_factura` (opcionales, también scrapeados de la misma
        fila de Retenciones Web) sirven de RESPALDO para identificar el documento cuando
        numero_autorizacion todavía no calza con ningún documento importado (mismo criterio
        de "Serie + Número de Factura" que ya usa construtec.sat.retention.emitida.line para
        las otras 3 categorías) - y, aunque el respaldo tampoco encuentre nada, quedan en el
        mensaje del log para que una persona pueda identificar a simple vista de qué factura
        se trata (Serie/NIT/Número), en vez de solo un UUID opaco. Si de plano no hay ningún
        documento con ese numero_autorizacion NI con esa Serie+Número (el bot puede correr
        antes de que el XML se haya importado, o para un NIT/rango que este Odoo no maneja),
        tampoco se crea nada - solo queda el registro en el log para que se pueda reconciliar
        después."""
        Log = self.env['construtec.sat.import.log']
        document = self.search([('numero_autorizacion', '=', numero_autorizacion)], limit=1)

        if not document and serie and numero_factura:
            # Respaldo: mismo criterio "Serie + Número de Factura" que
            # construtec.sat.retention.emitida.line usa para las otras 3
            # categorías - filtrado a FESP porque esta categoría específica
            # solo aplica a esas, y a la compañía activa (mismo resguardo que
            # ese otro _sat_buscar_documento) - Serie+Número solo es único
            # dentro del propio esquema de numeración de cada proveedor, así
            # que sin este filtro una base con más de una compañía podría
            # cruzar por error la Serie+Número de un proveedor de OTRA
            # compañía. Además de la protección de ir.rule (ver
            # security/sat_multicompany_rules.xml), este filtro explícito
            # también protege una llamada sudo() donde ir.rule no aplicaría.
            document = self.search([
                ('serie', '=', serie),
                ('numero_documento', '=', numero_factura),
                ('tipo_dte', 'in', TIPOS_DTE_FACTURA_ESPECIAL),
                ('company_id', '=', self.env.company.id),
            ], limit=1)

        if not document:
            identificacion = self.env._(
                'Serie %(serie)s / Número %(numero)s / NIT %(nit)s',
                serie=serie or '?', numero=numero_factura or '?', nit=nit_retenido or '?',
            )
            Log.create({
                'numero_autorizacion': numero_autorizacion,
                'state': 'no_encontrado',
                'message': self.env._(
                    'Retención ISR de Q%(monto)s (Facturas Especiales, Retenciones Web) no se '
                    'pudo vincular ni por Número de Autorización ni por Serie+Número: no existe '
                    'ningún documento SAT con esos datos todavía (%(id)s).',
                    monto=monto_retencion, id=identificacion),
            })
            return {'state': 'no_encontrado', 'document_id': False}

        if document.tipo_dte not in TIPOS_DTE_FACTURA_ESPECIAL:
            Log.create({
                'numero_autorizacion': numero_autorizacion, 'direction': document.direction,
                'document_id': document.id, 'state': 'error',
                'message': self.env._(
                    'El documento %(num)s no es una Factura Especial (tipo_dte=%(tipo)s) - se '
                    'esperaba FESP.', num=numero_autorizacion, tipo=document.tipo_dte),
            })
            return {'state': 'error', 'document_id': document.id}

        if float_is_zero(document.monto_retencion_isr_fesp, precision_digits=2):
            document.monto_retencion_isr_fesp = monto_retencion
            estado = 'success'
            mensaje = self.env._(
                'Retención ISR de Q%(monto)s (Facturas Especiales, Retenciones Web) rellenada - '
                'el XML no la traía capturada.', monto=monto_retencion)
        elif not float_is_zero(document.monto_retencion_isr_fesp - monto_retencion, precision_digits=2):
            estado = 'error'
            mensaje = self.env._(
                'Retención ISR de Retenciones Web (Q%(web)s) no coincide con la ya capturada '
                'del XML (Q%(xml)s) para %(num)s - revisar a mano, no se sobreescribió.',
                web=monto_retencion, xml=document.monto_retencion_isr_fesp, num=numero_autorizacion)
        else:
            estado = 'success'
            mensaje = self.env._(
                'Retención ISR de Retenciones Web (Q%(monto)s) ya coincidía con la del XML - '
                'sin cambios.', monto=monto_retencion)

        Log.create({
            'numero_autorizacion': numero_autorizacion, 'direction': document.direction,
            'document_id': document.id, 'state': estado, 'message': mensaje,
        })

        if document.state == 'convertido_factura' and document.move_id \
                and document.move_id.state == 'posted':
            try:
                if document._sat_get_retencion_taxes_fesp():
                    document.action_aplicar_retenciones_fesp()
            except Exception:
                _logger.exception(
                    'No se pudo aplicar automáticamente la retención FESP de %s tras '
                    'registrar el dato de Retenciones Web.', numero_autorizacion,
                )

        return {'state': estado, 'document_id': document.id}

    def action_convertir_a_factura_masivo(self):
        """Versión en lote de action_convertir_a_factura(), para seleccionar varios
        documentos SAT en la vista lista (compras, ventas, notas de crédito/débito -
        cualquier mezcla) y convertirlos de una vez, desde el menú Acciones. Reusa
        exactamente la misma lógica/validaciones por documento (move_type según
        dirección + tipo_dte, vínculo con el documento de referencia si aplica,
        etc.) - esto solo la llama en bucle.

        Un documento con error (ej. sin Cuenta Contable en alguna línea, o ya
        convertido) NO detiene el resto: se sigue con los demás y se reporta un
        resumen al final. Cada intento corre en su propio savepoint - si algo
        falla a nivel de base de datos (no solo una validación de UserError antes
        de tocar la BD), evita que ese fallo deje la transacción de todo el lote
        en un estado inválido para los documentos restantes.
        """
        convertidos = 0
        ya_convertidos = 0
        errores = []
        for document in self:
            if document.state != 'pendiente':
                ya_convertidos += 1
                continue
            try:
                with self.env.cr.savepoint():
                    document.action_convertir_a_factura()
                convertidos += 1
            except Exception as exc:
                _logger.exception(
                    'Conversión masiva a factura/nota: error al convertir %s', document.numero_autorizacion)
                errores.append(f'{document.numero_autorizacion}: {exc}')

        if errores:
            _logger.warning('Conversión masiva a factura/nota: %s errores.\n%s', len(errores), '\n'.join(errores))

        mensaje = (
            f"Convertidos: {convertidos} | "
            f"Ya convertidos (omitidos): {ya_convertidos} | "
            f"Errores: {len(errores)}"
        )
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Conversión masiva a Factura/Nota',
                'message': mensaje,
                'sticky': bool(errores),
                'type': 'warning' if errores else 'success',
                # Sin esto, si el botón se dispara desde el formulario abierto de UNO
                # de los documentos convertidos, ese formulario se queda mostrando
                # los datos viejos (state='Pendiente', botones de conversión, etc.)
                # hasta que el usuario refresca la página a mano - una notificación
                # sola no hace que el cliente web vuelva a leer el registro.
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_aplicar_reglas_categorizacion(self):
        """Reintenta las Reglas de Categorización (construtec.sat.categorization.rule)
        sobre uno o varios documentos YA existentes - pensado para cuando se crea o
        edita una regla después de haber importado las facturas, o para documentos
        cuyo Excel llegó antes de que existiera la regla que necesitaban. Reusa
        _sat_apply_to_line() (mismo método que corre automático al importar), así
        que sigue sin pisar ningún account_id/tax_ids que una línea ya tenga.
        Solo tiene efecto en documentos 'pendiente' - uno ya convertido no cambia
        nada al tocar sus líneas."""
        categorization_model = self.env['construtec.sat.categorization.rule']
        documentos_procesados = 0
        lineas_actualizadas = 0
        for document in self:
            if document.state != 'pendiente':
                continue
            documentos_procesados += 1
            for line in document.line_ids:
                if categorization_model._sat_apply_to_line(document, line):
                    lineas_actualizadas += 1

        mensaje = f"Documentos revisados: {documentos_procesados} | Líneas actualizadas: {lineas_actualizadas}"
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Reglas de Categorización',
                'message': mensaje,
                'sticky': False,
                'type': 'success',
                # Igual que en action_convertir_a_factura_masivo: sin esto, el
                # formulario abierto del documento sigue mostrando las líneas sin
                # cuenta/impuestos aunque el backend sí las haya rellenado - hay
                # que forzar al cliente web a releer el registro.
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    _CAMPOS_RECTIFICABLES_DESDE_XML = [
        'tipo_dte', 'numero_autorizacion_referencia', 'motivo_ajuste_nota',
        'serie', 'numero_documento', 'fecha_certificacion', 'fecha_vencimiento',
        'etiquetas_no_reconocidas',
        'nit_emisor', 'nombre_emisor', 'nombre_comercial_emisor', 'direccion_emisor',
        'codigo_establecimiento', 'nit_receptor', 'nombre_receptor',
        'nit_certificador', 'nombre_certificador', 'moneda_codigo',
        'monto_total', 'monto_iva', 'monto_petroleo', 'monto_turismo_hospedaje',
        'monto_turismo_pasajes', 'monto_timbre_prensa', 'monto_bomberos',
        'monto_tasa_municipal', 'monto_bebidas_alcoholicas', 'monto_tabaco',
        'monto_cemento', 'monto_bebidas_no_alcoholicas', 'monto_tarifa_portuaria',
        'monto_retencion_isr_fesp', 'monto_retencion_iva_fesp', 'monto_neto_pagado_fesp',
    ]

    def _sat_verificar_enlace_nota(self, document):
        """Para una NCRE/NDEB YA CONVERTIDA: si su numero_autorizacion_referencia
        apunta a un documento que a su vez ya tiene move_id, pero el move de ESTA
        nota todavía no quedó vinculado (reversed_entry_id/debit_origin_id vacío -
        típicamente porque al convertirla la primera vez el documento original
        todavía no se había importado/convertido), lo vincula ahora. Para NCRE
        además intenta conciliar de una vez si ambos moves ya están posteados
        (_reconcile_reversed_moves, el mismo mecanismo que Odoo dispara solo al
        postear - aquí hay que llamarlo a mano porque el posteo ya pasó hace
        rato). Devuelve True si corrigió algo, False si no había nada que
        arreglar (ya estaba vinculado, no es nota, o la referencia sigue sin
        encontrarse)."""
        es_nota_credito = document.tipo_dte in TIPOS_DTE_NOTA_CREDITO
        es_nota_debito = document.tipo_dte == 'NDEB'
        if not (es_nota_credito or es_nota_debito):
            return False
        if not document.move_id or not document.numero_autorizacion_referencia:
            return False

        campo_enlace = 'reversed_entry_id' if es_nota_credito else 'debit_origin_id'
        if document.move_id[campo_enlace]:
            return False  # ya estaba vinculada, nada que hacer

        referencia = self.search([
            ('numero_autorizacion', '=', document.numero_autorizacion_referencia),
            ('move_id', '!=', False),
        ], limit=1)
        if not (referencia and referencia.move_id):
            return False

        document.move_id.write({campo_enlace: referencia.move_id.id})
        if es_nota_credito and document.move_id.state == 'posted' and referencia.move_id.state == 'posted':
            referencia.move_id._reconcile_reversed_moves(document.move_id, False)
        document.move_id.message_post(body=self.env._(
            'Rectificar desde XML: se encontró y vinculó el documento de referencia '
            '(No. Autorización %(numero)s), que no estaba disponible cuando se convirtió '
            'esta nota originalmente.',
            numero=document.numero_autorizacion_referencia,
        ))
        return True

    def action_rectificar_desde_xml(self):
        """Botón/acción "Rectificar desde XML": vuelve a leer el XML YA ADJUNTO a
        este documento con el parser actual (_parse_dte_xml) y refresca los campos
        de encabezado que salen de ahí - caso real que lo motivó: una factura de
        combustible cuyo Impuesto Petróleo quedó en 0.00 porque, al momento de
        importarla, el parser solo leía el TotalImpuesto de NombreCorto='IVA' del
        header y descartaba cualquier otro (como PETROLEO) - ya corregido en
        _parse_dte_xml, pero los documentos importados ANTES de ese fix se
        quedaron con el dato viejo. Sirve en general para cualquier corrección al
        parser, no solo esta.

        Deliberadamente NO toca numero_autorizacion (es la clave de búsqueda),
        direction, partner_id, state, ni line_ids - solo los campos listados en
        _CAMPOS_RECTIFICABLES_DESDE_XML, que son exactamente los que
        create_from_dte() ya escribe desde el mismo parser al crear el documento.
        No re-resuelve el contacto ni toca las líneas (cuentas/impuestos/producto
        ya asignados a mano) para no pisar decisiones ya tomadas por el usuario.

        Tras rectificar, reintenta las Reglas de Categorización sobre las líneas
        (por si un monto que antes estaba en 0, como monto_petroleo, ahora
        satisface la condición de alguna regla). Requiere un XML adjunto - se
        omiten sin error los documentos que no lo tengan.

        Para cualquier documento YA CONVERTIDO A FACTURA (state == 'convertido_factura',
        sin importar tipo_dte): además de refrescar el encabezado del propio Documento
        SAT, empuja lo que corresponda hacia la factura YA GENERADA - mismo alcance que
        action_sincronizar_a_factura() (tipo_dte/tipo_compra/bien_o_servicio/
        analytic_distribution, nunca account_id/tax_ids ya decididos a mano) y, si es
        Factura Especial con retención pendiente, también action_aplicar_retenciones_fesp()
        (agrega el impuesto de retención solo si falta, nunca lo quita/reemplaza). Para
        NCRE/NDEB específicamente, además se verifica/corrige el vínculo con su documento
        de referencia (ver _sat_verificar_enlace_nota()) tanto si está convertida como si
        no. Un documento convertido a Orden de Compra/Pedido de Venta (sin move_id) no
        tiene factura a la cual empujar nada - se omite.
        """
        # Import diferido (no al nivel del módulo): sat_document_import.py extiende
        # este mismo modelo (_inherit = 'construtec.sat.document') - un import al
        # nivel de módulo aquí arriba dispara su ejecución ANTES de que esta clase
        # termine de definirse con _name, y el registro de Odoo revienta con
        # "Model 'construtec.sat.document' does not exist in registry." (bug real,
        # encontrado y corregido durante el desarrollo de esta misma acción).
        from .sat_document_import import _parse_dte_xml

        categorization_model = self.env['construtec.sat.categorization.rule']
        rectificados = 0
        enlaces_corregidos = 0
        omitidos = 0
        errores = []
        for document in self:
            if not document.xml_attachment_id:
                omitidos += 1
                continue
            try:
                with self.env.cr.savepoint():
                    if document.state == 'pendiente':
                        xml_bytes = base64.b64decode(document.xml_attachment_id.datas)
                        datos = _parse_dte_xml(xml_bytes)
                        vals = {
                            campo: datos[campo] for campo in self._CAMPOS_RECTIFICABLES_DESDE_XML
                            if campo in datos
                        }
                        vals['currency_id'] = document._sat_resolve_currency(datos.get('moneda_codigo')).id
                        document.write(vals)
                        for line in document.line_ids:
                            categorization_model._sat_apply_to_line(document, line)
                        rectificados += 1
                    elif document.move_id:
                        # Ya convertido a factura: refresca el encabezado con lo último
                        # que diga el XML y empuja lo que corresponda hacia la factura
                        # ya creada - ver docstring de arriba para el alcance exacto.
                        xml_bytes = base64.b64decode(document.xml_attachment_id.datas)
                        datos = _parse_dte_xml(xml_bytes)
                        vals = {
                            campo: datos[campo] for campo in self._CAMPOS_RECTIFICABLES_DESDE_XML
                            if campo in datos
                        }
                        vals['currency_id'] = document._sat_resolve_currency(datos.get('moneda_codigo')).id
                        document.write(vals)
                        document.action_sincronizar_a_factura()
                        if document.tipo_dte in TIPOS_DTE_FACTURA_ESPECIAL \
                                and document._sat_get_retencion_taxes_fesp():
                            document.action_aplicar_retenciones_fesp()
                        if document._sat_verificar_enlace_nota(document):
                            enlaces_corregidos += 1
                        rectificados += 1
                    elif document._sat_verificar_enlace_nota(document):
                        enlaces_corregidos += 1
                    else:
                        omitidos += 1
            except Exception as exc:
                _logger.exception('Rectificar desde XML: error en documento %s', document.numero_autorizacion)
                errores.append(f'{document.numero_autorizacion}: {exc}')

        mensaje = (
            f"Encabezados corregidos: {rectificados} | "
            f"Enlaces de nota corregidos: {enlaces_corregidos} | "
            f"Omitidos: {omitidos} | "
            f"Errores: {len(errores)}"
        )
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Rectificar desde XML',
                'message': mensaje,
                'sticky': bool(errores),
                'type': 'warning' if errores else 'success',
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_ver_factura(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': self.move_id.id,
            'target': 'current',
        }

    def action_convertir_a_orden_compra(self):
        self.ensure_one()
        if self.direction != 'recibida':
            raise UserError(self.env._(
                'Solo los documentos Recibidos (compras) se pueden convertir a Orden de Compra.'))
        if self.state != 'pendiente':
            raise UserError(self.env._('Este documento ya fue convertido.'))
        if not self.partner_id:
            raise UserError(self.env._(
                'Define el Contacto (resuelto por NIT) antes de convertir a Orden de Compra.'))
        if not self.line_ids:
            raise UserError(self.env._('El documento no tiene líneas que convertir.'))

        order_line_ids = []
        for linea in self.line_ids:
            producto = linea.product_id or self._sat_get_or_create_generic_product(linea.descripcion)
            order_line_ids.append((0, 0, {
                'product_id': producto.id,
                'name': linea.descripcion,
                'product_qty': linea.cantidad or 1.0,
                'price_unit': linea.precio_unitario,
                'tax_ids': [(6, 0, linea.tax_ids.ids)],
                'analytic_distribution': linea.analytic_distribution,
            }))

        order = self.env['purchase.order'].create({
            'partner_id': self.partner_id.id,
            'date_order': self.fecha_certificacion,
            'partner_ref': self.numero_documento or self.numero_autorizacion,
            'currency_id': self.currency_id.id,
            'order_line': order_line_ids,
            'sat_document_id': self.id,
        })

        adjuntos = self.xml_attachment_id | self.pdf_attachment_id
        if adjuntos:
            adjuntos.write({'res_model': 'purchase.order', 'res_id': order.id})

        self.write({'purchase_order_id': order.id, 'state': 'convertido_orden_compra'})

        return self.action_ver_orden_compra()

    def action_ver_orden_compra(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'view_mode': 'form',
            'res_id': self.purchase_order_id.id,
            'target': 'current',
        }

    def action_convertir_a_pedido_venta(self):
        self.ensure_one()
        if self.direction != 'emitida':
            raise UserError(self.env._(
                'Solo los documentos Emitidos (ventas) se pueden convertir a Pedido de Venta.'))
        if self.tipo_dte in TIPOS_DTE_FACTURA_ESPECIAL:
            raise UserError(self.env._(
                'Una Factura Especial (FESP) documenta una compra, no una venta - conviértela '
                'a Factura (de proveedor) en vez de Pedido de Venta.'))
        if self.state != 'pendiente':
            raise UserError(self.env._('Este documento ya fue convertido.'))
        if not self.partner_id:
            raise UserError(self.env._(
                'Define el Contacto (resuelto por NIT) antes de convertir a Pedido de Venta.'))
        if not self.line_ids:
            raise UserError(self.env._('El documento no tiene líneas que convertir.'))

        order_line_ids = []
        for linea in self.line_ids:
            producto = linea.product_id or self._sat_get_or_create_generic_product(linea.descripcion)
            order_line_ids.append((0, 0, {
                'product_id': producto.id,
                'name': linea.descripcion,
                'product_uom_qty': linea.cantidad or 1.0,
                'price_unit': linea.precio_unitario,
                'tax_ids': [(6, 0, linea.tax_ids.ids)],
                'analytic_distribution': linea.analytic_distribution,
            }))

        order = self.env['sale.order'].create({
            'partner_id': self.partner_id.id,
            'date_order': self.fecha_certificacion,
            'client_order_ref': self.numero_documento or self.numero_autorizacion,
            'currency_id': self.currency_id.id,
            'order_line': order_line_ids,
            'sat_document_id': self.id,
        })

        adjuntos = self.xml_attachment_id | self.pdf_attachment_id
        if adjuntos:
            adjuntos.write({'res_model': 'sale.order', 'res_id': order.id})

        self.write({'sale_order_id': order.id, 'state': 'convertido_pedido_venta'})

        return self.action_ver_pedido_venta()

    def action_ver_pedido_venta(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'view_mode': 'form',
            'res_id': self.sale_order_id.id,
            'target': 'current',
        }

    def _sat_get_or_create_generic_product(self, descripcion):
        """Usada al convertir a Orden de Compra o a Pedido de Venta: ambas líneas
        necesitan product_id obligatorio, pero las líneas del documento SAT lo dejan
        en blanco a propósito (mapeo manual, ver construtec.sat.document.line.product_id).
        Si falta, se busca/crea un producto genérico "de paso" por nombre exacto de la
        descripción del DTE, marcado como inventariable (is_storable) y habilitado tanto
        para compra como para venta, ya que el mismo producto genérico puede terminar
        usándose desde cualquiera de las dos conversiones según qué documento SAT lo cree.
        """
        producto = self.env['product.product'].search([('name', '=', descripcion)], limit=1)
        if producto:
            return producto
        # is_storable vive en product.template, no en product.product: hay que crear la
        # plantilla y tomar su variante (Odoo la crea sola al no haber atributos/variantes).
        template = self.env['product.template'].create({
            'name': descripcion,
            'type': 'consu',
            'is_storable': True,
            'purchase_ok': True,
            'sale_ok': True,
        })
        return template.product_variant_id


class ConstructecSatDocumentLine(models.Model):
    _name = 'construtec.sat.document.line'
    _inherit = ['analytic.mixin']
    _description = 'Línea de Documento SAT (DTE) importado'

    document_id = fields.Many2one(
        'construtec.sat.document', string='Documento SAT', required=True, ondelete='cascade')
    numero_autorizacion = fields.Char(
        related='document_id.numero_autorizacion', string='No. Autorización SAT', store=True)
    partner_id = fields.Many2one(
        related='document_id.partner_id', string='Contacto', store=True)
    nit_contacto = fields.Char(related='document_id.nit_contacto', string='NIT', store=True)
    fecha_certificacion = fields.Datetime(
        related='document_id.fecha_certificacion', string='Fecha de Certificación', store=True)
    numero_linea = fields.Integer(string='No. Línea')
    bien_o_servicio = fields.Selection(BIEN_O_SERVICIO_SELECTION, string='Bien/Servicio')
    descripcion = fields.Char(string='Descripción', required=True)
    cantidad = fields.Float(string='Cantidad', default=1.0, digits='Product Unit')
    precio_unitario = fields.Float(string='Precio Unitario')
    monto_descuento = fields.Float(
        string='Descuento',
        help='Monto de descuento tal como viene en el DTE. Al convertir a factura se traduce '
             'al campo "Descuento" (%) de la línea de factura de Odoo.')
    otro_descuento = fields.Float(
        string='Otro Descuento', help='Campo "OtrosDescuento" del DTE, informativo.')
    monto_iva = fields.Float(string='IVA')
    monto_total = fields.Float(string='Total')
    monto_sin_iva = fields.Float(
        string='Monto sin IVA', compute='_compute_monto_sin_iva', store=True, readonly=False,
        help='Costo de la línea sin IVA y ya con el descuento. Al importar es el MontoGravable del XML; '
             'si el XML no lo trae (o la línea se edita a mano) es cantidad × precio − descuento − IVA.')
    product_id = fields.Many2one('product.product', string='Producto')
    account_id = fields.Many2one(
        'account.account', string='Cuenta Contable',
        help='Requerida para poder convertir el documento a factura. Se completa manualmente al '
             'revisar el documento importado - n8n no intenta mapearla automáticamente.')
    tax_ids = fields.Many2many('account.tax', string='Impuestos')

    @api.depends('cantidad', 'precio_unitario', 'monto_descuento', 'monto_iva')
    def _compute_monto_sin_iva(self):
        for line in self:
            line.monto_sin_iva = (
                line.cantidad * line.precio_unitario - line.monto_descuento - line.monto_iva)

    @api.model_create_multi
    def create(self, vals_list):
        """Si se agrega una línea nueva a mano (ej. dividiendo una línea existente)
        y el encabezado ya tiene cuenta_contable_id, la línea nueva la hereda por
        defecto - sin pisar un account_id que el propio vals ya traiga explícito.
        El caso masivo (crear todas las líneas al importar el documento) no se ve
        afectado: en ese momento cuenta_contable_id todavía no está puesto."""
        for vals in vals_list:
            if not vals.get('account_id') and vals.get('document_id'):
                document = self.env['construtec.sat.document'].browse(vals['document_id'])
                if document.cuenta_contable_id:
                    vals['account_id'] = document.cuenta_contable_id.id
        return super().create(vals_list)
