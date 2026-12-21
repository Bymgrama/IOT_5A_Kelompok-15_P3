# Kontrak Topik dan Muatan MQTT — v1.0 (Draf Pembekuan M2)

- **Versi Kontrak:** `1.0`
- **Status:** Dibekukan (v1.0, 2026-12-17) bersama pasangan Kelas 5C
- **Kelas 5A:** Kelompok 15 — Zakhwal Bintang (`2042241006`) & M Guntur R (`2042241009`)
- **Tugas Pemodelan:** **P3** — Dataset D3 (*Gas Sensor Array Under Dynamic Gas Mixtures*, kampanye `ethylene_methane.txt`, regresi konsentrasi simultan Etilena & Metana, Mode `replay`)
- **Kelas 5C:** Kelompok 18 - aulia, sintia & rafif
- **Rujukan:** Lampiran A Dokumen Penugasan Kolaboratif Teknologi IoT

> **Aturan Perubahan:** Setelah ditandatangani pada M2, perubahan pada nama topik, nama medan, satuan, atau tipe data wajib melalui usulan perubahan tertulis yang disetujui perwakilan kedua kelas dan dicatat pada bagian Riwayat Versi.

---

## 1. Pola Topik dan Pengenal

```text
iot5/{tenant}/{device_id}/{kategori}/{subtopik}
```

| Komponen | Nilai / Aturan | Keterangan |
|---|---|---|
| `iot5` | Tetap | Awalan seluruh mata kuliah. |
| `{tenant}` | `kel15` *(sementara, konfirmasi saat M2)* | Huruf kecil, angka, tanda hubung. |
| `{device_id}` | `g15-b01` *(sementara, konfirmasi saat M2)* | Unik per papan ESP32-S3, tidak dipakai ulang. |
| `{kategori}` | `telemetry`, `event`, `ota`, `state` | Tidak boleh ada kategori lain tanpa usulan tertulis. |

### Daftar Topik Lengkap

| Subtopik | Penerbit | QoS | Retained | Laju Maksimum |
|---|---|---:|---|---|
| `telemetry/inference` | 5A | 1 | tidak | `1 pesan/detik` |
| `telemetry/raw` | 5A | 0 | tidak | `5 pesan/detik` *(opsional pada mode replay)* |
| `telemetry/health` | 5A | 1 | tidak | `1 pesan/menit` *(atau `1/30 detik` saat demo)* |
| `event/alarm` | 5A | 1 | tidak | Dipicu kejadian, jeda minimum `10 detik` |
| `ota/status` | 5A | 1 | tidak | Dipicu transisi keadaan mesin OTA |
| `ota/ack` | 5A | 1 | tidak | `1 pesan per potongan` |
| `ota/offer` | 5C | 1 | tidak | Dipicu kampanye OTA |
| `ota/chunk` | 5C | 1 | tidak | `20 pesan/detik` |
| `state/online` | 5A | 1 | **ya** | Saat sambung (`boot`), putus normal (`shutdown`), dan LWT (`will`) |

---

## 2. Medan Muatan Bersama (Wajib di Setiap Pesan JSON UTF-8)

| Medan | Tipe | Keterangan |
|---|---|---|
| `schema_version` | `string` | `"1.0"`. Penerima menolak versi tak dikenal ke surat mati. |
| `device_id` | `string` | Harus sama persis dengan `{device_id}` pada topik. |
| `msg_id` | `string` | Unik per perangkat, format `{device_id}-{kategori}-{seq:09d}`. Kunci deduplikasi QoS 1. |
| `ts` | `string` | Penanda waktu UTC ISO 8601 dengan `Z`, mis. `"2026-12-11T18:30:00Z"`. |
| `ts_sync` | `boolean` | `false` bila jam perangkat belum tersinkronisasi (SNTP). Platform memakai waktu terima saat `false`. |
| `uptime_ms` | `integer` | Lama perangkat hidup dalam milidetik (`>= 0`). |
| `fw_version` | `string` | Versi firmware aktif (SemVer), mis. `"0.1.0"`. |
| `mode` | `string` | `"replay"` atau `"live"`. Kelompok 15 menjalankan `"replay"`. |
| `synthetic` | `boolean` | `true` **hanya** untuk penerbit tiruan (`tools/penerbit_tiruan.py`) dan uji beban; `false` untuk data nyata dari papan. Platform **wajib** mengecualikan `synthetic: true` dari statistik laporan akhir. |

---

## 3. Spesifikasi Muatan per Topik

### 3.1 `telemetry/inference` (Tugas P3 — Regresi Konsentrasi Simultan D3)

