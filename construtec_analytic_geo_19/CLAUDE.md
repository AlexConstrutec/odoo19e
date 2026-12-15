# construtec_analytic_geo_19

Región y coordenada exacta (con mapa Leaflet/OpenStreetMap) en `account.analytic.account`, para dar la ubicación y la región de un ticket (base para ver la ruta). **Módulo compartido: copia EXACTA en Odoo19C, Odoo19E/odoo19e y odoo19e/odoo19enterprise** (`depends: account, construtec_account_payment_order_19`, presentes en ambas ediciones).

- `construtec.region` (nombre único, código): menú Contabilidad > Contabilidad analítica > Regiones. Se empareja **por nombre** entre bases, nunca por id (`_find_or_create_by_name`).
- Cuenta analítica: `region_id`, `geo_latitude`, `geo_longitude` (el pin se coloca con un clic/arrastre en el widget `construtec_geo_map`, sobre el campo auxiliar `geo_map`; botón "Mi ubicación"), `geo_write_date`, `geo_sync_state` (ok/pending/error), `geo_sync_error`. Leaflet va incluido en `static/src/lib/leaflet` (los tiles se piden a tile.openstreetmap.org: requiere internet).
- **Sync en ambos sentidos, gana la edición más reciente** (`geo_write_date`). Solo Community inicia (cron cada 15 min, `_cron_sync_geo`; en Enterprise no hace nada): 1) empuja las cuentas `pending`/`error` con `sync_geo_from_community()` (método RPC whitelisted de Enterprise; si Enterprise tiene una edición más nueva la devuelve y Community la adopta), 2) jala las ubicaciones de Enterprise y adopta las más recientes que la local. Estado por cuenta con reintento (`error` se reintenta en el siguiente ciclo). Pendiente: URL cruzada entre bases.
- Probado en `community_test_4_noviembre` y `enterprise_test_4_noviembre` por shell con RPC simulado (la sync real sigue apagada en las BD locales). El widget del mapa se probó solo si se indica abajo.

## Capas del mapa y Street View (2026-11-06, 19.0.1.1.0)
- El mapa tiene selector Calles (OpenStreetMap) / Satélite (Esri World Imagery) para ubicar la construcción exacta, **sin API key** (igual que el mapa del marcaje de asistencia, que usa Leaflet + OpenStreetMap). "Ver en Street View" abre Google Maps en otra pestaña (URL oficial sin key); solo para ver, Google no puede devolver el punto a Odoo sin API Key. Si algún día se quiere Street View incrustado y seleccionable, requiere una API Key de Google Maps.

## Corrección: el mapa no dejaba seleccionar (2026-11-06, 19.0.1.2.0)
- Bug real, visto en navegador: `geo_map` es un campo calculado y Odoo los marca solo lectura, así que el widget (`props.readonly`) no activaba el clic ni el arrastre. Arreglo: `readonly=False` en `geo_map`. Además se quitó el control de capas de Leaflet (su icono necesita `layers.png`, que no está en la copia de Leaflet) y se reemplazó por botones Calles/Satélite propios.
- Verificado en el navegador (copia `community_test_4_noviembre`, puerto 8069): clic coloca el pin y llena latitud/longitud, satélite funciona, guardar sin errores. El 404 de recurso en consola no viene de este módulo.

## Tarea de sincronización (2026-12-01, 19.0.1.3.0)
El cron `ir_cron_analytic_geo_sync` ahora llama a `construtec.sync.task._cron_run('geo')`: es la tarea «Sincronizar ubicación de cuentas analíticas» (nivel 3, `push`, depende de `cuentas_analiticas` y `cuentas_envio`), con estado visible, reintento con espera creciente y compuerta por dependencias. La lógica (`_cron_sync_geo`, empuja pendientes y jala las más recientes) no cambió. Solo Community; en Enterprise el módulo sigue como estaba (no tiene el marco de tareas).

## Mapa reutilizable por otros modelos (2026-12-07)
- El widget `construtec_geo_map` ya no está atado a `geo_latitude`/`geo_longitude`: acepta `options="{'lat_field': '...', 'lng_field': '...'}"` (por defecto, los de la cuenta analítica). Lo usa el parqueo de los vehículos de Flota
  (`parqueo_lat`/`parqueo_lng`). Editable: clic en el mapa, arrastrar el pin o "Mi ubicación"; solo lectura si el campo o el registro lo son. Cambio compatible con las vistas existentes.

## Áreas de regiones: la región se deduce de la coordenada (2026-12-15, 19.0.1.5.0)
- `construtec.region.area` (nombre único, región, `points` = JSON `[[lat,lng],...]`): polígonos dibujados en el mapa (widget `construtec_geo_polygon`: forma libre o rectángulo; los vértices se pegan a los de las áreas vecinas; las demás áreas salen en gris y las cuentas como puntos verdes). Menús: Contabilidad analítica > Áreas de regiones y Reclasificar cuentas por región.
- **Las áreas no pueden traslaparse** (`_check_no_overlap`, geometría pura en Python); compartir borde sí. Un punto del borde cae en una sola.
- **Maestro = Enterprise** (rol `procesador`); Community (`solicitante`) no crea/edita/borra áreas (error claro). La tarea `geo` jala primero las áreas (`_geo_pull_areas`: crea/actualiza por nombre, quita las que ya no existen allá, y reclasifica localmente); si Enterprise aún no tiene el módulo nuevo solo avisa en el log y sigue con las cuentas.
- Región de la cuenta: con coordenada **siempre se deduce del área** (create/write y `_geo_apply`); fuera de toda área queda **sin región**; sin coordenada conserva la que tenga. Cambio manual de `region_id` en una cuenta con coordenada: `UserError` (en la vista es de solo lectura). Si no hay ninguna área definida, nada de esto se activa (comportamiento anterior).
- «Reclasificar cuentas por región» (wizard solo Enterprise): vista previa (cuántas cambian, cuántas quedan sin región, cuántas sin coordenada, detalle) y «Reclasificar ahora»; marca `geo_write_date` para que Community adopte el cambio al jalar.
- Probado en `cotizador_video_demo` (shell + navegador, rol cambiado temporalmente a procesador y devuelto): traslape rechazado, borde compartido OK, detección, movimiento de coordenada, bloqueo manual, reclasificación, jale simulado de áreas; el rectángulo se dibuja y se guarda desde el navegador. **No probado**: arrastre/snap de vértices en la UI, sincronización real Community↔Enterprise, miles de cuentas.
- Despliegue: actualizar primero Enterprise (para que exista `construtec.region.area`), dibujar las áreas, reclasificar; luego Community.

## Pantalla completa en los mapas (2026-12-15, 19.0.1.5.1)
- Los widgets `construtec_geo_polygon` y `construtec_geo_map` tienen botón «Pantalla completa» / «Salir de pantalla completa» (también sale con Esc). Se hace con un contenedor `position:fixed`; el tamaño va en un `div` **envoltorio**: poner `t-att-style` sobre el propio div del mapa hace que Owl borre el `position:relative` que Leaflet le pone y el mapa tapa la barra de botones.
- Probado en el navegador (área nueva en `cotizador_video_demo`): entra, ocupa toda la ventana con la barra visible, sale con Esc y vuelve a 520 px. El mapa de punto (cuenta/vehículo) lleva el mismo cambio pero no lo abrí en el navegador.
