# Sistem IoT Terintegrasi untuk Inferensi Sensor Gas — Kelas 5A (Edge)

Repositori penugasan kolaboratif Mata Kuliah **Teknologi IoT** (Semester Ganjil 2026/2027, Teknik Instrumentasi ITS).

## 1. Identitas Kelompok dan Pembagian Kerja
- **Kelas:** 5A (Edge, Embedded Rust, TinyML)
- **Nomor Kelompok:** 15
- **Tugas Pemodelan:** **P3** — Dataset D3 (*Gas Sensor Array Under Dynamic Gas Mixtures*, kampanye `ethylene_methane.txt`, regresi konsentrasi simultan Etilena & Metana dalam ppm, jendela 10 s, 80 fitur transien)
- **Mode Operasi:** `replay` (cuplikan jendela fitur Dataset D3 di ESP32-S3; mode `live` tidak dijalankan karena tidak menggunakan sensor gas & ADC eksternal)
- **Jalur Firmware Rust:** Jalur A (`no_std` dengan `esp-hal`)
- **Anggota & Pembagian Kerja:**
  - **Zakhwal Bintang** (NRP `2042241006`) — Penyiapan & inspeksi *streaming* data UCI D3 (M1), ekstraksi jendela waktu & pembekuan manifes blok waktu berjeda (M3a), pelatihan & validasi silang bersarang Ridge vs MLP Regressor serta kuantisasi `i16` (M3b–M4), dan dokumentasi laporan LaTeX & gnuplot (M7–M8).
  - **M Guntur R** (NRP `2042241009`) — Perancangan kontrak MQTT/OTA v1.0 khusus regresi P3 & penerbit tiruan (M2), firmware Embedded Rust Jalur A (`esp-hal`, inferensi MLP `i16` papan, Wi-Fi/MQTT, partisi SPI Flash A/B 8 MB OTA, mode `replay`) (M4–M6), serta pengujian perangkat ESP32-S3 & integrasi 5C.

## 2. Perintah Build dan Kompilasi
### Pelatihan & Ekspor Bobot Python
```powershell
.\.venv\Scripts\python.exe tools/uji_praproses.py
.\.venv\Scripts\python.exe src/latih.py
.\.venv\Scripts\python.exe tools/ekspor_bobot.py
.\.venv\Scripts\python.exe tools/buat_vektor_acuan.py
```

### Firmware ESP32-S3 (Jalur A — `esp-hal` + `esp-radio` + `embassy`, Flash 8 MB)
1. Untuk mengaktifkan koneksi Wi-Fi + MQTT nyata ke broker Kelas 5C, salin `.env.contoh` menjadi `.env` (diabaikan `.gitignore`) lalu isi `WIFI_SSID`, `WIFI_PASSWORD`, `MQTT_BROKER_HOST` (IPv4), `MQTT_BROKER_PORT`, `MQTT_TENANT`, dan `MQTT_DEVICE_ID`.
2. Build dan *flash*:
```powershell
cd firmware
cargo +esp build --release
espflash flash --flash-size 8mb --partition-table partisi.csv --monitor target/xtensa-esp32s3-none-elf/release/iot5-edge
```

### Grafik gnuplot & Laporan LaTeX (MiKTeX 25.12 — 0 Error, 0 Undefined Citation/Ref)
```powershell
.\.venv\Scripts\python.exe tools/bangkit_nilai_5a.py
cd dok
gnuplot gnuplot/skor_per_lipatan.gp
gnuplot gnuplot/sebar_prediksi.gp
gnuplot gnuplot/sebaran_residu.gp
gnuplot gnuplot/waktu_inferensi_cdf.gp
gnuplot gnuplot/ota_timeline.gp
pdflatex -interaction=nonstopmode -no-shell-escape laporan.tex
bibtex laporan
pdflatex -interaction=nonstopmode -no-shell-escape laporan.tex
pdflatex -interaction=nonstopmode -no-shell-escape laporan.tex
```

### Audit & Pengemasan Arsip Penyerahan (Lampiran F.1–F.3)
```powershell
.\.venv\Scripts\python.exe tools/kemas_arsip.py --milestone 8
```

## 3. Daftar Versi Alat dan Perangkat Keras
- **Papan:** ESP32-S3 (revisi v0.2, kristal 40 MHz, **Flash 8 MB**, MAC `e8:f6:0a:ce:03:78` — hasil `espflash board-info --port COM6`)
- **Datasheet papan:** *ESP32-S3 Series Datasheet*, Version 2.2 (Espressif Systems, diakses 2026-12-11, `https://www.espressif.com/documentation/esp32-s3_datasheet_en.pdf`) — CPU Xtensa LX7 240 MHz, SRAM internal 512 KB.
- **Rust (`+esp`):** `rustc 1.97.0-nightly (8ea53bcd7 2026-07-08) (1.97.0.0)`
- **Crate Firmware Utama:** `esp-hal 1.2.3`, `esp-radio 1.0.0-beta.1`, `esp-rtos 0.4.0`, `esp-alloc 0.11.0`, `embassy-executor 0.10.0`, `embassy-net 0.9.1`, `esp-storage 0.10.0`, `esp-bootloader-esp-idf 0.6.0`, `sha2 0.10.9`, `libm 0.2.16` (lengkap di `firmware/Cargo.lock`).
- **espflash:** `4.5.0`
- **Python:** `3.12.10` (`numpy 2.5.5`, `scipy 1.18.1`, `scikit-learn 1.10.0`, `PyYAML 6.0.4`, `paho-mqtt 2.2.0` — lengkap di `hasil/lingkungan.txt`)
- **gnuplot:** `6.0 patchlevel 4`
- **Distribusi TeX:** MiKTeX 25.12 (`MiKTeX-pdfTeX 4.23`, `BibTeX 0.99e`)

