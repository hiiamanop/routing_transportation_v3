const API_BASE = "http://localhost:8000";
const PALEMBANG_CENTER = [-2.9761, 104.7754];

const MODE_COLORS = { LRT: "#2563eb", Angkot: "#16a34a", BRT: "#ea580c", Walking: "#6b7280" };
const MODE_ICONS = { LRT: "train", Angkot: "directions_bus", BRT: "directions_bus", Walking: "directions_walk" };
const ACTIVE_WEIGHT = 6;
const INACTIVE_WEIGHT = 2;
const INACTIVE_OPACITY = 0.35;
const MIN_QUERY_LENGTH = 3;
const SUGGEST_DEBOUNCE_MS = 400;
const WEIGHT_PRESETS = {
  tercepat: { w_time: 4.0, w_cost: 0.1, w_transfer: 0.2, w_comfort: 0, w_accessibility: 0 },
  termurah: { w_time: 0.1, w_cost: 3.0, w_transfer: 0.2, w_comfort: 0, w_accessibility: 0 },
  transfer_sedikit: { w_time: 0.5, w_cost: 0.3, w_transfer: 6.0, w_comfort: 0, w_accessibility: 0 },
  seimbang: { w_time: 1.5, w_cost: 0.5, w_transfer: 1.0, w_comfort: 0, w_accessibility: 0 },
  nyaman: { w_time: 0.8, w_cost: 0.3, w_transfer: 2.0, w_comfort: 0.4, w_accessibility: 0 },
  difabel: { w_time: 0.8, w_cost: 0.3, w_transfer: 2.0, w_comfort: 0, w_accessibility: 0.4 },
};

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}

function debounce(fn, delay) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delay);
  };
}

const map = L.map("map", { zoomControl: false }).setView(PALEMBANG_CENTER, 12);
L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  attribution: "&copy; OpenStreetMap contributors",
  maxZoom: 19,
}).addTo(map);

let stopsById = {};
let originId = null;
let destinationId = null;
let originPoint = null;
let destinationPoint = null;
let routeLayers = [];
let lastRecommendations = [];
let suggestionRequestId = { origin: 0, destination: 0 };
let activePreset = "seimbang";

function showMessage(text) {
  const el = document.getElementById("message");
  el.textContent = text;
  el.classList.remove("hidden");
}

function clearMessage() {
  document.getElementById("message").classList.add("hidden");
}

async function loadStops() {
  const response = await fetch(`${API_BASE}/stops`);
  const stops = await response.json();
  stops.forEach((stop) => {
    stopsById[stop.stop_id] = stop;
  });
}

function swapOriginDestination() {
  const originInput = document.getElementById("origin-input");
  const destinationInput = document.getElementById("destination-input");
  [originId, destinationId] = [destinationId, originId];
  [originPoint, destinationPoint] = [destinationPoint, originPoint];
  [originInput.value, destinationInput.value] = [destinationInput.value, originInput.value];
}

function resetTrip() {
  originId = null;
  destinationId = null;
  originPoint = null;
  destinationPoint = null;
  document.getElementById("origin-input").value = "";
  document.getElementById("destination-input").value = "";
  document.getElementById("origin-suggestions").classList.add("hidden");
  document.getElementById("destination-suggestions").classList.add("hidden");
  clearMessage();
  clearRoutes();
}

function setActivePreset(preset) {
  activePreset = preset;
  document.querySelectorAll(".preset-tab").forEach((tab) => {
    const isActive = tab.dataset.preset === preset;
    tab.classList.toggle("text-secondary", isActive);
    tab.classList.toggle("border-b-2", isActive);
    tab.classList.toggle("border-secondary", isActive);
    tab.classList.toggle("bg-white/20", isActive);
    tab.classList.toggle("text-on-surface-variant", !isActive);
  });
  if (originId && destinationId) {
    searchRoute();
  }
}

async function fetchSuggestions(query, targetField) {
  const dropdown = document.getElementById(`${targetField}-suggestions`);
  if (query.length < MIN_QUERY_LENGTH) {
    dropdown.classList.add("hidden");
    dropdown.innerHTML = "";
    ++suggestionRequestId[targetField];
    return;
  }
  const requestId = ++suggestionRequestId[targetField];
  let response;
  try {
    response = await fetch(`${API_BASE}/geocode/suggest?q=${encodeURIComponent(query)}`);
  } catch {
    if (requestId !== suggestionRequestId[targetField]) return;
    dropdown.classList.add("hidden");
    dropdown.innerHTML = "";
    return;
  }
  if (!response.ok) {
    // Transient debounce failure isn't worth interrupting typing with a
    // banner — close silently, distinct from a real empty-results response.
    if (requestId !== suggestionRequestId[targetField]) return;
    dropdown.classList.add("hidden");
    dropdown.innerHTML = "";
    return;
  }
  const results = await response.json();
  if (requestId !== suggestionRequestId[targetField]) return;
  renderSuggestions(results, targetField);
}

