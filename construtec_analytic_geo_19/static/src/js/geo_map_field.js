/** @odoo-module **/
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { isAndroid, isIOS, mapsLinks, openLink } from "./maps_links";
import { Component, onMounted, onWillStart, onWillUnmount, useEffect, useRef, useState } from "@odoo/owl";

const LEAFLET_CSS = "/construtec_analytic_geo_19/static/src/lib/leaflet/leaflet.css";
const LEAFLET_JS = "/construtec_analytic_geo_19/static/src/lib/leaflet/leaflet.js";
let leafletPromise = null;

export function ensureLeaflet() {
    if (window.L) {
        return Promise.resolve();
    }
    if (!leafletPromise) {
        leafletPromise = new Promise((resolve, reject) => {
            const link = document.createElement("link");
            link.rel = "stylesheet";
            link.href = LEAFLET_CSS;
            document.head.appendChild(link);
            const script = document.createElement("script");
            script.src = LEAFLET_JS;
            script.onload = () => resolve();
            script.onerror = reject;
            document.head.appendChild(script);
        });
    }
    return leafletPromise;
}

// Centro por defecto: Guatemala.
const DEFAULT_CENTER = [15.4, -90.4];

export class GeoMapField extends Component {
    static template = "construtec_analytic_geo_19.GeoMapField";
    static components = { Dropdown, DropdownItem };
    static props = {
        ...standardFieldProps,
        latField: { type: String, optional: true },
        lngField: { type: String, optional: true },
    };

    setup() {
        this.mapRef = useRef("map");
        this.map = null;
        this.marker = null;
        this.state = useState({ satelite: false, full: false });
        this.onKeydown = (ev) => {
            if (ev.key === "Escape" && this.state.full) {
                this.toggleFull();
            }
        };
        onWillStart(() => ensureLeaflet());
        onMounted(() => {
            this.initMap();
            document.addEventListener("keydown", this.onKeydown);
        });
        onWillUnmount(() => {
            document.removeEventListener("keydown", this.onKeydown);
            if (this.map) {
                this.map.remove();
                this.map = null;
            }
        });
        useEffect(
            () => this.syncMarker(),
            () => [this.lat, this.lng]
        );
    }

    // Por defecto lee/escribe geo_latitude y geo_longitude (cuentas analíticas); otros modelos indican sus campos con
    // options="{'lat_field': 'parqueo_lat', 'lng_field': 'parqueo_lng'}" (por ejemplo el parqueo de un vehículo).
    get latField() {
        return this.props.latField || "geo_latitude";
    }
    get lngField() {
        return this.props.lngField || "geo_longitude";
    }
    get lat() {
        return this.props.record.data[this.latField] || 0;
    }
    get lng() {
        return this.props.record.data[this.lngField] || 0;
    }
    get hasPoint() {
        return Boolean(this.lat || this.lng);
    }

    initMap() {
        const L = window.L;
        this.map = L.map(this.mapRef.el).setView(
            this.hasPoint ? [this.lat, this.lng] : DEFAULT_CENTER,
            this.hasPoint ? 15 : 7
        );
        // Sin API key: calles (OpenStreetMap) y satélite (Esri World Imagery), con selector.
        const calles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
            maxZoom: 19,
            attribution: "&copy; OpenStreetMap",
        });
        const satelite = L.tileLayer(
            "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
            { maxZoom: 19, attribution: "Imágenes &copy; Esri, Maxar, Earthstar Geographics" }
        );
        calles.addTo(this.map);
        this.layers = { calles, satelite };
        this.state.satelite = false;
        if (!this.props.readonly) {
            this.map.on("click", (ev) => this.setPoint(ev.latlng.lat, ev.latlng.lng));
        }
        this.syncMarker();
        // El contenedor puede montarse oculto: recalcular el tamaño.
        setTimeout(() => this.map && this.map.invalidateSize(), 200);
    }

    syncMarker() {
        if (!this.map) {
            return;
        }
        const L = window.L;
        if (!this.hasPoint) {
            if (this.marker) {
                this.marker.remove();
                this.marker = null;
            }
            return;
        }
        const pos = [this.lat, this.lng];
        if (!this.marker) {
            this.marker = L.marker(pos, { draggable: !this.props.readonly }).addTo(this.map);
            this.marker.on("dragend", () => {
                const p = this.marker.getLatLng();
                this.setPoint(p.lat, p.lng);
            });
            this.map.setView(pos, Math.max(this.map.getZoom(), 15));
        } else {
            this.marker.setLatLng(pos);
        }
    }

    setPoint(lat, lng) {
        this.props.record.update({
            [this.latField]: Number(lat.toFixed(7)),
            [this.lngField]: Number(lng.toFixed(7)),
        });
    }

    toggleFull() {
        this.state.full = !this.state.full;
        setTimeout(() => this.map && this.map.invalidateSize(), 50);
    }

    setSatelite(on) {
        if (!this.map) {
            return;
        }
        this.state.satelite = on;
        const { calles, satelite } = this.layers;
        if (on) {
            this.map.removeLayer(calles);
            satelite.addTo(this.map);
        } else {
            this.map.removeLayer(satelite);
            calles.addTo(this.map);
        }
    }

    get esAndroid() {
        return isAndroid();
    }

    get esIOS() {
        return isIOS();
    }

    // «Abrir en mapas»: Google Maps, Waze y, en el teléfono, la app de mapas del usuario.
    openMaps(kind) {
        const label = this.props.record.data.display_name || this.props.record.data.name || "";
        openLink(mapsLinks(this.lat, this.lng, label)[kind]);
    }

    openStreetView() {
        // URL oficial de Google Maps (no requiere key): abre Street View en esa coordenada.
        window.open(
            `https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${this.lat},${this.lng}`,
            "_blank",
            "noopener"
        );
    }

    useMyLocation() {
        if (!navigator.geolocation) {
            return;
        }
        navigator.geolocation.getCurrentPosition((pos) => {
            this.setPoint(pos.coords.latitude, pos.coords.longitude);
            if (this.map) {
                this.map.setView([pos.coords.latitude, pos.coords.longitude], 16);
            }
        });
    }
}

registry.category("fields").add("construtec_geo_map", {
    component: GeoMapField,
    supportedTypes: ["char"],
    extractProps: ({ options }) => ({
        latField: options.lat_field,
        lngField: options.lng_field,
    }),
});
