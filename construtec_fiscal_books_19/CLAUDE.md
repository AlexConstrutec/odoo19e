# construtec_fiscal_books_19

Libro de Compras y Libro de Ventas del IVA (Guatemala), Excel y PDF. Menú Contabilidad → Reportes → **Informes formales**.
Reescribe los libros de `Odoo16/account_report_financial` (que dependían de campos `txt_total_*` de un módulo que nunca se entregó).

## Base legal (copias no oficiales; reformas posteriores a 2014 sin verificar)
Reglamento de la Ley del IVA (AG 5-2013): art. 37 habilitación, art. 38 datos y resumen del libro de compras, art. 39 ventas.
Ley del IVA art. 37 (al día, dos meses), art. 18 y 20 (crédito fiscal). Código Tributario art. 94 num. 4 y 5.

## Cómo calcula (`models/fiscal_book.py`)
- **IVA, impuestos específicos (IDP, turismo…) y total: del encabezado del DTE.** Las líneas solo reparten la base entre
  bienes/servicios y gravado/exento. No usar `line.monto_iva`/`monto_sin_iva` como cifra final: en documentos importados antes de
  la corrección del lector, el IVA de las líneas de combustible incluye el IDP. No usar tampoco la factura: muchas de combustible
  no registran el IDP.
- **Compras:** facturas de proveedor contabilizadas, por **fecha contable**; la fecha mostrada es la del DTE en hora de Guatemala
  (`invoice_date` puede venir un día adelante porque la conversión usa la fecha UTC).
- **Ventas:** todos los DTE emitidos (menos FESP y CIVA) por fecha de emisión en hora de Guatemala, **estén o no contabilizados**,
  más facturas de venta sin Documento SAT. Anulados salen en cero.
- Los avisos de «Revisar antes» no bloquean la generación.
- El modal pide Del/Al (mismo año), como en Odoo 16; sin selector de modo (pedido del usuario). «Con encabezado y folio»
  decide si se imprime el encabezado y se registra el folio; con cualquier búsqueda sale un listado sin folio ni registro.
- La paginación (`ROWS_PER_PAGE`) es del cálculo, así Excel y PDF llevan los mismos folios.
- `construtec.fiscal.book.issue` guarda cada libro oficial: reimprimir un período reutiliza su folio; uno nuevo toma el siguiente.
- `account.move.construtec_vinculo_venta` separa el resumen de compras (locales / exportación / exentas); por defecto locales.

## Pendiente
Consolidado diario de ventas (art. 39), y tipo de cambio de documentos en USD que no lo tengan en la factura.

## Verificación
Comparar contra SQL sobre `construtec_sat_document`: IVA y total por mes deben coincidir. Verificado ene–sep 2026 en copia local.
El PDF necesita un servidor HTTP arriba (`report.url`); sin él tarda minutos.
