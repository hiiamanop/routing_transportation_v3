# GUI Restyle via Google Stitch ("Trans Musi") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restyle the existing route-search GUI (`web/`) to match the Stitch-generated "Route Planning" screen design (red/maroon glassmorphism, Tailwind CDN, sidebar layout, "Trans Musi" branding), with zero backend/API changes.

**Architecture:** Same 3-file static frontend (`web/index.html`, `web/style.css`, `web/app.js`), same nginx `web` Docker service, same 3 backend endpoints (`/stops`, `/geocode`, `/recommendations`). Only the markup, styling, and DOM-binding code change — this is a coordinated rewrite of all three files together (they share element IDs and CSS class contracts, so splitting them into separately-reviewed tasks would let a mismatch slip through).

**Tech Stack:** Tailwind CSS via CDN (`cdn.tailwindcss.com`, no build step), Google Fonts (Source Serif 4, Inter), Material Symbols Outlined icon font, Leaflet.js 1.9.4 (unchanged from before).

## Global Constraints

- Zero backend changes: no new endpoints, no new response fields. Every field used by the new UI must already exist on `Recommendation` (`ranking`, `path`, `mode_sequence`, `total_time`, `total_cost`, `transfers`, `recommended_mode`, `confidence`) or `Stop` (`stop_id`, `name`, `lat`, `lon`, `mode`).
- No fabricated data: do not invent walk-distance, CO2, or live-alert content that has no backing field.
- No new JS build tooling — Tailwind loads via its CDN `<script>` tag only.
- Sidebar nav items other than "Route Planning" (Live Map, Urban Insights, Saved Places) and the 3 non-"Fastest" filter tabs (Scenic, Eco-friendly, Accessible) must be visually present but inert (`pointer-events-none`/`disabled`, `title="Segera hadir"`) — not fake pages, not silently broken links.
- Spec reference: `docs/superpowers/specs/2026-07-24-gui-stitch-redesign-design.md`.
- Existing 64 backend tests must stay green (this plan touches no Python — a regression here would indicate an unrelated environment problem, not a change caused by this plan).

---

### Task 1: Rewrite `web/index.html`, `web/style.css`, `web/app.js`

**Files:**
- Modify: `web/index.html` (full replacement)
- Modify: `web/style.css` (full replacement)
- Modify: `web/app.js` (full replacement)

**Interfaces:**
- Consumes (unchanged from before): `GET /stops` → `[{stop_id, name, route, mode, lat, lon}]`; `GET /geocode?q=` → `{stop_id, name, distance_km}` or `{stop_id: null}`; `GET /recommendations?origin=&destination=&k=` → `{status, recommendations: [{ranking, path, mode_sequence, total_time, total_cost, transfers, recommended_mode, confidence, ...}]}`.
- Produces: a page at `web/index.html` with these element IDs, which `web/app.js` binds to — any implementer touching one file without the other must preserve this exact contract: `#map`, `#origin-input`, `#destination-input`, `#origin-search`, `#destination-search`, `#swap-stops`, `#search-route`, `#reset-trip`, `#zoom-in`, `#zoom-out`, `#message`, `#results`, `#stat-card`. CSS classes `web/app.js` applies programmatically that must exist in `web/style.css` or be valid Tailwind utilities: `.liquid-glass`, `.etched-input`, `.maroon-gradient`, `.route-card-active`, `.custom-scrollbar`.

No automated test for this task (static frontend restyle, no JS test framework — approved in the spec). Verification is manual/curl-based in Task 2.

- [ ] **Step 1: Write `web/index.html`**

