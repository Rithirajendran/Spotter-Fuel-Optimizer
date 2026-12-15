(function () {
    "use strict";

    const tileConfigEl = document.getElementById("map-tile-config");
    let tileConfig = {};
    if (tileConfigEl && tileConfigEl.textContent) {
        try {
            tileConfig = JSON.parse(tileConfigEl.textContent);
        } catch (err) {
            console.warn("Invalid map-tile-config JSON; falling back to default Esri World Street Map tiles.", err);
        }
    }

    const tileUrl =
        tileConfig.tile_url ||
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}";
    const tileAttribution =
        tileConfig.attribution ||
        "Tiles &copy; Esri &mdash; Sources: Esri, HERE, Garmin, USGS, Intermap, INCREMENT P, NRCan, Esri Japan, METI, Esri China (Hong Kong), NOSTRA, &copy; OpenStreetMap contributors, and the GIS User Community";
    const tileSubdomains =
        tileConfig.subdomains !== undefined ? tileConfig.subdomains : "";
    const tileMaxZoom = Number(tileConfig.max_zoom) || 19;

    const map = L.map("map").setView([39.5, -98.35], 4);
    const tileLayerOptions = {
        maxZoom: tileMaxZoom,
        attribution: tileAttribution,
    };
    if (tileUrl.includes("{s}") && tileSubdomains) {
        tileLayerOptions.subdomains = tileSubdomains;
    }
    L.tileLayer(tileUrl, tileLayerOptions).addTo(map);

    const routeLayerGroup = L.layerGroup().addTo(map);
    const markersLayerGroup = L.layerGroup().addTo(map);

    const form = document.getElementById("optimize-form");
    const originInput = document.getElementById("origin-input");
    const destInput = document.getElementById("destination-input");
    const corridorInput = document.getElementById("corridor-input");
    const optimizeBtn = document.getElementById("optimize-btn");
    const loadingBanner = document.getElementById("loading-banner");
    const errorBanner = document.getElementById("error-banner");
    const summarySection = document.getElementById("summary-section");
    const stopsList = document.getElementById("stops-list");
    const assumptionBox = document.getElementById("assumption-box");

    function getInputMode() {
        const checked = document.querySelector('input[name="inputMode"]:checked');
        return checked ? checked.value : "address";
    }

    function setInputMode(mode) {
        const target = document.querySelector(`input[name="inputMode"][value="${mode}"]`);
        if (target) {
            target.checked = true;
        }
        if (mode === "coordinates") {
            originInput.placeholder = "e.g., 32.7767, -96.7970";
            destInput.placeholder = "e.g., 29.7604, -95.3698";
        } else {
            originInput.placeholder = "e.g., Dallas, TX, USA";
            destInput.placeholder = "e.g., Houston, TX, USA";
        }
    }

    document.querySelectorAll('input[name="inputMode"]').forEach((radio) => {
        radio.addEventListener("change", (e) => setInputMode(e.target.value));
    });

    document.querySelectorAll(".preset-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
            const mode = btn.dataset.mode || "address";
            setInputMode(mode);
            originInput.value = btn.dataset.origin || "";
            destInput.value = btn.dataset.dest || "";
        });
    });

    function parseLocationInput(rawValue, mode, fieldLabel) {
        const trimmed = rawValue.trim();
        if (!trimmed) {
            throw new Error(`Please provide a ${fieldLabel}.`);
        }
        if (mode === "coordinates") {
            const parts = trimmed.split(",").map((s) => s.trim());
            if (parts.length !== 2) {
                throw new Error(
                    `${fieldLabel} must be formatted as 'latitude, longitude' (e.g. 32.7767, -96.7970).`
                );
            }
            const lat = Number(parts[0]);
            const lon = Number(parts[1]);
            if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
                throw new Error(`${fieldLabel} contains invalid numeric coordinates.`);
            }
            return { latitude: lat, longitude: lon };
        }
        return { address: trimmed };
    }

    function formatDuration(minutes) {
        const hrs = Math.floor(minutes / 60);
        const mins = Math.round(minutes % 60);
        return hrs > 0 ? `${hrs}h ${mins}m` : `${mins}m`;
    }

    function escapeHtml(text) {
        const div = document.createElement("div");
        div.textContent = String(text ?? "");
        return div.innerHTML;
    }

    function showError(message) {
        errorBanner.textContent = message;
        errorBanner.classList.remove("hidden");
    }

    function clearError() {
        errorBanner.textContent = "";
        errorBanner.classList.add("hidden");
    }

    function renderOptimizationResult(data) {
        routeLayerGroup.clearLayers();
        markersLayerGroup.clearLayers();
        stopsList.innerHTML = "";

        const route = data.route;
        const summary = data.fuel_summary;
        const stops = data.fuel_stops || [];

        // 1. Render driving route polyline
        const routeGeoJson = L.geoJSON(route.geometry, {
            style: {
                color: "#0f62fe",
                weight: 5,
                opacity: 0.85,
            },
        }).addTo(routeLayerGroup);

        // 2. Render Origin & Destination markers
        const originMarker = L.circleMarker([route.origin.latitude, route.origin.longitude], {
            radius: 9,
            color: "#ffffff",
            weight: 2,
            fillColor: "#2563eb",
            fillOpacity: 1,
        }).bindPopup(
            `<strong>Origin</strong><br>${escapeHtml(route.origin.label)}<br>State: ${escapeHtml(route.origin.state)}`
        );
        originMarker.addTo(markersLayerGroup);

        const destMarker = L.circleMarker(
            [route.destination.latitude, route.destination.longitude],
            {
                radius: 9,
                color: "#ffffff",
                weight: 2,
                fillColor: "#dc2626",
                fillOpacity: 1,
            }
        ).bindPopup(
            `<strong>Destination</strong><br>${escapeHtml(route.destination.label)}<br>State: ${escapeHtml(route.destination.state)}`
        );
        destMarker.addTo(markersLayerGroup);

        // 3. Render Fuel Stop markers and sidebar cards
        stops.forEach((stop) => {
            const isStart = stop.role === "starting_purchase";
            const fillColor = isStart ? "#0e7c47" : "#d97706";

            const marker = L.circleMarker([stop.latitude, stop.longitude], {
                radius: isStart ? 9 : 8,
                color: "#ffffff",
                weight: 2,
                fillColor: fillColor,
                fillOpacity: 0.95,
            });

            const popupHtml = `
                <div style="min-width:210px;font-size:12px;line-height:1.45;">
                    <strong>#${stop.stop_order} ${escapeHtml(stop.station_name)}</strong><br>
                    <span style="color:#475569;">${isStart ? "Starting Fuel Purchase" : "Intermediate Fuel Stop"}</span><br>
                    ${escapeHtml(stop.address)}, ${escapeHtml(stop.city)}, ${escapeHtml(stop.state)}<br>
                    <hr style="border:none;border-top:1px solid #e2e8f0;margin:6px 0;">
                    <strong>Price:</strong> $${stop.retail_price_usd.toFixed(4)} / gal<br>
                    <strong>Purchased:</strong> ${stop.gallons_purchased.toFixed(2)} gal<br>
                    <strong>Segment:</strong> ${stop.segment_distance_miles.toFixed(1)} mi ($${stop.segment_cost_usd.toFixed(2)})<br>
                    <strong>Route Mile:</strong> ${stop.route_progress_miles.toFixed(1)} mi<br>
                    <strong>Est. Route Offset:</strong> ${stop.estimated_distance_from_route_miles.toFixed(2)} mi
                </div>
            `;
            marker.bindPopup(popupHtml);
            marker.addTo(markersLayerGroup);

            const card = document.createElement("div");
            card.className = "stop-card";
            card.innerHTML = `
                <div class="stop-card-header">
                    <span class="stop-badge ${isStart ? "start" : ""}">
                        #${stop.stop_order} ${isStart ? "START FUEL" : "STOP"}
                    </span>
                    <span class="stop-price">$${stop.retail_price_usd.toFixed(3)}/gal</span>
                </div>
                <div class="stop-title">${escapeHtml(stop.station_name)}</div>
                <div class="stop-meta">
                    ${escapeHtml(stop.address)}, ${escapeHtml(stop.city)}, ${escapeHtml(stop.state)}<br>
                    OPIS #${stop.source_station_id} &middot; Mile ${stop.route_progress_miles.toFixed(1)}<br>
                    Buy <strong>${stop.gallons_purchased.toFixed(2)} gal</strong> for ${stop.segment_distance_miles.toFixed(1)} mi = <strong>$${stop.segment_cost_usd.toFixed(2)}</strong>
                </div>
            `;
            card.addEventListener("click", () => {
                map.setView([stop.latitude, stop.longitude], 10);
                marker.openPopup();
            });
            stopsList.appendChild(card);
        });

        // 4. Update KPI summary
        document.getElementById("kpi-distance").textContent = `${route.distance_miles.toFixed(1)} mi`;
        document.getElementById("kpi-duration").textContent = formatDuration(route.duration_minutes);
        document.getElementById("kpi-gallons").textContent = `${summary.total_gallons.toFixed(2)} gal`;
        document.getElementById("kpi-cost").textContent = `$${summary.total_fuel_cost_usd.toFixed(2)}`;
        document.getElementById("kpi-stops").textContent = String(summary.number_of_stops);
        document.getElementById("kpi-api-calls").textContent = `${data.metadata.routing_api_calls} (${data.metadata.cached ? "cached" : "live"})`;

        assumptionBox.textContent = data.optimization.starting_fuel_assumption;
        summarySection.classList.remove("hidden");

        // 5. Fit map bounds cleanly around route + markers
        const bounds = routeGeoJson.getBounds();
        if (bounds.isValid()) {
            map.fitBounds(bounds, { padding: [36, 36] });
        }
    }

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        clearError();

        const mode = getInputMode();
        let payload;
        try {
            const origin = parseLocationInput(originInput.value, mode, "origin");
            const destination = parseLocationInput(destInput.value, mode, "destination");
            const corridor = Number(corridorInput.value);
            payload = { origin, destination };
            if (Number.isFinite(corridor) && corridor >= 1) {
                payload.corridor_miles = corridor;
            }
        } catch (err) {
            showError(err.message);
            return;
        }

        optimizeBtn.disabled = true;
        loadingBanner.classList.remove("hidden");

        try {
            const response = await fetch("/api/v1/route/optimize/", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                },
                body: JSON.stringify(payload),
            });
            const body = await response.json();

            if (!response.ok || !body.success) {
                const msg =
                    (body && body.error && body.error.message) ||
                    "Failed to optimize route.";
                showError(msg);
                return;
            }

            renderOptimizationResult(body);
        } catch (err) {
            showError(`Network error communicating with API: ${err.message}`);
        } finally {
            optimizeBtn.disabled = false;
            loadingBanner.classList.add("hidden");
        }
    });
})();
