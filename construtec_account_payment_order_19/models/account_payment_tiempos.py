"""Medición de tiempos al registrar pagos (solo escribe líneas en el log, no cambia ningún comportamiento).

Contexto (2026-12-09): en Enterprise el asistente «Pagar» de una factura se quedaba congelado y no se
sabía en qué paso se iba el tiempo. Cada línea ``TIEMPO-PAGO`` del log dice cuánto tardó un paso; con
varias líneas de un mismo pago se ve si pesa la creación, la contabilización o todo el asistente.

Buscar en el log:  grep TIEMPO-PAGO ~/logs/odoo.log
Se puede quitar sin riesgo: ningún otro código depende de este archivo.
"""
import logging
import time
from contextlib import contextmanager

from odoo import api, models

_logger = logging.getLogger(__name__)

# Debajo de este tiempo (segundos) no se escribe nada, para no llenar el log de pagos normales.
UMBRAL_SEGUNDOS = 0.5


@contextmanager
def _medir(env, paso, detalle=''):
    inicio = time.monotonic()
    try:
        yield
    finally:
        duracion = time.monotonic() - inicio
        if duracion >= UMBRAL_SEGUNDOS:
            _logger.warning('TIEMPO-PAGO %s: %.2f s (usuario %s) %s', paso, duracion, env.user.login, detalle)


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    @api.model_create_multi
    def create(self, vals_list):
        with _medir(self.env, 'crear pago', 'x%s' % len(vals_list)):
            return super().create(vals_list)

    def action_post(self):
        with _medir(self.env, 'contabilizar pago', 'ids=%s' % self.ids[:5]):
            return super().action_post()


class AccountPaymentRegister(models.TransientModel):
    _inherit = 'account.payment.register'

    @api.model_create_multi
    def create(self, vals_list):
        with _medir(self.env, 'preparar asistente Pagar'):
            return super().create(vals_list)

    def action_create_payments(self):
        with _medir(self.env, 'asistente Pagar completo', 'facturas=%s' % self.line_ids.move_id.ids[:5]):
            return super().action_create_payments()