function renderSuggestions(results, targetField) {
  const dropdown = document.getElementById(`${targetField}-suggestions`);
  dropdown.innerHTML = "";
  if (results.length === 0) {
    dropdown.innerHTML = '<div class="suggestion-empty">Tidak ada saran, coba kata kunci lain.</div>';
    dropdown.classList.remove("hidden");
    return;
  }
  results.forEach((place) => {
    const item = document.createElement("div");
    item.className = "suggestion-item";
    item.textContent = place.display_name;
    item.addEventListener("click", () => selectSuggestion(place, targetField));
    dropdown.appendChild(item);
  });
  dropdown.classList.remove("hidden");
}

async function selectSuggestion(place, targetField) {
  clearMessage();
  const dropdown = document.getElementById(`${targetField}-suggestions`);
  dropdown.classList.add("hidden");
  dropdown.innerHTML = "";

  const response = await fetch(`${API_BASE}/geocode/resolve?lat=${place.lat}&lon=${place.lon}`);
  if (!response.ok) {
    showMessage("Layanan pencarian tempat sedang bermasalah, coba lagi.");
    return;
  }
  const result = await response.json();
  const stop = stopsById[result.stop_id];
  const input = document.getElementById(`${targetField}-input`);
  input.value = place.display_name;
  if (targetField === "origin") {
    originId = result.stop_id;
    originPoint = { lat: place.lat, lon: place.lon };
  } else {
    destinationId = result.stop_id;
    destinationPoint = { lat: place.lat, lon: place.lon };
  }
  map.panTo([stop.lat, stop.lon]);
}

function clearRoutes() {
  routeLayers.forEach((layer) => map.removeLayer(layer));
  routeLayers = [];
  document.getElementById("results").innerHTML = "";
  document.getElementById("stat-card").classList.add("hidden");
  lastRecommendations = [];
}

function drawLegPolyline(leg, isActive) {
  const latlngs =
    leg.geometry && leg.geometry.length > 0
      ? leg.geometry
      : [
          [leg.from_lat, leg.from_lon],
          [leg.to_lat, leg.to_lon],
        ];
  const color = MODE_COLORS[leg.mode] || "#6b7280";
  const polyline = L.polyline(latlngs, {
    color,
    weight: isActive ? ACTIVE_WEIGHT : INACTIVE_WEIGHT,
    opacity: isActive ? 1 : INACTIVE_OPACITY,
    dashArray: leg.mode === "Walking" ? "4 8" : null,
    lineCap: "round",
    lineJoin: "round",
  }).addTo(map);
  routeLayers.push(polyline);
}

function drawTransferIcon(lat, lon, mode) {
  const color = MODE_COLORS[mode] || "#6b7280";
  const icon = L.divIcon({
    className: "",
    html: `<div class="transfer-icon" style="background:${color}"><span class="material-symbols-outlined" style="font-size:14px;">${MODE_ICONS[mode] || "commute"}</span></div>`,
    iconSize: [24, 24],
    iconAnchor: [12, 12],
  });
  routeLayers.push(L.marker([lat, lon], { icon }).addTo(map));
}