```html
<!DOCTYPE html>
<html lang="id" class="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Trans Musi — Cari Rute</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
  <script src="https://cdn.tailwindcss.com?plugins=forms,container-queries"></script>
  <link href="https://fonts.googleapis.com/css2?family=Source+Serif+4:wght@600;700&family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
  <link href="https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:wght,FILL@100..700,0..1&display=swap" rel="stylesheet">
  <script id="tailwind-config">
    tailwind.config = {
      darkMode: "class",
      theme: {
        extend: {
          colors: {
            "on-primary": "#ffffff",
            "error": "#ba1a1a",
            "surface-container-lowest": "#ffffff",
            "secondary-fixed": "#ffdad4",
            "on-tertiary": "#ffffff",
            "primary": "#5d5f5f",
            "surface-container": "#f1edec",
            "on-surface": "#1c1b1b",
            "on-tertiary-fixed-variant": "#454747",
            "surface-dim": "#ddd9d9",
            "inverse-on-surface": "#f4f0ef",
            "surface": "#fcf8f8",
            "on-primary-container": "#747676",
            "tertiary-container": "#ffffff",
            "inverse-primary": "#c6c6c7",
            "surface-container-highest": "#e5e2e1",
            "secondary-container": "#ff5c47",
            "on-primary-fixed-variant": "#454747",
            "primary-fixed": "#e2e2e2",
            "on-surface-variant": "#444748",
            "on-secondary": "#ffffff",
            "on-error": "#ffffff",
            "error-container": "#ffdad6",
            "on-tertiary-fixed": "#1a1c1c",
            "surface-container-high": "#ebe7e7",
            "on-tertiary-container": "#747676",
            "on-error-container": "#93000a",
            "outline-variant": "#c4c7c8",
            "inverse-surface": "#313030",
            "on-secondary-fixed": "#410000",
            "surface-tint": "#5d5f5f",
            "outline": "#747878",
            "tertiary-fixed": "#e2e2e2",
            "on-background": "#1c1b1b",
            "surface-variant": "#e5e2e1",
            "on-secondary-container": "#610000",
            "background": "#fcf8f8",
            "surface-container-low": "#f6f3f2",
            "secondary": "#8B0000",
            "secondary-fixed-dim": "#ffb4a8",
            "primary-container": "#ffffff",
            "tertiary-fixed-dim": "#c6c6c7",
            "tertiary": "#5d5f5f",
            "on-secondary-fixed-variant": "#920703",
            "surface-bright": "#fcf8f8",
            "primary-fixed-dim": "#c6c6c7",
            "on-primary-fixed": "#1a1c1c"
          },
          borderRadius: {
            DEFAULT: "1rem",
            lg: "2rem",
            xl: "3rem",
            full: "9999px"
          },
          fontFamily: {
            "display-lg-mobile": ["\"Source Serif 4\""],
            "body-md": ["Inter"],
            "label-md": ["Inter"],
            "headline-sm": ["\"Source Serif 4\""],
            "headline-md": ["\"Source Serif 4\""],
            "body-lg": ["Inter"],
            "label-sm": ["Inter"],
            "display-lg": ["\"Source Serif 4\""]
          }
        }
      }
    };
  </script>
  <link rel="stylesheet" href="style.css" />
</head>
<body class="flex min-h-screen overflow-hidden bg-surface">
  <aside class="fixed left-0 top-0 flex flex-col h-full py-6 gap-8 bg-surface/60 backdrop-blur-[40px] border-r border-white/20 z-50 w-64">
    <div class="px-6">
      <h1 class="font-headline-md text-xl font-bold text-secondary">Trans Musi</h1>
      <p class="text-[11px] text-on-surface-variant uppercase tracking-widest">Cari Rute Palembang</p>
    </div>
    <nav class="flex-1 flex flex-col gap-1">
      <a class="flex items-center gap-3 px-6 py-3 text-on-surface-variant opacity-40 pointer-events-none" title="Segera hadir">
        <span class="material-symbols-outlined text-xl">map</span>
        <span class="font-label-md text-sm">Live Map</span>
      </a>
      <a class="flex items-center gap-3 px-6 py-3 text-on-surface-variant opacity-40 pointer-events-none" title="Segera hadir">
        <span class="material-symbols-outlined text-xl">analytics</span>
        <span class="font-label-md text-sm">Urban Insights</span>
      </a>
      <a class="flex items-center gap-3 px-6 py-3 text-secondary font-bold bg-white/40 border-r-4 border-secondary">
        <span class="material-symbols-outlined text-xl" style="font-variation-settings: 'FILL' 1;">route</span>
        <span class="font-label-md text-sm">Route Planning</span>
      </a>
      <a class="flex items-center gap-3 px-6 py-3 text-on-surface-variant opacity-40 pointer-events-none" title="Segera hadir">
        <span class="material-symbols-outlined text-xl">bookmark</span>
        <span class="font-label-md text-sm">Saved Places</span>
      </a>
    </nav>
    <div class="px-6 flex flex-col gap-4">
      <button id="reset-trip" class="maroon-gradient w-full text-on-primary font-label-md text-sm py-3 rounded-lg hover:opacity-90 transition-opacity">
        Plan New Trip
      </button>
      <div class="border-t border-white/20 pt-4 flex flex-col gap-2">
        <a class="flex items-center gap-2 text-on-surface-variant hover:text-secondary text-sm" href="#">
          <span class="material-symbols-outlined text-sm">help</span>
          <span>Help</span>
        </a>
        <a class="flex items-center gap-2 text-on-surface-variant hover:text-secondary text-sm" href="#">
          <span class="material-symbols-outlined text-sm">rate_review</span>
          <span>Feedback</span>
        </a>
      </div>
    </div>
  </aside>

  <main class="ml-64 flex-1 flex h-screen relative">
    <section class="w-[440px] liquid-glass bg-white/30 flex flex-col h-full z-20 shadow-2xl overflow-hidden">
      <div class="p-8 border-b border-white/20 bg-white/10">
        <h2 class="font-headline-sm text-xl text-secondary mb-6">Cari Rute Anda</h2>
        <div class="relative flex flex-col gap-4">
          <div class="relative">
            <span class="absolute left-4 top-1/2 -translate-y-1/2 material-symbols-outlined text-secondary/60">radio_button_checked</span>
            <input id="origin-input" class="w-full pl-12 pr-4 py-4 etched-input rounded-xl font-body-md text-on-surface focus:outline-none transition-all" placeholder="Titik Asal" type="text" />
          </div>
          <div class="relative">
            <span class="absolute left-4 top-1/2 -translate-y-1/2 material-symbols-outlined text-secondary">location_on</span>
            <input id="destination-input" class="w-full pl-12 pr-4 py-4 etched-input rounded-xl font-body-md text-on-surface focus:outline-none transition-all" placeholder="Titik Tujuan" type="text" />
          </div>
          <button id="swap-stops" class="absolute right-3 top-1/2 -translate-y-1/2 p-2 bg-white/60 hover:bg-white rounded-full transition-colors border border-white shadow-sm">
            <span class="material-symbols-outlined text-on-surface-variant">swap_vert</span>
          </button>
        </div>
        <div class="flex gap-2 mt-4">
          <button id="origin-search" class="flex-1 py-2 etched-input rounded-lg text-sm font-label-md text-on-surface">Cari Asal</button>
          <button id="destination-search" class="flex-1 py-2 etched-input rounded-lg text-sm font-label-md text-on-surface">Cari Tujuan</button>
        </div>
      </div>
      <div class="flex border-b border-white/20 bg-white/5 overflow-x-auto no-scrollbar">
        <button class="flex-1 py-4 px-4 font-label-md text-sm text-secondary border-b-2 border-secondary whitespace-nowrap bg-white/20">Tercepat</button>
        <button class="flex-1 py-4 px-4 font-label-md text-sm text-on-surface-variant opacity-40 cursor-not-allowed whitespace-nowrap" disabled title="Segera hadir">Scenic</button>
        <button class="flex-1 py-4 px-4 font-label-md text-sm text-on-surface-variant opacity-40 cursor-not-allowed whitespace-nowrap" disabled title="Segera hadir">Eco-friendly</button>
        <button class="flex-1 py-4 px-4 font-label-md text-sm text-on-surface-variant opacity-40 cursor-not-allowed whitespace-nowrap" disabled title="Segera hadir">Accessible</button>
      </div>
      <div id="message" class="hidden liquid-glass bg-white/50 border border-white/40 text-secondary text-sm rounded-xl mx-6 mt-4 p-3"></div>
      <div class="flex-1 overflow-y-auto custom-scrollbar p-6 bg-transparent">
        <div id="results" class="space-y-4"></div>
      </div>
      <div class="p-6 border-t border-white/20 bg-white/20 backdrop-blur-md">
        <button id="search-route" class="maroon-gradient w-full flex items-center justify-center gap-2 py-4 text-white rounded-xl font-label-md hover:opacity-90 transition-all shadow-lg active:scale-95">
          <span class="material-symbols-outlined text-sm">route</span>
          Cari Rute
        </button>
      </div>
    </section>

    <section class="flex-1 relative bg-surface-container-low overflow-hidden">
      <div id="map" class="absolute inset-0 w-full h-full"></div>
      <div class="absolute top-8 right-8 flex flex-col gap-3 z-[1000]">
        <div class="flex flex-col rounded-xl overflow-hidden liquid-glass bg-white/40 shadow-xl border border-white/40">
          <button id="zoom-in" class="w-12 h-12 flex items-center justify-center hover:bg-white/60 transition-colors border-b border-white/20">
            <span class="material-symbols-outlined text-secondary">add</span>
          </button>
          <button id="zoom-out" class="w-12 h-12 flex items-center justify-center hover:bg-white/60 transition-colors">
            <span class="material-symbols-outlined text-secondary">remove</span>
          </button>
        </div>
        <button class="w-12 h-12 liquid-glass bg-white/40 rounded-xl shadow-xl border border-white/40 flex items-center justify-center opacity-40 cursor-not-allowed" disabled title="Segera hadir">
          <span class="material-symbols-outlined text-secondary">layers</span>
        </button>
        <button class="w-12 h-12 liquid-glass bg-white/40 rounded-xl shadow-xl border border-white/40 flex items-center justify-center opacity-40 cursor-not-allowed" disabled title="Segera hadir">
          <span class="material-symbols-outlined text-secondary">my_location</span>
        </button>
      </div>
      <div id="stat-card" class="hidden absolute bottom-8 left-8 maroon-gradient text-white p-6 rounded-2xl flex gap-10 shadow-2xl z-[1000]"></div>
    </section>
  </main>

  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <script src="app.js"></script>
</body>
</html>
```

