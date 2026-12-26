(async () => {
    const user = await guard();
    paintIdentity(user);

    const select = (selector) => document.querySelector(selector);
    const unitsInput = select("#deploy-units");
    const radiusInput = select("#deploy-radius");
    const shiftInput = select("#deploy-shift");
    const deployStatus = select("#deploy-status");
    const deployCards = select("#deploy-cards");
    const deployBody = select("#deploy-table tbody");
    const mapHost = select("#analysis-map");
    const mapStatus = select("#analysis-map-status");
    const scanBody = select("#scan-table tbody");
    const scanMeta = select("#scan-meta");
    const scanError = select("#scan-error");
    const scanButton = select("#scan-run");

    const bounds = [[-87.96, 41.64], [-87.51, 42.04]];
    const firstTileZoom = 11;
    const lastTileZoom = 15;
    const shiftCount = 24;
    const shiftDuration = 8 * 60 * 60 * 1000;
    const debounceDelay = 300;
    const significanceLevel = 0.05;
    const collection = (features = []) => ({ type: "FeatureCollection", features });
    const timeLabel = (time) => time.replace("T", " ");
    let map;
    let mapReady = false;
    let grid = new Map();
    let deployment;
    let selectedCluster;
    let request = 0;
    let timer;

    function drawCoverage() {
        if (!mapReady || !deployment) return;
        const { methods, radius_m: radius } = deployment;
        const features = methods.greedy.units.map(({ lon, lat }) => {
            const coordinates = [lon, lat];
            const center = maplibregl.MercatorCoordinate.fromLngLat(coordinates);
            const east = new maplibregl.MercatorCoordinate(
                center.x + center.meterInMercatorCoordinateUnits(), center.y, center.z
            );
            const origin = map.project(coordinates);
            const offset = map.project(east.toLngLat());
            const pixelsPerMeter = Math.hypot(offset.x - origin.x, offset.y - origin.y);
            return {
                type: "Feature", geometry: { type: "Point", coordinates },
                properties: { radius_px: radius * pixelsPerMeter }
            };
        });
        map.getSource("deploy-cover").setData(collection(features));
    }

    function drawDeployment() {
        if (!mapReady) return;
        const units = deployment?.methods.greedy.units ?? [];
        const points = units.map(({ lon, lat, cell }) => ({
            type: "Feature", geometry: { type: "Point", coordinates: [lon, lat] },
            properties: { cell }
        }));
        map.getSource("deploy-points").setData(collection(points));
        if (!points.length) {
            map.getSource("deploy-cover").setData(collection());
            return;
        }
        if (!selectedCluster) {
            const extent = new maplibregl.LngLatBounds();
            points.forEach(({ geometry }) => extent.extend(geometry.coordinates));
            map.fitBounds(extent, { padding: 24, maxZoom: lastTileZoom, animate: false });
        }
        drawCoverage();
    }

    function drawCluster() {
        if (!mapReady) return;
        const features = (selectedCluster?.cells ?? []).map((cell) => grid.get(cell)).filter(Boolean);
        map.getSource("highlight").setData(collection(features));
        if (!selectedCluster || !features.length) return;
        const extent = new maplibregl.LngLatBounds();
        for (const feature of features) {
            for (const rings of (feature.geometry.type === "Polygon"
                ? [feature.geometry.coordinates] : feature.geometry.coordinates)) {
                for (const ring of rings) {
                    for (const coordinate of ring) extent.extend(coordinate);
                }
            }
        }
        map.fitBounds(extent, { padding: 36, maxZoom: lastTileZoom, animate: false });
    }

    function initMap() {
        map = new maplibregl.Map({
            container: mapHost, bounds, fitBoundsOptions: { padding: 18 },
            minZoom: firstTileZoom - 1.5, maxZoom: lastTileZoom, maxPitch: 0,
            attributionControl: { compact: true },
            style: {
                version: 8,
                sources: {
                    satellite: {
                        type: "raster", tiles: [location.origin + "/tiles/sat/{z}/{x}/{y}.jpg"],
                        tileSize: 256, minzoom: firstTileZoom, maxzoom: lastTileZoom,
                        bounds: [...bounds[0], ...bounds[1]], attribution: "影像 © Esri"
                    },
                    "deploy-points": { type: "geojson", data: collection() },
                    "deploy-cover": { type: "geojson", data: collection() },
                    highlight: { type: "geojson", data: collection() }
                },
                layers: [
                    { id: "background", type: "background", paint: { "background-color": "#d8e2df" } },
                    { id: "satellite", type: "raster", source: "satellite" },
                    { id: "deploy-cover", type: "circle", source: "deploy-cover", paint: {
                        "circle-radius": ["get", "radius_px"], "circle-color": "#84e4bd",
                        "circle-opacity": 0.22, "circle-stroke-color": "#84e4bd", "circle-stroke-width": 1
                    } },
                    { id: "highlight", type: "fill", source: "highlight", paint: {
                        "fill-color": "#e55753", "fill-opacity": 0.55, "fill-outline-color": "#fff1ec"
                    } },
                    { id: "deploy-points", type: "circle", source: "deploy-points", paint: {
                        "circle-radius": 5, "circle-color": "#176354",
                        "circle-stroke-color": "#fff", "circle-stroke-width": 2
                    } }
                ]
            }
        });
        map.on("error", ({ error }) => {
            mapStatus.textContent = "地图加载失败：" + error.message;
        });
        map.once("load", () => {
            mapReady = true;
            drawDeployment();
            drawCluster();
        });
        map.on("zoom", drawCoverage);
    }

    function appendCell(row, text) {
        const cell = row.insertCell();
        cell.textContent = text;
        return cell;
    }

    function renderDeploy(data) {
        deployment = data;
        const { methods, improvement, covered_cells: counts } = data;
        const cards = [
            ["按排名", fmt(methods.rank.covered), "覆盖格数 " + counts.rank],
            ["贪心", fmt(methods.greedy.covered), "覆盖格数 " + counts.greedy],
            ["随机", fmt(methods.random.covered), "平均覆盖格数 " + fmt(counts.random)],
            ["贪心相对排名提升", fmt(improvement.greedy_vs_rank_pct) + "%", ""]
        ].map(([title, value, detail]) => {
            const card = document.createElement("div");
            const label = document.createElement("span");
            const number = document.createElement("strong");
            label.textContent = title;
            number.textContent = value;
            card.append(label, number);
            if (detail) {
                const caption = document.createElement("small");
                caption.textContent = detail;
                card.append(caption);
            }
            return card;
        });
        deployCards.replaceChildren(...cards);
        renderDeployRows(data);
        deployStatus.classList.remove("error");
        deployStatus.textContent = "班次 " + timeLabel(data.shift_start) + " · 卡片数值为覆盖预测量";
        drawDeployment();
    }

    function renderDeployRows({ methods, covered_cells: counts }) {
        deployBody.replaceChildren();
        methods.greedy.units.forEach((unit, index) => {
            const row = deployBody.insertRow();
            const properties = grid.get(unit.cell)?.properties;
            appendCell(row, index + 1);
            appendCell(row, unit.cell);
            appendCell(row, properties?.district || properties?.beat || "—");
            appendCell(row, fmt(unit.own_score));
            if (index === 0) {
                const total = appendCell(row, counts.greedy + "（全方案）");
                total.rowSpan = methods.greedy.units.length;
            }
        });
    }

    async function loadDeploy(sequence) {
        const params = new URLSearchParams({ units: unitsInput.value, radius: radiusInput.value });
        if (shiftInput.value) params.set("shift_start", shiftInput.value);
        let data;
        try {
            data = await api("/api/v1/deploy?" + params);
        } catch (error) {
            if (sequence !== request) return;
            deployment = undefined;
            deployCards.replaceChildren();
            deployBody.replaceChildren();
            deployStatus.classList.add("error");
            deployStatus.textContent = error.message;
            drawDeployment();
            return;
        }
        if (sequence === request) renderDeploy(data);
    }

    function queueDeploy() {
        const sequence = ++request;
        clearTimeout(timer);
        select("#deploy-units-out").value = unitsInput.value;
        deployStatus.classList.remove("error");
        deployStatus.textContent = "正在读取布防方案…";
        timer = setTimeout(() => loadDeploy(sequence), debounceDelay);
    }

    function renderScan(payload) {
        const items = [...payload.items].sort((a, b) => a.p_value - b.p_value || (b.rr ?? -Infinity) - (a.rr ?? -Infinity));
        const runAt = payload.run_at ? timeLabel(payload.run_at) : "—";
        scanMeta.textContent = "扫描时间 " + runAt + " · " + items.length + " 个簇";
        scanBody.replaceChildren();
        selectedCluster = undefined;
        drawCluster();
        items.forEach((item) => {
            const row = scanBody.insertRow();
            row.classList.toggle("significant", item.p_value < significanceLevel);
            const button = document.createElement("button");
            button.type = "button";
            button.className = "scan-locate";
            button.textContent = item.cluster_id;
            button.setAttribute("aria-label", "定位扫描簇 " + item.cluster_id);
            button.setAttribute("aria-pressed", "false");
            row.insertCell().append(button);
            appendCell(row, timeLabel(item.t_start) + " – " + timeLabel(item.t_end));
            appendCell(row, item.cells.length);
            appendCell(row, item.observed);
            appendCell(row, fmt(item.expected));
            appendCell(row, fmt(item.rr));
            appendCell(row, item.p_value);
            row.addEventListener("click", () => {
                scanBody.querySelector(".selected")?.classList.remove("selected");
                scanBody.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
                row.classList.add("selected");
                button.setAttribute("aria-pressed", "true");
                selectedCluster = item;
                drawCluster();
                mapHost.scrollIntoView({ block: "center" });
            });
        });
    }

    function showScanError(error) {
        scanError.textContent = error.message;
        scanError.hidden = false;
    }

    async function loadScan() {
        try {
            renderScan(await api("/api/v1/scan"));
        } catch (error) {
            scanMeta.textContent = "扫描结果读取失败";
            showScanError(error);
        } finally {
            scanButton.disabled = user.role !== "admin";
        }
    }

    scanButton.hidden = user.role !== "admin";
    if (user.role === "admin") {
        scanButton.addEventListener("click", async () => {
            scanButton.disabled = true;
            scanButton.textContent = "重算中…";
            scanError.hidden = true;
            try {
                const result = await api("/api/v1/scan", {});
                renderScan({ items: result.clusters });
                renderScan(await api("/api/v1/scan"));
            } catch (error) {
                showScanError(error);
            } finally {
                scanButton.disabled = false;
                scanButton.textContent = "重算（管理员）";
            }
        });
    }

    unitsInput.addEventListener("input", queueDeploy);
    radiusInput.addEventListener("change", queueDeploy);
    shiftInput.addEventListener("change", queueDeploy);

    try {
        initMap();
    } catch (error) {
        mapStatus.textContent = "地图无法加载：" + error.message;
    }
    api("/tiles/basemap.geojson").then(({ features }) => {
        grid = new Map(features.filter(({ properties }) => properties.kind === "grid")
            .map((feature) => [feature.properties.cell, feature]));
        if (deployment) renderDeployRows(deployment);
        drawCluster();
    }).catch((error) => {
        mapStatus.textContent = "格网读取失败：" + error.message;
    });
    api("/api/v1/meta").then(({ cutoff }) => {
        const start = Date.parse(cutoff + "Z");
        for (let index = 0; index < shiftCount; index += 1) {
            const time = new Date(start + index * shiftDuration).toISOString().slice(0, 19);
            shiftInput.add(new Option(timeLabel(time), time));
        }
    }).catch((error) => {
        select("#deploy-shift-status").textContent = "班次列表读取失败：" + error.message;
    });
    loadDeploy(++request);
    loadScan();
})();
