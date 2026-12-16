// Portal: muestra «Mi app de mapas» solo en Android y «Apple Maps» solo en iPhone/iPad/Mac.
// En PC quedan Google Maps y Waze (se abren en otra pestaña). Sin dependencias.
(function () {
    function init() {
        var ua = navigator.userAgent || "";
        var android = /android/i.test(ua);
        var ios = /iphone|ipad|ipod/i.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
        document.querySelectorAll(".o_maps_android").forEach(function (el) {
            if (android) { el.classList.remove("d-none"); }
        });
        document.querySelectorAll(".o_maps_ios").forEach(function (el) {
            if (ios) { el.classList.remove("d-none"); }
        });
    }
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