- [ ] **Step 2: Write `web/style.css`**

```css
body {
  font-family: 'Inter', sans-serif;
}

#map {
  z-index: 0;
}

.liquid-glass {
  backdrop-filter: blur(40px);
  border-top: 1.5px solid rgba(255, 255, 255, 0.8);
  border-left: 1.5px solid rgba(255, 255, 255, 0.8);
  border-bottom: 1px solid rgba(255, 255, 255, 0.3);
  border-right: 1px solid rgba(255, 255, 255, 0.3);
}

.etched-input {
  background: rgba(255, 255, 255, 0.4);
  box-shadow: inset 0 2px 4px rgba(0, 0, 0, 0.05);
  border: 1.5px solid rgba(255, 255, 255, 0.6);
  backdrop-filter: blur(10px);
}

.maroon-gradient {
  background: linear-gradient(180deg, #8B0000 0%, #610000 100%);
  box-shadow: inset 0 1.5px 0 rgba(255, 255, 255, 0.3), 0 10px 20px rgba(139, 0, 0, 0.2);
}

.material-symbols-outlined {
  font-variation-settings: 'FILL' 0, 'wght' 400, 'GRAD' 0, 'opsz' 24;
}

.custom-scrollbar::-webkit-scrollbar {
  width: 4px;
}
.custom-scrollbar::-webkit-scrollbar-track {
  background: transparent;
}
.custom-scrollbar::-webkit-scrollbar-thumb {
  background: rgba(0, 0, 0, 0.1);
  border-radius: 10px;
}

.route-card-active {
  border-left: 4px solid #8B0000;
  background: rgba(255, 255, 255, 0.6) !important;
  box-shadow: 0 8px 32px rgba(0, 0, 0, 0.08);
}
```

