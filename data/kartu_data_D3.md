# Kartu Data D3 — Gas Sensor Array Under Dynamic Gas Mixtures

> Dibangkitkan otomatis oleh `tools/buat_kartu_data.py` melalui pembacaan bertahap (streaming).
> Sumber angka terstruktur: `hasil/ringkasan_inspeksi_data.json`.

## K1. Identitas dan Sumber Resmi
- **Nama resmi:** Gas Sensor Array Under Dynamic Gas Mixtures
- **Tautan UCI:** https://archive.ics.uci.edu/dataset/322/gas+sensor+array+under+dynamic+gas+mixtures
- **URL unduh langsung:** https://archive.ics.uci.edu/static/public/322/gas+sensor+array+under+dynamic+gas+mixtures.zip
- **DOI:** `10.24432/C5WP4C`
- **Lisensi:** CC BY 4.0
- **Tanggal unduh (UTC):** `2026-12-05T17:09:12Z`

## K2. Berkas dan Hash SHA-256
- **Arsip unduhan:** `data/raw/D3_dynamic_gas_mixtures.zip` (369,001,314 byte)
- **SHA-256 arsip:** `8b6323b801363e11343ba1a5a7718e76666b715e753b3a40dbdfd1838d953fe7` (terverifikasi dua kali pada `data/checksums.sha256`)
- **Jumlah berkas di dalam arsip:** 2
  - `ethylene_CO.txt` (642,945,087 byte)
  - `ethylene_methane.txt` (638,311,247 byte)

## K3. Jumlah Baris (Hitungan Sendiri)
- Total baris data gabungan kedua berkas (tanpa header): **8,386,765** baris.

| Berkas Kampanye | Jumlah Baris Data | Rentang Waktu (s) | Gas Pendamping (ppm) | Etilena (ppm) | Baris dgn Sensor <= 0 |
|---|---:|---:|---:|---:|---:|
| `ethylene_CO.txt` | 4,208,261 | 0.0 – 42087.55 | 0.0 – 533.33 | 0.0 – 20.0 | 834,550 |
| `ethylene_methane.txt` | 4,178,504 | 0.0 – 41790.19 | 0.0 – 296.67 | 0.0 – 20.0 | 162 |

## K4. Kolom, Satuan, dan Peran
- 19 kolom per baris: `Time (s)`, konsentrasi gas pendamping (`CO` atau `Methane`, ppm), konsentrasi `Ethylene` (ppm), dan 16 kanal pembacaan sensor (`S1`–`S16`).
- **Masukan:** 16 pembacaan sensor (konversi resistansi laman UCI: `kOhm = 40000 / Si`).
- **Target:** dua setelan konsentrasi simultan (ppm).
- **Pengenal kelompok:** identitas berkas kampanye dan indeks blok waktu berurutan.

## K5. Sebaran Target
- Target berupa variabel kontinu (ppm) pada dua kampanye terpisah; rentang min–maks tercantum pada tabel K3 di atas.

## K6. Nilai Hilang, Di Luar Rentang, dan Baris Dibuang
- Baris dengan jumlah kolom != 19: `ethylene_CO.txt`=0, `ethylene_methane.txt`=0.
- **Temuan penting nilai di luar rentang:** banyak baris memiliki minimal satu kanal sensor bernilai `<= 0` (lihat kolom terakhir tabel K3). Jika rumus konversi `kOhm = 40000 / Si` diterapkan langsung tanpa penanganan, nilai `Si <= 0` akan menghasilkan pembagian nol atau resistansi negatif. Penanganan eksplisit (penyaringan/penjepitan) wajib ditetapkan di `src/praproses.py` bila kelompok mendapat tugas P3.

## K7. Variabel Pengelompokan untuk Pembagian Data
- Dua berkas kampanye tidak digabung menjadi satu kolam acak. Pembagian memakai **blok waktu berurutan dengan jeda minimum satu panjang jendela penuh** sesuai Gambar 6.1.

## K8. Perbandingan dengan Metadata Laman UCI
- Tabel 4.2 menyebut `4.178.504` baris. Hasil hitungan sendiri (tanpa header): `8,386,765` baris pada `ethylene_CO.txt` + `ethylene_methane.txt` (selisih: `+4,208,261` baris). Selisih ini tercatat apa adanya dan akan dijelaskan di laporan bila tugas P3 dipilih.
