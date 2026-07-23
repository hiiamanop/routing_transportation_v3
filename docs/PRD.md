# PRD — Sistem Informasi Integrasi Antar Moda Transportasi Palembang (Phase 1 PoC)

## 1. Latar Belakang

Riset jangka panjang Universitas Sriwijaya (Fakultas Teknik, Prodi Teknik Sipil), 2014–2030, tema Smart Mobility. Fase saat ini (2023–2030, TKT 3 — Proof of Concept) membangun sistem informasi yang menggabungkan:

- **Optimasi rute** (algoritma Dijkstra) lintas moda (LRT, Angkot Feeder, BRT/Teman Bus).
- **Prediksi pilihan moda** (Multinomial Logit / MNL) menggunakan parameter β hasil riset sebelumnya (Agustien et al.).

Masalah yang dijawab: transportasi publik Palembang tidak terintegrasi secara informasi, penumpang tidak punya alat bantu rencana perjalanan lintas moda, dan adopsi transportasi publik terus menurun (32.94% 2004 → 10.9% 2021).

## 2. Tujuan

1. Menemukan rute optimal lintas moda dari titik A ke B (waktu, biaya, jumlah transfer).
2. Memprediksi probabilitas pemilihan moda (LRT / Angkot / Kendaraan Pribadi) untuk tiap kandidat rute.
3. Menggabungkan keduanya jadi daftar rekomendasi terurut (efficiency × confidence).
4. Menjadi dasar 3 skripsi mahasiswa dan publikasi jurnal.

## 3. Scope Phase 1 (PoC)

**In scope:**
- Graph jaringan dibangun dari **dataset riil** (`dataset/`): 402 stop, 11 koridor (8 Angkot Feeder, 2 Teman Bus/BRT, 1 LRT Sumsel) — bukan contoh 12-node di prompt asli (lihat `rule.md` §1 untuk alasan).
- `time_minutes` per edge dihitung dari data riil (`traffic_30days/` untuk Feeder & Teman Bus, `lrt/jadwal.csv` untuk LRT), bukan estimasi statis.
- Transfer antar-koridor/moda **di-generate otomatis** berdasarkan jarak geografis antar-stop (karena dataset asli tidak punya edge transfer sama sekali — 11 graph koridor aslinya terisolasi satu sama lain).
- `cost_rp`, `comfort_level`, `accessibility_level` per moda pakai konstanta dari spesifikasi prompt (Kategori 3), karena dataset asli tidak menyediakan atribut ini.
- Algoritma Dijkstra (single & k-shortest-paths) sesuai spesifikasi prompt §3.
- Model MNL dengan parameter β pre-estimated dari prompt §4 (LRT / Angkot / Kendaraan Pribadi — 3 alternatif tetap, TIDAK ditambah alternatif BRT; lihat `rule.md` §4).
- REST API (FastAPI) yang membungkus `TransportIntegrationSystem`, plus CLI (`cli/main.py`) untuk demo 3 test query langsung seperti spesifikasi asli.
- Persistensi Postgres: network snapshot (untuk dipakai API) + `recommendation_history` (log tiap request, fondasi feedback loop Phase 2).
- Seeder terpisah (Opsi B): job satu-kali yang membangun graph dari dataset dan mengisi Postgres, dijalankan eksplisit sebelum API pertama kali dipakai.
- Docker Compose: service `postgres`, `seeder` (run-once), `api`.

**Out of scope (Phase 2 / production):**
- Data primer riil (GPS tracking, survei 300+ responden, audit aksesibilitas) — PoC tetap pakai data sekunder + konstanta.
- Estimasi ulang parameter MNL via MLE dari data survei riil.
- Real-time (headway, delay, kondisi lalu lintas live).
- Autentikasi, rate limiting, multi-tenant, UI/frontend.
- Retraining otomatis / model drift monitoring (dijelaskan di prompt §9 tapi bukan target Phase 1).

## 4. Pengguna & Use Case

- **Peneliti/mahasiswa**: menjalankan test query, memverifikasi kebenaran algoritma untuk skripsi & publikasi.
- **Demo ke Dinas Perhubungan**: menunjukkan proof-of-concept lewat API/CLI.
- **Klien API (masa depan)**: aplikasi lain yang query `GET /recommendations`.

## 5. Kriteria Sukses

**Wajib (dari prompt §11, non-negotiable):**
- Sistem jalan tanpa error untuk seluruh graph riil (402 node).
- Minimal 3 test query representatif (long multi-transfer, mixed-mode dengan transfer, short direct) mengembalikan hasil valid.
- Probabilitas MNL selalu sum ke 1.0 (±0.001), confidence ∈ [0,1].
- Dijkstra menemukan shortest path yang benar (dapat diverifikasi manual).
- Edge case tidak membuat sistem crash: node terputus → return "no route", origin = destination → path kosong.

**Harus dicapai:**
- Query Dijkstra < 500ms, k=3 alternatif < 1000ms (untuk graph riil yang jauh lebih besar dari contoh prompt, ini didokumentasikan ulang sebagai target realistis, bukan garansi keras — lihat `rule.md`).
- `docker compose up` (setelah seeder dijalankan sekali) membuat API langsung bisa dipakai tanpa langkah manual tambahan lain.

## 6. Risiko & Asumsi Kunci

| Risiko/Asumsi | Mitigasi |
|---|---|
| Dataset asli tidak punya edge transfer antar moda | Auto-generate via radius jarak (default 400m), dapat dikalibrasi ulang |
| Dataset asli tidak punya cost/comfort/accessibility per edge | Pakai konstanta per moda dari prompt §3 (bukan data lapangan) |
| Parameter MNL β tidak dikalibrasi ulang dengan data riil Palembang saat ini | Didokumentasikan sebagai keterbatasan PoC; Phase 2 re-estimasi via survei 300+ responden |
| BRT (Teman Bus) tidak punya intercept MNL sendiri | Ikuti spesifikasi asli riset (3 alternatif tetap: LRT/Angkot/Pribadi); BRT tetap muncul di rute Dijkstra, hanya tidak jadi kategori pilihan MNL terpisah |

## 7. Referensi

Lihat `system_architecture.md`, `db_design.md`, `API_contract.md`, `rule.md`, `task.md` untuk detail teknis.
