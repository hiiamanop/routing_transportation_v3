// ponytail: API_BASE hardcoded for single-host PoC deployment (web:8080 -> api:8000);
// add an env-driven config if this ever needs to run against multiple API hosts.
const API_BASE = "http://localhost:8000";
const PALEMBANG_CENTER = [-2.9761, 104.7754];

const MODE_COLORS = { LRT: "#2563eb", Angkot: "#16a34a", BRT: "#ea580c" };
const ROUTE_COLORS = ["#dc2626", "#7c3aed", "#0891b2"];
const ACTIVE_WEIGHT = 6;
const INACTIVE_WEIGHT = 2;
const INACTIVE_OPACITY = 0.35;

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}

const map = L.map("map", { zoomControl: false }).setView(PALEMBANG_CENTER, 12);
L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  attribution: "&copy; OpenStreetMap contributors",
  maxZoom: 19,
}).addTo(map);

let stopsById = {};
let originId = null;
let destinationId = null;
let routeLayers = [];
let lastRecommendations = [];

function markerColor(mode) {
  return MODE_COLORS[mode] || "#6b7280";
}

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
    const marker = L.circleMarker([stop.lat, stop.lon], {
      radius: 5,
      color: markerColor(stop.mode),
      fillColor: markerColor(stop.mode),
      fillOpacity: 0.8,
    }).addTo(map);
    marker.bindTooltip(`${stop.name} (${stop.mode})`);
    marker.on("click", () => selectStop(stop.stop_id));
  });
}

function selectStop(stopId) {
  if (!originId || (originId && destinationId)) {
    originId = stopId;
    destinationId = null;
    document.getElementById("origin-input").value = stopsById[stopId].name;
    document.getElementById("destination-input").value = "";
  } else {
    destinationId = stopId;
    document.getElementById("destination-input").value = stopsById[stopId].name;
  }
}

function swapOriginDestination() {
  const originInput = document.getElementById("origin-input");
  const destinationInput = document.getElementById("destination-input");
  [originId, destinationId] = [destinationId, originId];
  [originInput.value, destinationInput.value] = [destinationInput.value, originInput.value];
}

function resetTrip() {
  originId = null;
  destinationId = null;
  document.getElementById("origin-input").value = "";
  document.getElementById("destination-input").value = "";
  clearMessage();
  clearRoutes();
}

async function geocode(query, targetField) {
  clearMessage();
  const response = await fetch(`${API_BASE}/geocode?q=${encodeURIComponent(query)}`);
  if (!response.ok) {
    showMessage("Layanan pencarian tempat sedang bermasalah, coba klik langsung di peta.");
    return;
  }
  const result = await response.json();
  if (!result.stop_id) {
    showMessage("Tempat tidak ditemukan, coba klik langsung di peta.");
    return;
  }
  const stop = stopsById[result.stop_id];
  if (targetField === "origin") {
    originId = result.stop_id;
    document.getElementById("origin-input").value = stop.name;
  } else {
    destinationId = result.stop_id;
    document.getElementById("destination-input").value = stop.name;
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

function drawRoute(path, color, isActive) {
  const latlngs = path.map((stopId) => {
    const stop = stopsById[stopId];
    return [stop.lat, stop.lon];
  });
  const polyline = L.polyline(latlngs, {
    color,
    weight: isActive ? ACTIVE_WEIGHT : INACTIVE_WEIGHT,
    opacity: isActive ? 1 : INACTIVE_OPACITY,
  }).addTo(map);
  routeLayers.push(polyline);
  return polyline;
}

function dedupModeSequence(modeSequence) {
  const chips = [];
  modeSequence.forEach((mode) => {
    if (chips[chips.length - 1] !== mode) chips.push(mode);
  });
  return chips;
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
  routeLayers.forEach((layer, i) => {
    layer.setStyle({
      weight: i === index ? ACTIVE_WEIGHT : INACTIVE_WEIGHT,
      opacity: i === index ? 1 : INACTIVE_OPACITY,
    });
  });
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
    const chips = dedupModeSequence(rec.mode_sequence)
      .map((mode) => `<span class="bg-white/40 px-3 py-1 rounded-full text-[11px] font-bold border border-white/60">${escapeHtml(mode)}</span>`)
      .join('<span class="material-symbols-outlined text-xs text-outline">chevron_right</span>');
    card.innerHTML = `
      <div class="flex justify-between items-start mb-4">
        <div>
          ${index === 0 ? '<span class="bg-secondary text-on-primary px-2 py-1 rounded-sm text-[10px] font-bold tracking-tight mr-2">REKOMENDASI</span>' : ""}
          <h3 class="text-lg font-semibold text-on-surface mt-1">${rec.total_time.toFixed(1)} menit</h3>
        </div>
      </div>
      <div class="flex items-center gap-3 flex-wrap">${chips}</div>
      <p class="mt-4 text-sm text-on-surface-variant">
        Moda direkomendasikan: <strong>${escapeHtml(rec.recommended_mode)}</strong> (${(rec.confidence * 100).toFixed(0)}%)
      </p>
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

  const url = `${API_BASE}/recommendations?origin=${encodeURIComponent(originId)}&destination=${encodeURIComponent(destinationId)}&k=3`;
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
  body.recommendations.forEach((rec, index) => {
    drawRoute(rec.path, ROUTE_COLORS[index % ROUTE_COLORS.length], index === 0);
  });
  renderResults(body.recommendations);
  renderStatCard(body.recommendations[0]);
}

document.getElementById("origin-search").addEventListener("click", () => {
  const query = document.getElementById("origin-input").value.trim();
  if (query) geocode(query, "origin");
});
document.getElementById("destination-search").addEventListener("click", () => {
  const query = document.getElementById("destination-input").value.trim();
  if (query) geocode(query, "destination");
});
document.getElementById("search-route").addEventListener("click", searchRoute);
document.getElementById("swap-stops").addEventListener("click", swapOriginDestination);
document.getElementById("reset-trip").addEventListener("click", resetTrip);
document.getElementById("zoom-in").addEventListener("click", () => map.zoomIn());
document.getElementById("zoom-out").addEventListener("click", () => map.zoomOut());

loadStops();