## 4. Peta Berkas Keluaran ke Angka di Laporan
| Tabel / Gambar / Angka di Laporan | Berkas Sumber Data | Skrip Pembangkit |
|---|---|---|
| Seluruh angka makro (`dok/nilai.tex`) | `hasil/manifes_uji.json`, `hasil/metrik_P3.json`, `hasil/kuantisasi_simulasi.json`, `hasil/ringkasan_m4.json`, `hasil/ringkasan_m5_m6.json` | `tools/bangkit_nilai_5a.py` |
| Tabel 1 (`tabel_per_lipatan.tex`) & Gambar 1 (`skor_per_lipatan.pdf`) | `hasil/skor_per_lipatan.csv`, `dok/dat/skor_per_lipatan.dat` | `src/latih.py`, `dok/gnuplot/skor_per_lipatan.gp` |
| Tabel 2 (`tabel_uji_per_gas.tex`) & Gambar 2 (`sebar_prediksi.pdf`) | `hasil/metrik_P3.json`, `hasil/residu_uji.csv`, `dok/dat/sebar_prediksi.dat` | `src/latih.py`, `dok/gnuplot/sebar_prediksi.gp` |
| Gambar 3 (`sebaran_residu.pdf`) | `hasil/residu_uji.csv`, `dok/dat/residu_etilena_hist.dat`, `dok/dat/residu_metana_hist.dat` | `src/latih.py`, `dok/gnuplot/sebaran_residu.gp` |
| Tabel 3 (Dampak Kuantisasi & Papan) | `hasil/kuantisasi_simulasi.json`, `hasil/uji_acuan_papan.csv`, `hasil/ringkasan_m4.json` | `tools/ekspor_bobot.py`, `tools/tangkap_uji_m4.py` |
| Gambar 4 (`waktu_inferensi_cdf.pdf`) | `hasil/waktu_inferensi.csv`, `dok/dat/waktu_inferensi_cdf.dat` | `tools/tangkap_uji_m4.py`, `dok/gnuplot/waktu_inferensi_cdf.gp` |
| Gambar 5 (`ota_timeline.pdf`) | `hasil/ota_status_T-OTA-01..07.log`, `dok/dat/ota_timeline.dat` | `tools/tangkap_uji_m5_m6.py`, `dok/gnuplot/ota_timeline.gp` |

| Berita Acara & Bukti Integrasi 5C (`I1`, `I2`, `I6`) | `kontrak/berita_acara_integrasi_I1_I6.md`, `hasil/bukti_integrasi_i1_i2_i6.json` | Pengujian langsung + SQLite `iot5_5c.db` |

## 5. Daftar Butir yang Belum Selesai (Status Terbuka)
- **Uji integrasi I1, I2, I6 (LULUS):** Terhubung ke broker `broker.hivemq.com:1883` (`18.195.105.41:1883`, serta terverifikasi TLS 1.2 `mbedtls-rs` ke HiveMQ Cloud `8883`), diterima oleh platform 5C (`IoT-5C-K6-Gas-Edge`) selama `36,78` menit (`323` pesan terbit di `hasil/serial_sesi.log` vs `315` baris `telemetri_inferensi` tersimpan, `10` duplikat dibuang, `373` diterima, `0` surat mati), serta ketiga skenario ketahanan **I6** (putus Wi-Fi pulih `3,1` detik; cabut USB paksa memicu LWT `will` ~`70` detik; matikan ingestion `20` detik pulih otomatis dengan `10` pesan jeda tercatat hilang).
- **Uji kampanye OTA ujung-ke-ujung (`I3`, `I4`) dan laporan PDF otomatis 5C (`I5`):** Belum dijalankan melalui server OTA cloud 5C (uji `T-OTA-01..07` lokal di papan lulus).
- **Mode `live` (tidak dijalankan):** penugasan tidak menggunakan perangkat keras sensor gas & ADC eksternal; keterbatasan ini dicatat eksplisit pada laporan akhir.

## 6. Daftar Pernyataan `[PERLU VERIFIKASI]`
- Kampanye OTA ujung-ke-ujung (`I3`–`I4`) dan pembangkitan laporan PDF otomatis 5C (`I5`) melalui server cloud 5C.

## 7. Pernyataan Kredensial
Arsip dan repositori ini tidak memuat kredensial, kata sandi, token, maupun kunci privat. Seluruh nilai rahasia ditempatkan pada berkas lokal yang diabaikan oleh `.gitignore`.
