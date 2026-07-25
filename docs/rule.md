# Rules & Conventions

## 0. Governance

- **Sebelum mengerjakan task apa pun di project ini (coding, review, atau menjawab pertanyaan teknis), baca ulang dokumen di `docs/` (`PRD.md`, `system_architecture.md`, `db_design.md`, `API_contract.md`, `rule.md`, `task.md`) sebagai acuan utama.** Jangan asumsikan konteks dari memori/sesi sebelumnya — dokumen ini adalah source of truth, bukan histori chat.
- Kalau ada keputusan baru yang mengubah asumsi di dokumen ini (mis. threshold transfer diubah, sumber data diganti), update dokumen terkait di `docs/` di commit yang sama dengan perubahan kode — jangan biarkan dokumen basi.

## 1. Data Source of Truth

- Graph jaringan: pakai `dataset/network_data_correct_bidirectional.json`, **bukan** `network_data_complete.json`. Alasan: file `correct_bidirectional` memperbaiki 2 koridor yang aslinya cuma satu arah tapi seharusnya dua arah (LRT Sumsel: 12→24 edge, Feeder Koridor 5: 20→40 edge) — dikonfirmasi silang dengan `lrt/jadwal.csv` yang memang punya jadwal dua arah (Bandara→DJKA dan DJKA→Bandara).
- Jangan re-parse CSV per-koridor (`Angkot Feeder/*.csv`, `Bis Teman Bus/*.csv`) untuk membangun graph — itu sudah teragregasi dengan benar di JSON. CSV per-koridor hanya dipakai sebagai referensi cross-check bila ada keanehan pada JSON.
- Jaringan riil (402 stop) dipakai, **bukan** contoh 12-node fiktif di prompt asli (Alid/Duyung/Gandus dst tidak ada di data riil). Konsekuensi: 3 test query di prompt §7 tidak bisa dipakai literal, harus diganti dengan OD pair riil yang polanya setara (lihat `task.md`).

## 2. Mode Mapping

Route/mode ditentukan dari prefix nama koridor:

| Prefix nama route | Mode |
|---|---|
| `Feeder Koridor *` | `Angkot` |
| `Teman Bus Koridor *` | `BRT` |
| `LRT Sumsel` | `LRT` |

## 3. Edge Attribute Rules

- **`time_minutes`**:
  - Feeder & Teman Bus: rata-rata `travel_time_min` per segmen dari `dataset/traffic_30days/*.csv`, di-join ke edge via `(corridor, from_stop, to_stop)` — normalisasi nama corridor dulu (file traffic pakai `"Angkot Feeder Koridor N"`, JSON pakai `"Feeder Koridor N""` — strip prefix `"Angkot "`).
  - LRT: **bukan** dari name-matching per stasiun ke `jadwal.csv` — nama stasiun di `jadwal.csv` (mis. "Ampera", "RSUD") tidak cocok persis dengan nama node di `network_data_correct_bidirectional.json` (mis. "Stasiun LRT Pasar 16 Ilir", "Stasiun LRT RSDU Prov Sumsel") kemungkinan typo/penamaan berbeda untuk stasiun yang sama — fragile untuk di-mapping otomatis. Sebagai gantinya: hitung kecepatan rata-rata tersirat LRT = (total `distance_km` seluruh edge LRT satu arah) / (total durasi riil satu arah dari `jadwal.csv`, ~48 menit Bandara→DJKA), lalu `time_minutes` per edge LRT = `edge.distance_km / kecepatan_tersirat * 60`. Tetap berbasis data riil (jarak geografis asli + total waktu riil dari jadwal), cuma dialokasikan proporsional per edge, bukan dicocokkan nama per stasiun.
  - Kalau ada edge yang tidak punya data traffic sama sekali (mis. korupsi/hilang), fallback ke estimasi `distance_km / kecepatan_rata_rata_moda` — jangan biarkan `time_minutes` null.
- **`cost_rp` / `comfort_level` / `accessibility_level`**: konstanta per mode dari prompt §3 (Kategori 3), tidak dari dataset (dataset tidak menyediakan field ini):
  - LRT: cost 3000, comfort 4.5, accessibility 4.5
  - Angkot: cost 5000, comfort 2.5, accessibility 2.8
  - BRT: cost 4000, comfort 4.0, accessibility 4.0
  - Walking/transfer: cost 0, comfort 3.0, accessibility 3.0 (netral, asumsi PoC — bukan dari riset manapun)
