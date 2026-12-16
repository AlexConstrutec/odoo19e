# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Enlaces para abrir una coordenada en las aplicaciones de mapas del teléfono (sin API key)."""
from urllib.parse import quote


def maps_links(lat, lng, label=None):
    """Devuelve {'google', 'waze', 'apple', 'geo'} o {} si no hay coordenada.

    - google/waze: enlaces https universales; en el teléfono abren la app si está instalada.
    - apple: Apple Maps (solo tiene sentido en iPhone/iPad/Mac).
    - geo: esquema `geo:` de Android; abre la app de mapas que el usuario tenga por defecto.
    """
    if not (lat or lng):
        return {}
    pos = "%s,%s" % (lat, lng)
    name = quote(label or "Ubicación")
    return {
        "google": "https://www.google.com/maps/search/?api=1&query=%s" % pos,
        "waze": "https://waze.com/ul?ll=%s&navigate=yes&zoom=17" % pos,
        "apple": "https://maps.apple.com/?ll=%s&q=%s" % (pos, name),
        "geo": "geo:%s?q=%s(%s)" % (pos, pos, name),
    }
