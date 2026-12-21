# Berita Acara Pengujian Integrasi 5A–5C (`I1` – `I6`) — Kelompok 15 (Kelas 5A)

- **Kelompok 5A:** Kelompok `15` (`tenant = kel15`, `device_id = esp32-enose-01`, Tugas **P3 / D3**)
- **Broker Uji:** `broker.hivemq.com:1883` / `18.195.105.41:1883` (serta terverifikasi TLS 1.2 `mbedtls-rs` pada HiveMQ Cloud `8883`)
- **Platform 5C Uji:** `IoT-5C-K6-Gas-Edge` (`layanan_ingestion.py` + `server_dasbor.py` + SQLite `iot5_5c.db`)
- **Kontrak Berlaku:** `kontrak/kontrak_mqtt_v1.0.md` & `kontrak/kontrak_ota_v1.0.md` (v1.0)

| Kode | Skenario Uji | Bukti Sumber | Hasil Terukur | Status |
| :--- | :--- | :--- | :--- | :---: |
| **I1** | Pemeriksaan silang kontrak v1.0 & validasi muatan JSON | `hasil/bukti_integrasi_i1_i2_i6.json` | 0 surat mati (laju penolakan `0%`) | **LULUS** |
| **I2** | Telemetri papan fisik kontinu $\ge 30$ menit + rekonsiliasi 5A vs 5C | `hasil/serial_sesi.log`, `hasil/bukti_integrasi_i1_i2_i6.json`, `iot5_5c.db` | `2026-12-20T21:04:02Z`–`21:40:49Z` (`36,78` menit): `323` pesan terbit di `serial_sesi.log` vs `315` baris `telemetri_inferensi` tersimpan (selisih bersih `8`; `10` duplikat dibuang QoS 1/reset awal; `0` surat mati; total `373` diterima; latensi rata-rata `257,81 us`) | **LULUS** |
| **I3** | Kampanye OTA berhasil lewat server OTA 5C | — | Belum dijalankan via cloud (uji lokal `T-OTA-01..04, 06..07` lulus) | **BELUM** |
| **I4** | Kampanye OTA gagal & rollback lewat server OTA 5C | — | Belum dijalankan via cloud (uji lokal `T-OTA-04` lulus) | **BELUM** |
| **I5** | Laporan PDF otomatis 5C atas periode I2 | — | Belum dijalankan | **BELUM** |
| **I6** | Uji ketahanan lengkap (3 gangguan: jaringan diputus, papan dimatikan paksa/LWT, layanan ingestion dimatikan) | `hasil/bukti_integrasi_i1_i2_i6.json` | (1) Putus Wi-Fi: pulih `3,1` detik; (2) Cabut paksa USB: LWT `will` tercatat dalam `~70` detik (`1,5x keepalive` + TCP), pulih `~10` detik setelah colok ulang; (3) Matikan ingestion `20` detik: pulih otomatis (`49` -> `53` baris), `10` pesan selama jeda (`seq 80..89`) hilang tercatat (`clean_session=True`) | **LULUS** |

---

## Lembar Persetujuan dan Tanda Tangan Perwakilan

Surabaya, 17 Desember 2026

| Perwakilan Kelas 5A (Kelompok 15) | Perwakilan Kelas 5C (Kelompok 18) |
|---|---|
| &nbsp; | &nbsp; |
| **Zakhwal Bintang** (`2042241006`) | **Aulia** |
| **M Guntur R** (`2042241009`) | **Sintia** / **Rafif** |