- **Akumulasi `cost_rp` per rute (keputusan 2026-07-24)**: biaya dikenakan **sekali per leg** (satu kali naik, berlaku sampai turun/ganti moda — sesuai tarif flat Trans Musi/BRT riil), **bukan** dijumlah per-hop antar-stop. Ini sengaja menyimpang dari contoh appendix §15 asli (Alid→Ampera→Kertapati, Rp6000 = 2×Rp3000 per-hop) — appendix itu pakai jaringan fiktif 12-node (lihat §1) dan menghitung cost per-hop, yang menghasilkan biaya tidak realistis pada jaringan riil 402-stop (mis. Rp268.000 untuk satu rute BRT panjang dengan banyak stop perantara). Implementasi: `core/dijkstra.py::_search` men-charge `edge.cost_rp` hanya saat `modes[-1] != edge.mode` (awal leg baru, termasuk hop pertama). `test_weight_matches_manual_calculation` di `tests/core/test_dijkstra.py` sudah diupdate untuk mencerminkan metodologi baru ini (weight 1.80, bukan 3.30), bukan lagi mereplikasi angka appendix literal.

## 4. Transfer Edge Generation

```
# ponytail: haversine distance, radius global 400m, per-corridor calibration if this
# produces unrealistic transfers (e.g. two stops across a river within 400m but no bridge)
```

- Untuk setiap pasangan stop dari route/mode BERBEDA dengan jarak haversine ≤ 400 meter, buat edge dua arah `edge_type='transfer'`, `mode='Walking'`.
- `time_minutes` = `distance_km / 5.0 (km/h) * 60`.
- Radius 400m adalah default yang bisa dikalibrasi — kalau hasil transfer terlihat tidak masuk akal (menyeberang sungai, jalan tol, dll tanpa jembatan/akses nyata), turunkan radius atau exclude pasangan tsb secara manual. Ini bukan pengganti data transfer resmi dari Dinas Perhubungan (lihat prompt §9) — hanya estimasi PoC.
- **Access/egress walking legs (keputusan 2026-07-24)**: leg jalan kaki dari titik asal/tujuan ASLI user (bukan halte terdekat) ke halte pertama/terakhir **bukan** bagian dari graph Dijkstra — dibangun terpisah di `core/integration.py::_with_access_egress_legs` dari jarak/waktu yang dihitung `api/main.py` (haversine ke stop terdekat, kecepatan `WALKING_SPEED_KMH` yang sama dengan transfer edge). Leg ini dihitung sebagai transfer biasa di `transfers` (lewat `_count_transfers` yang sama, tanpa pengecualian) — keputusan eksplisit, bukan oversight.

## 5. MNL Model Rules

- Parameter β **tidak diubah** dari prompt §4 (pre-estimated, dari riset Agustien et al.) — jangan re-estimasi di Phase 1.
- Choice set MNL **tetap 3 alternatif tetap**: `LRT`, `Angkot`, `Kendaraan_Pribadi` — **jangan tambah alternatif `BRT`** meskipun BRT (Teman Bus) adalah moda riil di graph. Ini bukan oversight — mengikuti spesifikasi riset asli persis (§4 hanya definisikan 3 intercept). BRT tetap muncul di `mode_sequence` hasil Dijkstra, hanya tidak menjadi kategori probabilitas MNL tersendiri. Dokumentasikan ini sebagai keterbatasan yang diwariskan, bukan asumsi baru yang kita buat.
- Selalu pakai max-trick untuk softmax (numerical stability) — jangan hitung `e^V` langsung.
- **Normalisasi cost pakai `cost_rp / 100000`** (persis §4 "INPUT NORMALIZATION", juga konsisten dengan contoh docstring inline di §4: cost 15000 → cost_norm 0.15). Appendix §15 Example 2 memakai `/1000` yang bertentangan dengan formula §4 sendiri — itu typo di appendix, JANGAN direplikasi. Contoh: LRT utility untuk rute 18 menit/Rp6000/comfort4.5/access4.5/transfer0 = **2.660** (bukan 2.654 seperti appendix).
- **Bug degenerasi model — sudah diperbaiki, jangan diulangi**: kalau `calculate_probabilities` diberi SATU dict atribut yang sama lalu dipakai untuk ketiga mode (persis seperti pseudocode §5 literal), hasilnya probabilitas KONSTAN tidak peduli rute apa pun — karena β non-intercept sama untuk ketiga mode, jadi softmax jadi shift-invariant terhadap pergeseran seragam. Ini bertentangan dengan validasi sensitivity analysis wajib di §9 prompt sendiri. **Fix**: `calculate_probabilities()` menerima `attributes_by_mode: Dict[mode, attrs]` — atribut BERBEDA per mode:
  - `LRT` & `Angkot`: pakai atribut agregat dari rute riil yang ditemukan Dijkstra (total_time, total_cost, comfort_level, accessibility, transfers) — sama untuk keduanya, dibedakan cuma oleh intercept.
  - `Kendaraan_Pribadi`: `time = distance_km_total / 25 (km/h) * 60`, **`cost`** = estimasi tarif GoRide (ojek online) Zona I (keputusan 2026-07-24, menggantikan `cost = 0` sebelumnya): flat `Rp8.000` untuk jarak ≤4km, lalu `Rp8.000 + (distance_km - 4) * Rp2.000` untuk jarak di atas 4km — batas bawah rentang tarif resmi Zona I (Sumatra), bukan angka ditebak. `comfort = 4.5`, `accessibility = 5.0` (dari appendix §15 prompt), `transfers = 0` (mobil pribadi tidak pernah transfer).
  - Konstanta ini ada di `core/constants.py` (`KENDARAAN_PRIBADI_SPEED_KMH = 25`, `KENDARAAN_PRIBADI_BASE_FARE_RP = 8000`, `KENDARAAN_PRIBADI_BASE_DISTANCE_KM = 4`, `KENDARAAN_PRIBADI_PER_KM_RP = 2000`).
