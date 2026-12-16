# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Enlaces para abrir una ubicación en las aplicaciones de mapas del teléfono (sin API key)."""
from urllib.parse import quote


def maps_links(lat, lng, label=None, query=None):
    """Devuelve {'google', 'waze', 'apple', 'geo', 'aprox'} o {} si no hay nada que abrir.

    - Con coordenada: abre ese punto exacto.
    - Sin coordenada pero con `query` (nombre del sitio): busca por texto (`aprox` = True), para que
      el botón siga disponible aunque nadie haya fijado el pin todavía.
    - google/waze: enlaces https universales; en el teléfono abren la app si está instalada.
    - apple: Apple Maps (solo tiene sentido en iPhone/iPad/Mac).
    - geo: esquema `geo:` de Android; abre la app de mapas que el usuario tenga por defecto.
    """
    name = quote(label or query or "Ubicación")
    if lat or lng:
        pos = "%s,%s" % (lat, lng)
        return {
            "google": "https://www.google.com/maps/search/?api=1&query=%s" % pos,
            "waze": "https://waze.com/ul?ll=%s&navigate=yes&zoom=17" % pos,
            "apple": "https://maps.apple.com/?ll=%s&q=%s" % (pos, name),
            "geo": "geo:%s?q=%s(%s)" % (pos, pos, name),
            "aprox": False,
        }
    if query and query.strip():
        q = quote(query.strip())
        return {
            "google": "https://www.google.com/maps/search/?api=1&query=%s" % q,
            "waze": "https://waze.com/ul?q=%s&navigate=yes" % q,
            "apple": "https://maps.apple.com/?q=%s" % q,
            "geo": "geo:0,0?q=%s" % q,
            "aprox": True,
        }
    return {}
