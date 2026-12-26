const PALETTE = ["#dee6e1", "#a9cbbb", "#73aa96", "#3f7d70", "#24564e"];
let syncing = false;

function style(collection) {
    return {
        version: 8,
        sources: { city: { type: "geojson", data: collection } },
        layers: [{
            id: "risk", type: "fill", source: "city",
            filter: ["==", ["get", "kind"], "grid"],
            paint: {
                "fill-color": ["step", ["get", "level"], PALETTE[0], 1, "#b3261e", 2, "#b26a00", 3, "#8a6d00"],
                "fill-outline-color": "#899e96",
                "fill-opacity": 0.82,
            },
        }],
    };
}

async function load(which) {
    const data = await api("/tiles/basemap.geojson?model=" + which);
    return data;
}

function bind(map, other) {
    map.on("move", () => {
        if (syncing) return;
        syncing = true;
        other.jumpTo({ center: map.getCenter(), zoom: map.getZoom(),
                       bearing: map.getBearing(), pitch: map.getPitch() });
        syncing = false;
    });
}

(async () => {
    const user = await guard();
    paintIdentity(user);
    const [base, model] = await Promise.all([load("baseline"), load("model")]);
    const opts = { bounds: [[-87.96, 41.64], [-87.51, 42.04]], fitBoundsOptions: { padding: 10 },
                   attributionControl: false, pitch: 0 };
    const a = new maplibregl.Map({ container: "map-a", style: style(base), ...opts });
    const b = new maplibregl.Map({ container: "map-b", style: style(model), ...opts });
    bind(a, b);
    bind(b, a);
    const models = await api("/api/v1/models");
    const staticModel = models.items.find((m) => m.family === "m0");
    const active = models.items.find((m) => m.active);
    const gain = active && staticModel && staticModel.pai10
        ? (100 * (active.pai10 / staticModel.pai10 - 1)).toFixed(2) : null;
    const flat = gain !== null && Math.abs(Number(gain)) < 0.5;
    document.querySelector("#readout").textContent =
        "PAI@10% " + fmt(staticModel && staticModel.pai10, 4) + " → " + fmt(active && active.pai10, 4) +
        (gain === null ? "" : "（" + (gain >= 0 ? "+" : "") + gain + "%）") +
        "　｜　左 = 静态+时段，右 = 上线模型（含近重复项）" +
        (flat ? "　｜　两图几乎重合：α≈0，近重复项未改变格子排序" : "");
    document.querySelector("#view-state").textContent =
        "两侧视角已同步 ｜ 上线版本 " + (models.active || "—");
})();