function drawRoutePin(lat, lon, label, color) {
  const icon = L.divIcon({
    className: "",
    html: `<div class="route-pin" style="background:${color}"><span>${label}</span></div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 28],
  });
  routeLayers.push(L.marker([lat, lon], { icon }).addTo(map));
}

function drawRoute(rec, isActive) {
  rec.legs.forEach((leg) => drawLegPolyline(leg, isActive));
  if (!isActive) return;
  const firstLeg = rec.legs[0];
  const lastLeg = rec.legs[rec.legs.length - 1];
  drawRoutePin(firstLeg.from_lat, firstLeg.from_lon, "A", "#16a34a");
  drawRoutePin(lastLeg.to_lat, lastLeg.to_lon, "B", "#8B0000");
  for (let i = 1; i < rec.legs.length; i++) {
    drawTransferIcon(rec.legs[i].from_lat, rec.legs[i].from_lon, rec.legs[i].mode);
  }
}

function describeLeg(leg) {
  if (leg.mode === "Walking") {
    return `Jalan kaki ${leg.time_minutes.toFixed(0)} menit`;
  }
  return `${escapeHtml(leg.route)} (${leg.time_minutes.toFixed(0)} menit)`;
}

function renderStatCard(rec) {
  const statCard = document.getElementById("stat-card");
  statCard.innerHTML = `
    <div class="text-center">
      <p class="text-[10px] text-white/70 mb-1 uppercase tracking-wider">Waktu Total</p>
      <p class="text-xl leading-none">${rec.total_time.toFixed(1)}<span class="text-sm ml-1 opacity-80">menit</span></p>
    </div>
    <div class="w-px bg-white/20 self-stretch"></div>
    <div class="text-center">
      <p class="text-[10px] text-white/70 mb-1 uppercase tracking-wider">Biaya</p>
      <p class="text-xl leading-none">Rp${rec.total_cost.toLocaleString("id-ID")}</p>
    </div>
    <div class="w-px bg-white/20 self-stretch"></div>
    <div class="text-center">
      <p class="text-[10px] text-white/70 mb-1 uppercase tracking-wider">Transfer</p>
      <p class="text-xl leading-none">${rec.transfers}</p>
    </div>
  `;
  statCard.classList.remove("hidden");
}

function setActiveRoute(index) {
  routeLayers.forEach((layer) => map.removeLayer(layer));
  routeLayers = [];
  lastRecommendations.forEach((rec, i) => drawRoute(rec, i === index));
  document.querySelectorAll(".route-card").forEach((card, i) => {
    card.classList.toggle("route-card-active", i === index);
  });
  renderStatCard(lastRecommendations[index]);
}

function renderResults(recommendations) {
  const container = document.getElementById("results");
  container.innerHTML = "";
  recommendations.forEach((rec, index) => {
    const card = document.createElement("div");
    card.className =
      "route-card liquid-glass bg-white/20 p-5 rounded-xl border border-white/20 hover:bg-white/40 transition-all cursor-pointer" +
      (index === 0 ? " route-card-active" : "");
    const legRows = rec.legs
      .map(
        (leg) => `
          <div class="route-leg-row">
            <span class="material-symbols-outlined text-xs" style="color:${MODE_COLORS[leg.mode] || "#6b7280"}">${MODE_ICONS[leg.mode] || "commute"}</span>
            <span>${describeLeg(leg)}</span>
          </div>`
      )
      .join("");
    card.innerHTML = `
      <div class="flex justify-between items-start mb-4">
        <div>
          ${index === 0 ? '<span class="bg-secondary text-on-primary px-2 py-1 rounded-sm text-[10px] font-bold tracking-tight mr-2">REKOMENDASI</span>' : ""}
          <h3 class="text-lg font-semibold text-on-surface mt-1">${rec.total_time.toFixed(1)} menit</h3>
        </div>
      </div>
      <div class="flex flex-col gap-1">${legRows}</div>
      <p class="mt-4 text-sm text-on-surface-variant">
        Moda direkomendasikan: <strong>${escapeHtml(rec.recommended_mode)}</strong> (${(rec.confidence * 100).toFixed(0)}%)
      </p>
      <p class="mt-1 text-xs text-on-surface-variant/70">Berdasarkan model pilihan moda (bukan rekomendasi rute transit).</p>
    `;
    card.addEventListener("click", () => setActiveRoute(index));
    container.appendChild(card);
  });
}

async function searchRoute() {
  clearMessage();
  if (!originId || !destinationId) {
    showMessage("Pilih titik asal dan tujuan terlebih dahulu.");
    return;
  }
  clearRoutes();

  const weights = WEIGHT_PRESETS[activePreset];
  let url = `${API_BASE}/recommendations?origin=${encodeURIComponent(originId)}&destination=${encodeURIComponent(destinationId)}&k=3&w_time=${weights.w_time}&w_cost=${weights.w_cost}&w_transfer=${weights.w_transfer}&w_comfort=${weights.w_comfort}&w_accessibility=${weights.w_accessibility}`;
  if (originPoint) {
    url += `&origin_lat=${originPoint.lat}&origin_lon=${originPoint.lon}`;
  }
  if (destinationPoint) {
    url += `&destination_lat=${destinationPoint.lat}&destination_lon=${destinationPoint.lon}`;
  }
  const response = await fetch(url);
  if (!response.ok) {
    showMessage("Terjadi kesalahan saat mencari rute, coba lagi.");
    return;
  }
  const body = await response.json();

  if (body.status !== "success" || body.recommendations.length === 0) {
    showMessage("Tidak ada rute tersedia.");
    return;
  }

  lastRecommendations = body.recommendations;
  body.recommendations.forEach((rec, index) => drawRoute(rec, index === 0));
  renderResults(body.recommendations);
  renderStatCard(body.recommendations[0]);
}

const debouncedOriginSearch = debounce((value) => fetchSuggestions(value, "origin"), SUGGEST_DEBOUNCE_MS);
const debouncedDestinationSearch = debounce((value) => fetchSuggestions(value, "destination"), SUGGEST_DEBOUNCE_MS);

document.getElementById("origin-input").addEventListener("input", (e) => debouncedOriginSearch(e.target.value.trim()));
document.getElementById("destination-input").addEventListener("input", (e) => debouncedDestinationSearch(e.target.value.trim()));

document.addEventListener("click", (e) => {
  if (!e.target.closest("#origin-input") && !e.target.closest("#origin-suggestions")) {
    document.getElementById("origin-suggestions").classList.add("hidden");
  }
  if (!e.target.closest("#destination-input") && !e.target.closest("#destination-suggestions")) {
    document.getElementById("destination-suggestions").classList.add("hidden");
  }
});

document.getElementById("search-route").addEventListener("click", searchRoute);
document.getElementById("swap-stops").addEventListener("click", swapOriginDestination);
document.getElementById("reset-trip").addEventListener("click", resetTrip);
document.getElementById("zoom-in").addEventListener("click", () => map.zoomIn());
document.getElementById("zoom-out").addEventListener("click", () => map.zoomOut());
document.querySelectorAll(".preset-tab").forEach((tab) => {
  tab.addEventListener("click", () => setActivePreset(tab.dataset.preset));
});

loadStops();
