// ponytail: API_BASE hardcoded for single-host PoC deployment (web:8080 -> api:8000);
// add an env-driven config if this ever needs to run against multiple API hosts.
const API_BASE = "http://localhost:8000";
const PALEMBANG_CENTER = [-2.9761, 104.7754];

const MODE_COLORS = { LRT: "#2563eb", Angkot: "#16a34a", BRT: "#ea580c" };
const ROUTE_COLORS = ["#dc2626", "#7c3aed", "#0891b2"];

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}

const map = L.map("map").setView(PALEMBANG_CENTER, 12);
L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  attribution: "&copy; OpenStreetMap contributors",
  maxZoom: 19,
}).addTo(map);

let stopsById = {};
let originId = null;
let destinationId = null;
let routeLayers = [];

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
  if (targetField === "origin") {
    originId = result.stop_id;
  } else {
    destinationId = result.stop_id;
  }
  const stop = stopsById[result.stop_id];
  map.panTo([stop.lat, stop.lon]);
}

function clearRoutes() {
  routeLayers.forEach((layer) => map.removeLayer(layer));
  routeLayers = [];
  document.getElementById("results").innerHTML = "";
}

function drawRoute(path, color) {
  const latlngs = path.map((stopId) => {
    const stop = stopsById[stopId];
    return [stop.lat, stop.lon];
  });
  const polyline = L.polyline(latlngs, { color, weight: 4 }).addTo(map);
  routeLayers.push(polyline);
}

function renderResults(recommendations) {
  const container = document.getElementById("results");
  container.innerHTML = "";
  recommendations.forEach((rec, index) => {
    const card = document.createElement("div");
    card.className = "result-card";
    card.style.borderLeftColor = ROUTE_COLORS[index % ROUTE_COLORS.length];
    card.innerHTML = `
      <strong>Rute #${rec.ranking}</strong> (${escapeHtml(rec.mode_sequence.join(" → "))})<br>
      Waktu: ${rec.total_time.toFixed(1)} menit &middot;
      Biaya: Rp${rec.total_cost.toLocaleString("id-ID")} &middot;
      Transfer: ${rec.transfers}<br>
      Moda direkomendasikan: ${escapeHtml(rec.recommended_mode)} (${(rec.confidence * 100).toFixed(0)}%)
    `;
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

  body.recommendations.forEach((rec, index) => {
    drawRoute(rec.path, ROUTE_COLORS[index % ROUTE_COLORS.length]);
  });
  renderResults(body.recommendations);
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

loadStops();
