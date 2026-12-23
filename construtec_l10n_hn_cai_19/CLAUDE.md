# construtec_l10n_hn_cai_19

Facturación con CAI (régimen de autoimpresor del SAR, Honduras). `depends: ["account"]`.

- `construtec.hn.cai`: CAI, diario, tipo (`01` factura, `06` nota de crédito), establecimiento, punto de emisión, rango, fecha límite.
- `account.journal.hn_use_cai` activa la numeración; solo aplica a compañías con país fiscal Honduras.
- El número fiscal (`000-001-01-00000001`, 16 dígitos) va en `account.move.hn_fiscal_number`, aparte del `name` de Odoo. Se asigna al publicar, con bloqueo de fila del CAI, y se conserva al volver a borrador.
- Un CAI con documentos no se edita; un documento numerado no se elimina (se cancela).
- Impresión: se conserva el formato estándar de Odoo (no se reemplaza la plantilla, a pedido del usuario); se hereda `account.report_invoice_document` para un cuadro CAI pequeño y `account.report_invoice` para imprimir original y copia. Verificar siempre el PDF con un servidor corriendo (sin él sale sin estilos y engaña).

## Pendiente / por validar

- El contador hondureño debe validar los datos obligatorios de la factura contra el Acuerdo 481-2017.
- Solo factura y nota de crédito. Sin nota de débito ni comprobante de retención.
- La autorización del 2026-12-18 cubre solo facturas (000-001-01, 1 a 50, límite 2027-12-18): no hay CAI de nota de crédito.

## Probar

Base desechable, `-i construtec_l10n_hn_cai_19`, y ejercitar con `odoo-bin shell` (con `PYTHONUTF8=1` si el script lleva acentos).