Target kontinu yang diprediksi secara simultan (satuan **`ppm`**):
- `etilena_ppm` — perkiraan konsentrasi Etilena (`0 – 20 ppm` pada rentang kampanye D3)
- `metana_ppm` — perkiraan konsentrasi Metana (`0 – 296,67 ppm` pada rentang kampanye D3)

```json
{
  "schema_version": "1.0",
  "device_id": "g15-b01",
  "msg_id": "g15-b01-inf-000000001",
  "ts": "2026-12-11T18:30:00Z",
  "ts_sync": true,
  "uptime_ms": 12500,
  "fw_version": "0.1.0",
  "mode": "replay",
  "synthetic": true,
  "model_id": "P3-v1",
  "model_sha256": "<sha256-berkas-bobot>",
  "tugas": "regresi",
  "label": null,
  "skor": null,
  "nilai": {
    "etilena_ppm": 8.42,
    "metana_ppm": 124.75
  },
  "nilai_satuan": "ppm",
  "latensi_inferensi_us": 280,
  "sumber_cuplikan": "D3:ethylene_methane:win00001"
}
```
*(Contoh di atas bersifat **sintetis/ilustratif** untuk memperagakan format skema.)*

### 3.2 `telemetry/raw`
Opsional pada mode `replay` (tidak menggunakan sensor/ADC fisik). Jika diterbitkan saat uji, memuat medan bersama ditambah `kanal` (array string), `nilai_adc` (array integer, satuan `"LSB"`), `nilai_satuan` (`"LSB"`), `resistansi_kohm` (array float), `suhu_c` (`null`), `kelembapan_rh` (`null`).

### 3.3 `telemetry/health`
Medan tambahan wajib:
- `heap_bebas_byte` (`integer`, byte)
- `rssi_dbm` (`integer`, dBm)
- `reconnect_count` (`integer`)
- `publish_gagal_count` (`integer`)
- `reset_reason` (`string`, mis. `"power_on"`, `"software"`, `"watchdog"`)
- `slot_aktif` (`string`, `"A"` atau `"B"`)

### 3.4 `event/alarm`
Medan tambahan wajib:
- `jenis` (`string`): salah satu dari `"konsentrasi_tinggi"`, `"drift_terdeteksi"`, `"selisih_ekstrem"`, `"sistem_galat"`.
- `tingkat` (`string`): `"info"`, `"peringatan"`, atau `"kritis"`.
- `nilai_pemicu` (`number`, ppm)
- `ambang` (`number`, ppm)
- `pesan` (`string`, maks 128 karakter, hanya karakter ASCII aman; wajib disanitasi platform sebelum masuk templat laporan).

### 3.5 `state/online` (Retained + Last Will and Testament)
- Saat tersambung (retained): `"status": "online"`, `"alasan": "boot"`, `"slot_aktif": "A"`.
- Saat berhenti terkendali (retained): `"status": "offline"`, `"alasan": "shutdown"`, `"slot_aktif": "A"`.
- Pesan wasiat / LWT yang didaftarkan ke broker (retained): `"status": "offline"`, `"alasan": "will"`, `"slot_aktif": "A"`.

---

## 4. Aturan Validasi di Sisi Platform (5C)
- **V1:** Bukan JSON sah → surat mati (`json_tidak_sah`).
- **V2:** `schema_version != "1.0"` → surat mati (`versi_tidak_dikenal`).
- **V3:** Medan wajib hilang → surat mati (`medan_hilang:<nama_medan>`).
- **V4:** `device_id` di muatan berbeda dari `{device_id}` di topik → surat mati (`device_id_tidak_cocok`).
- **V5:** Nilai numerik (`etilena_ppm`, `metana_ppm`, `latensi_inferensi_us`, dll.) gagal dikonversi atau `NaN`/`Inf` → surat mati (`tipe_numerik_tidak_sah`).
- **V6:** Ukuran muatan `> 4096` byte → tolak utuh ke surat mati (`muatan_terlalu_besar`).

---

## 5. Riwayat Versi Kontrak

| Versi | Tanggal | Disetujui oleh | Perubahan |
|---|---|---|---|
| 1.0-draf | 2026-12-11 | 5A (Kel 15: Zakhwal & Guntur) | Draf awal kontrak topik & muatan MQTT v1.0 khusus Tugas P3 (Regresi D3). |
| 1.0 | 2026-12-17 | 5A (Kelompok 15: Zakhwal Bintang, M Guntur R) / 5C (Kelompok 18: Aulia, Sintia, Rafif) | Pembekuan kontrak v1.0 dan verifikasi silang skema JSON pada uji I1 (0 surat mati).|