Note: `.liquid-glass-high` from the original Stitch screen is intentionally omitted — nothing in this markup uses it (YAGNI: don't carry unused CSS across).

- [ ] **Step 3: Write `web/app.js`**

```js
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
```

- [ ] **Step 4: Self-review the diff**

Run: `git diff web/`
Confirm: every element ID referenced by `document.getElementById(...)` in `web/app.js` exists exactly once in `web/index.html`; every CSS class name used in `web/app.js` template strings that isn't a plain Tailwind utility (`.liquid-glass`, `.etched-input`, `.maroon-gradient`, `.route-card-active`, `.custom-scrollbar`) exists in `web/style.css`.

- [ ] **Step 5: Commit**

```bash
git add web/index.html web/style.css web/app.js
git commit -m "feat: restyle GUI with Trans Musi / Stitch glassmorphism design"
```

---

### Task 2: Live verification

**Files:** none (verification only).

**Interfaces:** none.

- [ ] **Step 1: Ensure the stack is running**

Run: `docker compose up -d`
Expected: `postgres` and `api` `Up`/`healthy` (already running from prior work); `web` `Up` — no rebuild needed since `web` mounts `./web` read-only and nginx serves the new files immediately, no image rebuild or container restart required for static file changes.

- [ ] **Step 2: Structural sanity checks via curl**

Run: `curl -s http://localhost:8080/ | grep -o 'Trans Musi'`
Expected: `Trans Musi` (confirms the new page is being served, not a cached/old version)

Run: `curl -s http://localhost:8080/ | grep -c 'id="map"\|id="origin-input"\|id="destination-input"\|id="origin-search"\|id="destination-search"\|id="search-route"\|id="swap-stops"\|id="reset-trip"\|id="zoom-in"\|id="zoom-out"\|id="message"\|id="results"\|id="stat-card"'`
Expected: `13` (one match per required element ID — confirms `web/app.js`'s `document.getElementById` calls all have a real target)

Run: `curl -s http://localhost:8080/ | grep -c 'cdn.tailwindcss.com'`
Expected: at least 1 match for the Tailwind CDN script tag in the HTML.

- [ ] **Step 3: Visual verification via Playwright**

Use the `mcp__plugin_everything-claude-code_playwright__browser_navigate` tool to open `http://localhost:8080`, then `mcp__plugin_everything-claude-code_playwright__browser_take_screenshot` to capture the rendered page. Read the screenshot and confirm: sidebar with "Trans Musi" branding and 4 nav items (only "Route Planning" highlighted/active) is visible on the left; the red/maroon glassmorphism search panel (origin/destination inputs, filter tabs, "Cari Rute" button) is visible; the Leaflet map with OpenStreetMap tiles fills the right pane; no visibly broken/unstyled ("flash of unstyled content") elements.

Then interact: click a visible stop marker on the map (use `browser_click` on a marker element, or fall back to typing a known real place name — e.g. "Pasar 16 Ilir" — into the origin search field and clicking "Cari Asal"), set a destination the same way, click "Cari Rute", take a second screenshot, and confirm: at least one polyline is drawn on the map, the results list shows at least one route card with a time/mode-chips/recommended-mode line, and the bottom stat card (Waktu Total / Biaya / Transfer) is visible.

If Playwright is unavailable in this environment, fall back to: `open http://localhost:8080` (macOS) and ask the user to visually confirm, reporting this fallback explicitly rather than skipping verification silently.

- [ ] **Step 4: Confirm no backend regression**

Run: `source .venv/bin/activate && python -m pytest tests/ -q` (or the equivalent venv-activation for this environment)
Expected: `64 passed` — unchanged from before this plan, since no Python files were touched. A different count here indicates something in the environment changed independently of this plan's work, not a regression caused by it.

- [ ] **Step 5: Report results**

Summarize in the task report: which curl checks passed with actual output, the Playwright screenshot description (or the manual-fallback note), and the final pytest count. Do not claim visual success without either a screenshot description or an explicit human-verification fallback note.
