# CLAUDE.md

`construtec_fleet_enterprise_19`: **solo Enterprise** (2026-12-02, Flota fase 1). Agrega al vehículo de Flota (`fleet.vehicle`) lo que
Community necesita para costear tickets. `depends: fleet, account`.

Propuesta completa: `documentos/PROPUESTA_VEHICULOS_Y_COSTEO_DE_TICKETS_2026-12-02.md` (repo Community).

## Campos
- `cargo_km` (monetario, con `tracking`): **cargo por kilómetro recorrido**, un solo monto que ya incluye todo (combustible, manejo,
  desgaste y una cierta depreciación; la depreciación contable es otra cosa). **Solo Finanzas** lo escribe: `write()`/`create()` exigen
  `account.group_account_manager` (el sudo y los superusuarios pasan). `cargo_km_fecha` se llena sola con la fecha del último cambio.
- `parqueo_lat` / `parqueo_lng` (`digits=(10,7)`) + `parqueo_mapa` (link OpenStreetMap calculado): ubicación GPS del parqueo. Se
  capturan las dos o ninguna; fuera de rango se rechaza.
- `odometro_inicial`: lectura con la que el vehículo entra al sistema; Community la usa de base para estimar el odómetro por GPS.
- Pestaña **Costo y parqueo** en el formulario, columna "Cargo por km" en la lista y filtros "Sin cargo por km" / "Sin ubicación de parqueo".

## Cómo se usa desde Community
Community **jala** estos vehículos (tarea `vehiculos`, `construtec_fleet_19`) con las credenciales `payment_order_sync_*`; el campo
`fleet.vehicle` no empuja nada. Enterprise manda: allá se editan los cuatro campos y en Community son de solo lectura. El tipo de
vehículo (catálogo de dimensionamiento) **no existe aquí** y nunca viaja a Enterprise.

## Fase 2 (19.0.2.0.0): recibe las lecturas de odómetro y guarda los links hacia Community
- `fleet.vehicle.odometer`: `community_ref` (único), `origin_base_url`, `community_url` ("Ver en Community"), `origen` (manual / técnico / estimado) y `detalle`;
  `sync_from_community(vals)` hace upsert por `community_ref` (resuelve el vehículo por su id de Enterprise).
- `fleet.vehicle`: `community_vehicle_ref`, `community_base_url`, `community_url`; `construtec_set_community_link(enlaces)` lo llama Community para dejar el link de regreso
  (solo guarda el enlace, no toca datos).

## Pendiente (fases siguientes)
El costo de vehículo por ticket (fase 4).

## Verificado (2026-12-02, `flota_enterprise`, copia local)
Crear con cargo → fecha automática y mapa; latitud fuera de rango, una sola coordenada y cargo negativo se rechazan; un usuario de
Flota sin Contabilidad no puede cambiar el cargo pero sí el parqueo; la lista y el formulario cargan.

- **Tickets en las lecturas (2026-12-07, v19.0.2.1.0):** `construtec.fleet.odometer` recibe `tickets` (texto con los tickets de la asignación en Community) y lo guarda en `tickets_texto`, visible en Flota > Odómetro (lista y formulario).

- **Mapa del parqueo (2026-12-07, v19.0.2.2.0):** la pestaña "Costo y parqueo" tiene un mapa editable (clic, arrastrar el pin o "Mi ubicación") que escribe `parqueo_lat`/`parqueo_lng`; Community lo ve en solo lectura. Usa el widget `construtec_geo_map` de `construtec_analytic_geo_19` (nueva dependencia).

- **Tickets como relación (2026-12-07, v19.0.2.3.0):** la lectura guarda `tickets_numeros` y calcula `ticket_mirror_ids` (Many2many a los espejos de ticket de `construtec_ticket_billing_19`, ahora dependencia) mostrados como etiquetas en Flota > Odómetro. Solo enlaza los tickets que ya llegaron a Enterprise; el texto `tickets_texto` se conserva.
- **Many2one por llegada (2026-12-07):** `ticket_numero` y `ticket_mirror_id` (espejo del ticket de la llegada); las lecturas del turno completo solo llevan `ticket_mirror_ids`.
