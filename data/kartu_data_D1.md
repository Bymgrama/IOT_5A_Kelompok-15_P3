# Kartu Data D1 — Gas Sensor Array Under Flow Modulation

> Dibangkitkan otomatis oleh `tools/buat_kartu_data.py` dari arsip terverifikasi.
> Sumber angka terstruktur: `hasil/ringkasan_inspeksi_data.json`.

## K1. Identitas dan Sumber Resmi
- **Nama resmi:** Gas Sensor Array Under Flow Modulation
- **Tautan UCI:** https://archive.ics.uci.edu/dataset/308/gas+sensor+array+under+flow+modulation
- **URL unduh langsung:** https://archive.ics.uci.edu/static/public/308/gas+sensor+array+under+flow+modulation.zip
- **DOI:** `10.24432/C5BG7G`
- **Lisensi:** CC BY 4.0
- **Tanggal unduh (UTC):** `2026-12-05T17:05:55Z`

## K2. Berkas dan Hash SHA-256
- **Arsip unduhan:** `data/raw/D1_flow_modulation.zip` (4,790,478 byte)
- **SHA-256 arsip:** `7b062960dbef1a9e8aefc62bc7dbac09bdadb8cbb40793cf2b8e122da1862f90` (terverifikasi dua kali pada `data/checksums.sha256`)
- **Jumlah berkas di dalam arsip:** 2
  - `features.csv` (206,294 byte)
  - `rawdata.csv.gz` (4,759,977 byte)

## K3. Jumlah Baris / Seri Waktu (Hitungan Sendiri)
- `features.csv`: **58** baris (seri waktu), **439** kolom total (7 metadata + 432 fitur).
- `rawdata.csv.gz`: **928** baris data, **7509** kolom.

## K4. Kolom, Satuan, dan Peran
- **Kolom metadata:** `exp, batch, ace_conc, eth_conc, gas, lab, col`
- **Masukan:** 432 kolom fitur (`S1_max`..`S16_max` dan fitur siklus pernapasan) atau pembacaan mentah 16 sensor pada `rawdata.csv.gz`.
- **Target:** `lab` (12 kelas kombinasi gas & konsentrasi, termasuk `air`).
- **Pengenal kelompok:** `batch` (5 batch harian).

## K5. Distribusi Kelas dan Batch
- **Kelas paling jarang:** `ace-0.1-eth-1` (3 sampel).

| Label (`lab`) | Jumlah sampel |
|---|---:|
| `air` | 8 |
| `ace-0.1` | 6 |
| `ace-0.3` | 6 |
| `eth-0.1` | 6 |
| `ace-0.1-eth-0.3` | 5 |
| `ace-0.3-eth-0.1` | 5 |
| `eth-1` | 5 |
| `ace-0.1-eth-0.1` | 4 |
| `eth-0.3` | 4 |
| `ace-0.1-eth-1` | 3 |
| `ace-1` | 3 |
| `ace-1-eth-0.1` | 3 |

| Batch (`batch`) | Jumlah sampel |
|---|---:|
| `day-1-morning` | 19 |
| `day-2-afternoon` | 10 |
| `day-2-morning` | 10 |
| `day-3-morning` | 11 |
| `day-4-afternoon` | 8 |

## K6. Nilai Hilang dan Baris Dibuang
- Nilai hilang pada `features.csv`: **0**.
- Baris dibuang pada tahap inspeksi awal: **0**.

## K7. Variabel Pengelompokan untuk Pembagian Data
- Memakai kolom `batch` dengan protokol **GroupKFold 5 lipatan** (satu batch utuh menjadi uji, empat lainnya latih) sesuai Gambar 6.1, agar pengukuran pada hari/sesi yang sama tidak bocor ke kedua sisi.

## K8. Perbandingan dengan Metadata Laman UCI
- Jumlah seri waktu (`58`) dan jumlah fitur (`432`) **cocok** dengan Tabel 4.2 (58 seri waktu, 432 fitur).
- Catatan pada `features.csv`: terdapat 7 kolom metadata tambahan sehingga total kolom adalah 439.
- Catatan pada `rawdata.csv.gz`: terbaca 928 baris dan 7509 kolom (perlu pemeriksaan lanjutan bila memilih jalur ekstraksi fitur dari data mentah).
