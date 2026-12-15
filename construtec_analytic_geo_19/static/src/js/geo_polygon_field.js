/** @odoo-module **/
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { Component, onMounted, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { ensureLeaflet } from "./geo_map_field";

const DEFAULT_CENTER = [15.4, -90.4];
const SNAP_PX = 14;
const COLOR_PROPIA = "#0d6efd";
const COLOR_OTRAS = "#6c757d";

/**
 * Dibuja un área (polígono) sobre el mapa y la guarda como JSON [[lat, lng], ...] en un campo Text.
 * - Polígono libre: un clic agrega un vértice; se arrastran para moverlos; clic derecho borra uno.
 * - Rectángulo: dos clics (esquinas opuestas).
 * - Los vértices se pegan a los vértices de las áreas vecinas (para que el borde coincida exacto y
 *   las áreas no se traslapen). Las demás áreas salen en gris y las cuentas como puntos.
 */
export class GeoPolygonField extends Component {
    static template = "construtec_analytic_geo_19.GeoPolygonField";
    static props = { ...standardFieldProps };

    setup() {
        this.orm = useService("orm");
        this.mapRef = useRef("map");
        this.map = null;
        this.state = useState({ satelite: false, modo: "poligono", esquina: false, vertices: 0, full: false });
        this.onKeydown = (ev) => {
            if (ev.key === "Escape" && this.state.full) {
                this.toggleFull();
            }
        };
        this.pts = [];
        this.otrosVertices = [];
        this.markers = [];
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
    }

    get editable() {
        return !this.props.readonly;
    }

    readPoints() {
        try {
            const data = JSON.parse(this.props.record.data[this.props.name] || "[]");
            return Array.isArray(data) ? data.map((p) => [Number(p[0]), Number(p[1])]) : [];
        } catch {
            return [];
        }
    }

    async initMap() {
        const L = window.L;
        this.map = L.map(this.mapRef.el).setView(DEFAULT_CENTER, 7);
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
        this.poly = L.polygon([], { color: COLOR_PROPIA, weight: 2, fillOpacity: 0.2 }).addTo(this.map);
        this.pts = this.readPoints();
        this.redraw();
        if (this.editable) {
            this.map.on("click", (ev) => this.onMapClick(ev.latlng));
        }
        setTimeout(() => this.map && this.map.invalidateSize(), 200);
        await this.loadContext();
        if (this.pts.length) {
            this.map.fitBounds(this.poly.getBounds().pad(0.3));
        } else if (this.contextBounds) {
            this.map.fitBounds(this.contextBounds.pad(0.1));
        }
    }

    async loadContext() {
        const L = window.L;
        const data = await this.orm.call("construtec.region.area", "geo_map_data", [], {
            exclude_id: this.props.record.resId || false,
        });
        if (!this.map) {
            return;
        }
        const group = [];
        for (const area of data.areas) {
            let pts;
            try {
                pts = JSON.parse(area.points || "[]");
            } catch {
                continue;
            }
            if (pts.length < 3) {
                continue;
            }
            const region = area.region_id ? area.region_id[1] : "";
            L.polygon(pts, { color: COLOR_OTRAS, weight: 1.5, fillOpacity: 0.12, interactive: true })
                .bindTooltip(`${area.name} (${region})`, { sticky: true })
                .addTo(this.map);
            this.otrosVertices.push(...pts);
            group.push(...pts);
        }
        for (const acc of data.accounts) {
            const pos = [acc.geo_latitude, acc.geo_longitude];
            L.circleMarker(pos, { radius: 3, color: "#198754", weight: 1, fillOpacity: 0.8, interactive: true })
                .bindTooltip(`${acc.name}${acc.region_id ? " - " + acc.region_id[1] : ""}`)
                .addTo(this.map);
            group.push(pos);
        }
        this.contextBounds = group.length ? L.latLngBounds(group) : null;
        if (!this.pts.length && this.contextBounds) {
            this.map.fitBounds(this.contextBounds.pad(0.1));
        }
    }

    // -------------------------------------------------------------------- dibujo
    snap(latlng) {
        let best = null;
        let bestDist = SNAP_PX;
        const cp = this.map.latLngToContainerPoint(latlng);
        const candidatos = [...this.otrosVertices, ...this.pts];
        for (const v of candidatos) {
            const d = cp.distanceTo(this.map.latLngToContainerPoint(v));
            if (d <= bestDist) {
                bestDist = d;
                best = v;
            }
        }
        return best ? [best[0], best[1]] : [latlng.lat, latlng.lng];
    }

    onMapClick(latlng) {
        const p = this.snap(latlng);
        if (this.state.modo === "rectangulo") {
            if (!this.state.esquina) {
                this.esquina = p;
                this.state.esquina = true;
                return;
            }
            const [a, b] = [this.esquina, p];
            this.state.esquina = false;
            this.pts = [
                [a[0], a[1]],
                [a[0], b[1]],
                [b[0], b[1]],
                [b[0], a[1]],
            ];
        } else {
            this.pts = [...this.pts, p];
        }
        this.commit();
    }

    commit() {
        this.redraw();
        this.props.record.update({
            [this.props.name]: this.pts.length ? JSON.stringify(this.pts.map((p) => [Number(p[0].toFixed(7)), Number(p[1].toFixed(7))])) : false,
        });
    }

    redraw() {
        const L = window.L;
        this.poly.setLatLngs(this.pts);
        this.state.vertices = this.pts.length;
        for (const m of this.markers) {
            m.remove();
        }
        this.markers = [];
        this.pts.forEach((p, i) => {
            const m = L.marker(p, {
                draggable: this.editable,
                icon: L.divIcon({
                    className: "",
                    html: `<div style="width:12px;height:12px;background:${COLOR_PROPIA};border:2px solid #fff;border-radius:2px;"></div>`,
                    iconSize: [12, 12],
                    iconAnchor: [6, 6],
                }),
            }).addTo(this.map);
            if (this.editable) {
                m.on("drag", () => {
                    const ll = m.getLatLng();
                    const tmp = this.pts.map((q) => q);
                    tmp[i] = [ll.lat, ll.lng];
                    this.poly.setLatLngs(tmp);
                });
                m.on("dragend", () => {
                    this.pts[i] = this.snap(m.getLatLng());
                    this.commit();
                });
                m.on("contextmenu", () => {
                    this.pts = this.pts.filter((_, j) => j !== i);
                    this.commit();
                });
            }
            this.markers.push(m);
        });
    }

    undo() {
        this.state.esquina = false;
        this.pts = this.pts.slice(0, -1);
        this.commit();
    }

    clear() {
        this.state.esquina = false;
        this.pts = [];
        this.commit();
    }

    toggleFull() {
        this.state.full = !this.state.full;
        // el contenedor cambia de tamaño: Leaflet necesita recalcularlo
        setTimeout(() => this.map && this.map.invalidateSize(), 50);
    }

    setModo(modo) {
        this.state.modo = modo;
        this.state.esquina = false;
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
}

registry.category("fields").add("construtec_geo_polygon", {
    component: GeoPolygonField,
    supportedTypes: ["text"],
});
