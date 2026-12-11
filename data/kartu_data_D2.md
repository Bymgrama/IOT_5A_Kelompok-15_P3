# Kartu Data D2 — Gas Sensor Array Drift Dataset at Different Concentrations

> Dibangkitkan otomatis oleh `tools/buat_kartu_data.py` dari arsip terverifikasi.
> Sumber angka terstruktur: `hasil/ringkasan_inspeksi_data.json`.

## K1. Identitas dan Sumber Resmi
- **Nama resmi:** Gas Sensor Array Drift Dataset at Different Concentrations
- **Tautan UCI:** https://archive.ics.uci.edu/dataset/270/gas+sensor+array+drift+dataset
- **URL unduh langsung:** https://archive.ics.uci.edu/static/public/270/gas+sensor+array+drift+dataset+at+different+concentrations.zip
- **DOI:** `10.24432/C5MK6M`
- **Lisensi:** CC BY 4.0
- **Tanggal unduh (UTC):** `2026-12-05T17:06:09Z`

## K2. Berkas dan Hash SHA-256
- **Arsip unduhan:** `data/raw/D2_drift_concentrations.zip` (10,118,308 byte)
- **SHA-256 arsip:** `98fe3a30981a222dd4518fbcc3dddd45d5c0ce9b03ef6dc6fe5cf7a04cfbff5e` (terverifikasi dua kali pada `data/checksums.sha256`)
- **Jumlah berkas di dalam arsip:** 10 (`batch1.dat` s.d. `batch10.dat`)

## K3. Jumlah Baris (Hitungan Sendiri)
- Total instans terbaca dari `batch1.dat`–`batch10.dat`: **13,910** baris.
- Distribusi jumlah fitur per baris: `{128: 13910}`.

## K4. Kolom, Satuan, dan Peran
- Format `libsvm`: `kelas;konsentrasi 1:nilai ... 128:nilai`.
- **Masukan:** 128 fitur (16 sensor × 8 fitur per sensor).
- **Target:** `kelas` (6 jenis gas) dan `konsentrasi` (ppmv).
- **Pengenal kelompok:** nomor `batch` (B1–B10, berurutan menurut bulan 1 s.d. 36).

## K5. Distribusi Kelas dan Batch
- **Kelas paling jarang:** `3 (Amonia)` (1,641 instans).

| Kelas Gas | Jumlah Instans | Rentang Konsentrasi Terukur (ppmv) |
|---|---:|---:|
| 1 (Etanol) | 2,565 | 2.5 – 600.0 |
| 2 (Etilena) | 2,926 | 2.5 – 300.0 |
| 3 (Amonia) | 1,641 | 2.5 – 1000.0 |
| 4 (Asetaldehida) | 1,936 | 2.5 – 300.0 |
| 5 (Aseton) | 3,009 | 10.0 – 1000.0 |
| 6 (Toluena) | 1,833 | 1.0 – 230.0 |

| Batch | Jumlah Instans |
|---|---:|
| B1 | 445 |
| B2 | 1,244 |
| B3 | 1,586 |
| B4 | 161 |
| B5 | 197 |
| B6 | 2,300 |
| B7 | 3,613 |
| B8 | 294 |
| B9 | 470 |
| B10 | 3,600 |

## K6. Nilai Hilang, Rusak, dan Baris Dibuang
- Baris format rusak: **0**.
- Nilai NaN/Inf pada fitur: **0**.
- Baris dibuang pada tahap inspeksi awal: **0**.

## K7. Variabel Pengelompokan untuk Pembagian Data
- Memakai urutan `batch` (B1 → B10) dengan protokol **Leave-One-Batch-Out arah maju** sesuai Gambar 6.1, dan melaporkan kinerja terhadap jarak batch serta jarak bulan.

## K8. Perbandingan dengan Metadata Laman UCI
- Jumlah instans (`13,910`), jumlah fitur (`128`), dan jumlah batch (`10`) **cocok** dengan Tabel 4.2 (13.910 instans, 128 fitur, 10 batch).