- **`w_comfort`/`w_accessibility` sebagai dimensi weight baru (keputusan 2026-07-25)**: `core/dijkstra.py::calculate_weight` menambah 2 parameter baru di luar 3 parameter asli prompt §3 (`w_time`/`w_cost`/`w_transfer`) — sengaja menyimpang dari kunci "3 parameter tetap" prompt asli, karena preset "accessibility-focused" via kombinasi 3 parameter lama tidak benar-benar mengoptimalkan `comfort_level`/`accessibility_level` riil (cuma proxy lemah). Ditemukan lewat investigasi: bobot default (`w_transfer=5.0`) membuat pencarian didominasi penghindaran transfer, bukan waktu tempuh — rute 71 menit/2-transfer bisa menang atas rute 40 menit/5-transfer karena normalisasi waktu (`/60`) membuat tiap transfer setara ±1 jam waktu tempuh dalam satuan weight, terlepas dari nilai `w_transfer` yang wajar. `comfort_level`/`accessibility_level` dikurangkan dari weight per-leg (sama seperti cost), **bukan** per-edge/per-hop (keputusan 2026-07-25, revisi dari rancangan awal). Rancangan awal menerapkannya per-hop dengan alasan "dialami terus-menerus sepanjang perjalanan" — alasan itu SALAH: karena weight diminimalkan dan comfort/accessibility dikurangkan, menerapkannya di tiap hop membuat weight tidak punya batas bawah seiring bertambahnya panjang rute, sehingga algoritma justru terinsentif menambah hop sebanyak mungkin untuk mengumpulkan lebih banyak pengurangan. Ditemukan lewat live sanity check terhadap dataset asli: query sederhana menghasilkan rute 106-hop yang zigzag di seluruh jaringan dengan weight -1437, bukan rute langsung yang masuk akal. Fix: comfort/accessibility dikenakan sekali per LEG (runtun hop dengan mode sama), persis seperti `cost_rp` — ini membatasi total kontribusi comfort/accessibility menjadi `jumlah leg × nilai per-mode`, menghilangkan insentif berkeliling, dan sesuai realita fisik (kenyamanan naik 1 kali perjalanan tidak berlipat ganda hanya karena rutenya melewati banyak halte). Default `w_comfort=0, w_accessibility=0` di semua layer — wajib menghasilkan weight identik dengan formula lama saat 0 (lihat `test_calculate_weight_zero_comfort_accessibility_matches_original_formula`).

## 6. Code Style (dari prompt §12)

- PEP 8, `snake_case` untuk variabel/fungsi, `PascalCase` untuk class, `UPPER_CASE` untuk konstanta.
- Type hints wajib di semua method publik.
- Docstring Google-style di level module/class/method.
- Tidak ada nilai hardcoded tersebar — konstanta mode (§3 di atas) taruh di satu tempat (`core/constants.py` atau setara), bukan diulang di beberapa file.
- Validasi input di boundary (API request params, argumen publik `DijkstraRouteSearch`/`MultinomialLogitModel`) — bukan di setiap fungsi internal.

## 7. Testing Rules

- Setiap logic non-trivial (Dijkstra, softmax, weight calculation, transfer generation) wajib punya minimal satu test yang gagal kalau logic-nya rusak — tidak perlu framework berat, `pytest` biasa cukup.
- Test `core/` tidak boleh butuh Docker/DB — harus jalan dengan `pytest core/` saja.
