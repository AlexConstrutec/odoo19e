/** @odoo-module **/
// Enlaces para abrir una coordenada en las apps de mapas (sin API key). Mismo criterio que tools/maps.py.
export function isAndroid() {
    return /android/i.test(navigator.userAgent);
}

export function isIOS() {
    return (
        /iphone|ipad|ipod/i.test(navigator.userAgent) ||
        (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)
    );
}

export function mapsLinks(lat, lng, label) {
    const pos = `${lat},${lng}`;
    const name = encodeURIComponent(label || "Ubicación");
    return {
        google: `https://www.google.com/maps/search/?api=1&query=${pos}`,
        waze: `https://waze.com/ul?ll=${pos}&navigate=yes&zoom=17`,
        apple: `https://maps.apple.com/?ll=${pos}&q=${name}`,
        geo: `geo:${pos}?q=${pos}(${name})`,
    };
}

// En el teléfono se abre en la misma ventana (así el sistema ofrece la app); en PC, en otra pestaña.
export function openLink(url) {
    if (url.startsWith("geo:")) {
        window.location.href = url;
    } else {
        window.open(url, "_blank", "noopener");
    }
}
