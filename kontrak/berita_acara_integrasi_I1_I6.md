# Berita Acara Pengujian Integrasi 5A–5C (`I1` – `I6`) — Kelompok 15 (Kelas 5A)

- **Kelompok 5A:** Kelompok `15` (`tenant = kel15`, `device_id = esp32-enose-01`, Tugas **P3 / D3**)
- **Broker Uji:** `broker.hivemq.com:1883` (juga diverifikasi TLS 1.2 ke HiveMQ Cloud `8883`)
- **Platform 5C Uji:** `IoT-5C-K6-Gas-Edge` (`layanan_ingestion.py` + `server_dasbor.py` + SQLite `iot5_5c.db`)
- **Kontrak Berlaku:** `kontrak/kontrak_mqtt_v1.0.md` & `kontrak/kontrak_ota_v1.0.md` (v1.0)

| Kode | Skenario Uji | Bukti Sumber | Hasil Terukur | Status |
| :--- | :--- | :--- | :--- | :---: |
| **I1** | Pemeriksaan silang kontrak v1.0 & validasi muatan JSON | `hasil/bukti_integrasi_i1_i2_i6.json` | 0 surat mati (laju penolakan `0%`) | **LULUS** |
| **I2** | Telemetri papan fisik kontinu $\ge 30$ menit | `hasil/bukti_integrasi_i1_i2_i6.json`, `iot5_5c.db` | `2026-12-17T16:20:01Z`–`16:51:52Z` (`31,85` menit), `371` baris `telemetri_inferensi`, `61` `telemetri_health`, `435` diterima, `0` ditolak, latensi rata-rata `256,27 us` | **LULUS** |
| **I3** | Kampanye OTA berhasil lewat server OTA 5C | — | Belum dijalankan via cloud (uji lokal `T-OTA-01..07` lulus) | **BELUM** |
| **I4** | Kampanye OTA gagal & rollback lewat server OTA 5C | — | Belum dijalankan via cloud (uji lokal `T-OTA-04..05` lulus) | **BELUM** |
| **I5** | Laporan PDF otomatis 5C atas periode I2 | — | Belum dijalankan | **BELUM** |
| **I6** | Uji ketahanan (putus Wi-Fi/hotspot + LWT + pemulihan) | `hasil/bukti_integrasi_i1_i2_i6.json` | LWT `will` tercatat di dasbor D1; setelah hotspot `Ujicoba` menyala kembali (`23:52:49 WIB`), papan pulih otomatis dan kembali menerbitkan telemetri dalam `3,1` detik | **LULUS** |
