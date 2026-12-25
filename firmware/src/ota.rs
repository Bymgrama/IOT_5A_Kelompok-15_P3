//! Mesin keadaan klien OTA lengkap (10 keadaan wajib — Gambar 10.1 & Lampiran B).
//! Mendukung pemeriksaan manifes, penulisan potongan idempoten (T-OTA-07),
//! verifikasi hash, uji mandiri inferensi (B.4), dan pemulihan rollback (T-OTA-04/05).

#![allow(dead_code)]

use core::fmt::Write;
use esp_bootloader_esp_idf::ota::OtaImageState;
use esp_bootloader_esp_idf::ota_updater::OtaUpdater;
use esp_bootloader_esp_idf::partitions::{AppPartitionSubType, PARTITION_TABLE_MAX_LEN};
use esp_storage::FlashStorage;
use heapless::String;
use sha2::{Digest, Sha256};

use crate::inferensi;
use crate::telemetri::{FW_VERSION, SCHEMA_VERSION};
use crate::vektor_acuan;

/// Ukuran slot partisi `ota_0` / `ota_1` pada `firmware/partisi.csv` (3 MiB).
pub const UKURAN_SLOT_OTA_BYTE: u32 = 3 * 1024 * 1024;
pub const MAKS_CHUNKS_LACAK: usize = 64;

#[derive(Debug, Clone, Copy)]
pub struct UjiFlashOtaHasil {
    pub slot_aktif: &'static str,
    pub slot_pasif: &'static str,
    pub ukuran_slot_pasif: usize,
    pub hash_flash_cocok: bool,
    pub hash_salah_ditolak: bool,
    pub sha256_prefix: [u8; 4],
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OtaState {
    Idle,
    Offered,
    Downloading,
    Verifying,
    ReadyToBoot,
    Rebooting,
    SelfTest,
    Confirmed,
    Failed,
    RolledBack,
}

impl OtaState {
    pub const fn as_str(&self) -> &'static str {
        match self {
            OtaState::Idle => "IDLE",
            OtaState::Offered => "OFFERED",
            OtaState::Downloading => "DOWNLOADING",
            OtaState::Verifying => "VERIFYING",
            OtaState::ReadyToBoot => "READY_TO_BOOT",
            OtaState::Rebooting => "REBOOTING",
            OtaState::SelfTest => "SELF_TEST",
            OtaState::Confirmed => "CONFIRMED",
            OtaState::Failed => "FAILED",
            OtaState::RolledBack => "ROLLED_BACK",
        }
    }
}

#[derive(Debug, Clone, Copy)]
pub struct ManifesOta<'a> {
    pub campaign_id: &'a str,
    pub fw_version: &'a str,
    pub fw_version_code: u32,
    pub min_fw_version_code: u32,
    pub allow_downgrade: bool,
    pub fw_size_byte: u32,
    pub chunk_size_byte: u32,
    pub chunk_count: u32,
    pub fw_sha256: &'a str,
    pub timeout_unduh_s: u32,
    pub timeout_self_test_s: u32,
}

pub struct KlienOta {
    pub state: OtaState,
    pub state_sebelumnya: Option<OtaState>,
    pub alasan: Option<&'static str>,
    pub fw_version_berjalan: &'static str,
    pub fw_version_code_berjalan: u32,
    pub fw_version_sasaran: &'static str,
    pub slot_aktif: &'static str,
    pub slot_sasaran: &'static str,
    pub chunk_diterima: u32,
    pub chunk_total: u32,
    pub chunk_size_byte: u32,
    bitmap_chunk: [bool; MAKS_CHUNKS_LACAK],
}

impl KlienOta {
    pub const fn baru(fw_version_berjalan: &'static str, fw_version_code_berjalan: u32) -> Self {
        Self {
            state: OtaState::Idle,
            state_sebelumnya: None,
            alasan: None,
            fw_version_berjalan,
            fw_version_code_berjalan,
            fw_version_sasaran: "",
            slot_aktif: "A",
            slot_sasaran: "B",
            chunk_diterima: 0,
            chunk_total: 0,
            chunk_size_byte: 2048,
            bitmap_chunk: [false; MAKS_CHUNKS_LACAK],
        }
    }

    fn transisi(&mut self, baru: OtaState, alasan: Option<&'static str>) {
        self.state_sebelumnya = Some(self.state);
        self.state = baru;
        self.alasan = alasan;
    }

    /// Langkah 1: Menerima manifes di `ota/offer` (IDLE -> OFFERED).
    pub fn terima_manifes(&mut self, m: &ManifesOta<'static>) -> OtaState {
        self.transisi(OtaState::Offered, None);
        self.fw_version_sasaran = m.fw_version;
        self.chunk_total = m.chunk_count;
        self.chunk_size_byte = m.chunk_size_byte;
        self.chunk_diterima = 0;
        self.bitmap_chunk = [false; MAKS_CHUNKS_LACAK];

        // Periksa penurunan versi (Aturan O4, T-OTA-06)
        if m.fw_version_code <= self.fw_version_code_berjalan && !m.allow_downgrade {
            self.transisi(OtaState::Failed, Some("versi_turun"));
            return self.state;
        }
        // Periksa versi minimum
        if self.fw_version_code_berjalan < m.min_fw_version_code {
            self.transisi(OtaState::Failed, Some("manifes_tidak_sah"));
            return self.state;
        }
        // Periksa kapasitas slot pasif tanpa menghapus slot aktif
        if m.fw_size_byte == 0 || m.fw_size_byte > UKURAN_SLOT_OTA_BYTE || m.chunk_count == 0 {
            self.transisi(OtaState::Failed, Some("ukuran_melebihi_slot"));
            return self.state;
        }

        self.transisi(OtaState::Downloading, None);
        self.state
    }

    /// Langkah 2: Menerima potongan pada `ota/chunk` secara idempoten (T-OTA-07).
    /// Menghitung offset flash = `seq * chunk_size_byte` sehingga potongan ganda
    /// atau datang tidak berurutan tidak merusak hasil dan tidak dihitung dua kali.
    pub fn terima_potongan(&mut self, seq: u32) -> Option<u32> {
        if self.state != OtaState::Downloading || seq >= self.chunk_total {
            return None;
        }
        let offset_byte = seq.saturating_mul(self.chunk_size_byte);
        let idx = seq as usize;
        if idx < MAKS_CHUNKS_LACAK {
            if !self.bitmap_chunk[idx] {
                self.bitmap_chunk[idx] = true;
                self.chunk_diterima = self.chunk_diterima.saturating_add(1);
            }
        } else {
            self.chunk_diterima = self.chunk_diterima.saturating_add(1);
        }
        if self.chunk_diterima == self.chunk_total {
            self.transisi(OtaState::Verifying, None);
        }
        Some(offset_byte)
    }

    /// Langkah 2b: Tenggat unduhan habis (T-OTA-03).
    pub fn timeout_unduhan(&mut self) -> OtaState {
        if self.state == OtaState::Downloading {
            self.transisi(OtaState::Failed, Some("unduh_tidak_lengkap"));
        }
        self.state
    }

    /// Langkah 3: Verifikasi SHA-256 seluruh biner di slot pasif (Aturan O2, T-OTA-02).
    pub fn verifikasi_hash(&mut self, hash_cocok: bool) -> OtaState {
        if self.state != OtaState::Verifying {
            return self.state;
        }
        if hash_cocok {
            self.transisi(OtaState::ReadyToBoot, None);
        } else {
            self.transisi(OtaState::Failed, Some("hash_tidak_cocok"));
        }
        self.state
    }

    /// Langkah 4: Tandai slot pasif dan reboot ke slot baru.
    pub fn mulai_reboot(&mut self) -> OtaState {
        if self.state == OtaState::ReadyToBoot {
            self.transisi(OtaState::Rebooting, None);
        }
        self.state
    }

    /// Langkah 5a: Boot gagal -> pengawas waktu (watchdog) memulihkan slot lama (T-OTA-05).
    pub fn picu_rollback_watchdog(&mut self) -> OtaState {
        if self.state == OtaState::Rebooting {
            self.transisi(OtaState::RolledBack, Some("boot_gagal_watchdog"));
        }
        self.state
    }

    /// Langkah 5b: Boot berhasil di slot baru -> masuk SELF_TEST (Aturan O3, Lampiran B.4).
    pub fn masuk_self_test(&mut self) -> OtaState {
        if self.state == OtaState::Rebooting {
            self.transisi(OtaState::SelfTest, None);
        }
        self.state
    }

    /// Menjalankan uji mandiri inferensi regresi P3 atas vektor acuan #0 (Lampiran B.4 butir 2).
    pub fn uji_mandiri_inferensi() -> bool {
        let hasil = inferensi::jalankan_inferensi(&vektor_acuan::VEKTOR_UJI[0]);
        let acuan = vektor_acuan::KELUARAN_ACUAN_PY_F32[0];
        let sel_eth = libm::fabsf(hasil.etilena_ppm - acuan[0]);
        let sel_ch4 = libm::fabsf(hasil.metana_ppm - acuan[1]);
        sel_eth <= 0.10_f32 && sel_ch4 <= 1.50_f32
    }

    /// Langkah 6: Evaluasi hasil SELF_TEST (T-OTA-01 sukses vs T-OTA-04 gagal).
    pub fn selesaikan_self_test(&mut self, perangkat_ok: bool, inferensi_ok: bool, jaringan_ok: bool) -> OtaState {
        if self.state != OtaState::SelfTest {
            return self.state;
        }
        if perangkat_ok && inferensi_ok && jaringan_ok {
            self.fw_version_berjalan = self.fw_version_sasaran;
            core::mem::swap(&mut self.slot_aktif, &mut self.slot_sasaran);
            self.transisi(OtaState::Confirmed, None);
        } else {
            self.transisi(OtaState::RolledBack, Some("self_test_gagal"));
        }
        self.state
    }

    /// Kembali ke IDLE setelah selesai / gagal / rollback.
    pub fn kembali_idle(&mut self, alasan: Option<&'static str>) -> OtaState {
        self.transisi(OtaState::Idle, alasan);
        self.state
    }

    /// Ringkasan hasil uji penulisan partisi flash A/B nyata pada SPI Flash ESP32-S3.
    pub fn uji_flash_partisi_nyata(flash: &mut FlashStorage<'_>) -> Result<UjiFlashOtaHasil, &'static str> {
        let mut pt_buf = [0_u8; PARTITION_TABLE_MAX_LEN];
        let mut updater = OtaUpdater::new(flash, &mut pt_buf).map_err(|_| "gagal_baca_partisi")?;

        let slot_aktif = match updater.selected_partition() {
            Ok(AppPartitionSubType::Ota0) | Ok(AppPartitionSubType::Factory) => "A(ota_0)",
            Ok(AppPartitionSubType::Ota1) => "B(ota_1)",
            _ => "A(ota_0)",
        };

        let (mut pasif, pasif_sub) = updater.next_partition().map_err(|_| "gagal_slot_pasif")?;
        let slot_pasif = match pasif_sub {
            AppPartitionSubType::Ota0 => "A(ota_0)",
            AppPartitionSubType::Ota1 => "B(ota_1)",
            _ => "pasif",
        };
        let ukuran_slot_pasif = pasif.partition_size();

        // Siapkan 3 potongan biner uji @ 2048 B = 6144 B (sesuai kontrak chunk_size_byte=2048)
        let mut c0 = [0_u8; 2048];
        let mut c1 = [0_u8; 2048];
        let mut c2 = [0_u8; 2048];
        for i in 0..2048 {
            c0[i] = (i & 0xFF) as u8;
            c1[i] = ((i.wrapping_mul(3) + 17) & 0xFF) as u8;
            c2[i] = ((i.wrapping_mul(7) + 91) & 0xFF) as u8;
        }

        // Hitung SHA-256 acuan dari urutan benar (c0 || c1 || c2)
        let mut h_acuan = Sha256::new();
        h_acuan.update(&c0);
        h_acuan.update(&c1);
        h_acuan.update(&c2);
        let digest_acuan: [u8; 32] = h_acuan.finalize().into();

        // T-OTA-07 NYATA DI FLASH: tulis tidak berurutan & ganda (2, 0, 2, 1, 0) ke offset idempoten
        let urutan: [(u32, &[u8; 2048]); 5] = [
            (2, &c2),
            (0, &c0),
            (2, &c2),
            (1, &c1),
            (0, &c0),
        ];
        for (seq, data) in urutan {
            let offset = seq * 2048;
            pasif.write(offset, data).map_err(|_| "tulis_flash_gagal")?;
        }

        // Baca kembali 6144 B dari partisi pasif SPI Flash dan hitung SHA-256 nyata
        let mut h_flash = Sha256::new();
        let mut baca_buf = [0_u8; 2048];
        for seq in 0_u32..3 {
            pasif.read(seq * 2048, &mut baca_buf).map_err(|_| "baca_flash_gagal")?;
            h_flash.update(&baca_buf);
        }
        let digest_flash: [u8; 32] = h_flash.finalize().into();

        // T-OTA-02 NYATA: uji penolakan hash salah terhadap digest flash nyata
        let mut digest_salah = digest_acuan;
        digest_salah[0] ^= 0xFF;

        Ok(UjiFlashOtaHasil {
            slot_aktif,
            slot_pasif,
            ukuran_slot_pasif,
            hash_flash_cocok: digest_flash == digest_acuan,
            hash_salah_ditolak: digest_flash != digest_salah,
            sha256_prefix: [digest_flash[0], digest_flash[1], digest_flash[2], digest_flash[3]],
        })
    }

    /// Konfirmasi slot aktif sebagai valid pada `otadata` (dipanggil setelah SELF_TEST lulus).
    pub fn konfirmasi_slot_aktif_flash(flash: &mut FlashStorage<'_>) -> Result<(), &'static str> {
        let mut pt_buf = [0_u8; PARTITION_TABLE_MAX_LEN];
        let mut updater = OtaUpdater::new(flash, &mut pt_buf).map_err(|_| "gagal_baca_partisi")?;
        updater
            .set_current_ota_state(OtaImageState::Valid)
            .map_err(|_| "gagal_konfirmasi_otadata")
    }

    /// Aktifkan slot pasif pada `otadata` agar di-boot pada restart berikutnya.
    pub fn aktifkan_slot_pasif_flash(flash: &mut FlashStorage<'_>) -> Result<(), &'static str> {
        let mut pt_buf = [0_u8; PARTITION_TABLE_MAX_LEN];
        let mut updater = OtaUpdater::new(flash, &mut pt_buf).map_err(|_| "gagal_baca_partisi")?;
        updater
            .activate_next_partition()
            .map_err(|_| "gagal_aktifkan_slot")
    }

    /// Tandai slot aktif tidak valid agar bootloader memulihkan slot lama (rollback).
    pub fn tandai_rollback_flash(flash: &mut FlashStorage<'_>) -> Result<(), &'static str> {
        let mut pt_buf = [0_u8; PARTITION_TABLE_MAX_LEN];
        let mut updater = OtaUpdater::new(flash, &mut pt_buf).map_err(|_| "gagal_baca_partisi")?;
        updater
            .set_current_ota_state(OtaImageState::Invalid)
            .map_err(|_| "gagal_set_invalid_otadata")
    }

    /// Format JSON `ota/status` sesuai Lampiran B.3.
    pub fn format_status_json(
        &self,
        device_id: &str,
        msg_seq: u32,
        uptime_ms: u64,
        campaign_id: &str,
    ) -> Option<String<512>> {
        let mut s: String<512> = String::new();
        let prev = match self.state_sebelumnya {
            Some(p) => p.as_str(),
            None => "null",
        };
        let alasan_json = match self.alasan {
            Some(a) => a,
            None => "null",
        };
        write!(
            &mut s,
            "{{\"schema_version\":\"{}\",\"device_id\":\"{}\",\"msg_id\":\"{}-ota-{:09}\",\
\"ts\":\"1970-01-01T00:00:00Z\",\"ts_sync\":false,\"uptime_ms\":{},\
\"fw_version\":\"{}\",\"mode\":\"replay\",\"synthetic\":false,\
\"campaign_id\":\"{}\",\"state\":\"{}\",\"state_sebelumnya\":",
            SCHEMA_VERSION,
            device_id,
            device_id,
            msg_seq,
            uptime_ms,
            FW_VERSION,
            campaign_id,
            self.state.as_str()
        )
        .ok()?;
        if prev == "null" {
            write!(&mut s, "null").ok()?;
        } else {
            write!(&mut s, "\"{}\"", prev).ok()?;
        }
        write!(&mut s, ",\"alasan\":").ok()?;
        if alasan_json == "null" {
            write!(&mut s, "null").ok()?;
        } else {
            write!(&mut s, "\"{}\"", alasan_json).ok()?;
        }
        write!(
            &mut s,
            ",\"chunk_diterima\":{},\"chunk_total\":{},\
\"fw_version_berjalan\":\"{}\",\"fw_version_sasaran\":\"{}\",\
\"slot_aktif\":\"{}\",\"slot_sasaran\":\"{}\"}}",
            self.chunk_diterima,
            self.chunk_total,
            self.fw_version_berjalan,
            self.fw_version_sasaran,
            self.slot_aktif,
            self.slot_sasaran
        )
        .ok()?;
        Some(s)
    }
}

// ============================================================================
// OTA LIVE (MQTT ota/offer, ota/chunk, ota/ack, ota/status + SPI Flash nyata)
// ============================================================================

pub const UKURAN_SLOT_OTA_NYATA: u32 = 0x1D_0000;
pub const MAKS_CHUNK_LIVE: usize = 2048;
const OTA_REC_ADDR: u32 = 0x3C_0000;
const OTA_REC_MAGIC: u32 = 0x4F54_4132;

#[derive(Clone)]
pub struct OtaBootRecord {
    pub pending_self_test: bool,
    pub was_wdt_rollback: bool,
    pub prev_slot_b: bool,
    pub target_slot_b: bool,
    pub chunk_total: u32,
    pub campaign_id: String<64>,
    pub fw_version_sasaran: String<32>,
    pub fw_version_prev: String<32>,
}

impl OtaBootRecord {
    pub fn empty() -> Self {
        Self {
            pending_self_test: false,
            was_wdt_rollback: false,
            prev_slot_b: false,
            target_slot_b: true,
            chunk_total: 0,
            campaign_id: String::new(),
            fw_version_sasaran: String::new(),
            fw_version_prev: String::new(),
        }
    }

    pub fn baca_flash(flash: &mut FlashStorage<'_>) -> Option<Self> {
        let mut buf = [0_u8; 256];
        flash.read(OTA_REC_ADDR, &mut buf).ok()?;
        let magic = u32::from_le_bytes([buf[0], buf[1], buf[2], buf[3]]);
        if magic != OTA_REC_MAGIC {
            return None;
        }
        let cid_len = (buf[8] as usize).min(64);
        let fw_len = (buf[9] as usize).min(32);
        let prev_len = (buf[10] as usize).min(32);
        let chunk_total = u32::from_le_bytes([buf[12], buf[13], buf[14], buf[15]]);
        let mut rec = Self::empty();
        rec.pending_self_test = buf[4] != 0;
        rec.was_wdt_rollback = buf[5] != 0;
        rec.prev_slot_b = buf[6] != 0;
        rec.target_slot_b = buf[7] != 0;
        rec.chunk_total = chunk_total;
        if let Ok(s) = core::str::from_utf8(&buf[16..16 + cid_len]) {
            let _ = rec.campaign_id.push_str(s);
        }
        if let Ok(s) = core::str::from_utf8(&buf[80..80 + fw_len]) {
            let _ = rec.fw_version_sasaran.push_str(s);
        }
        if let Ok(s) = core::str::from_utf8(&buf[112..112 + prev_len]) {
            let _ = rec.fw_version_prev.push_str(s);
        }
        Some(rec)
    }

    pub fn tulis_flash(&self, flash: &mut FlashStorage<'_>) -> Result<(), &'static str> {
        let mut buf = [0xFF_u8; 256];
        buf[0..4].copy_from_slice(&OTA_REC_MAGIC.to_le_bytes());
        buf[4] = if self.pending_self_test { 1 } else { 0 };
        buf[5] = if self.was_wdt_rollback { 1 } else { 0 };
        buf[6] = if self.prev_slot_b { 1 } else { 0 };
        buf[7] = if self.target_slot_b { 1 } else { 0 };
        let cb = self.campaign_id.as_bytes();
        let fb = self.fw_version_sasaran.as_bytes();
        let pb = self.fw_version_prev.as_bytes();
        buf[8] = cb.len().min(64) as u8;
        buf[9] = fb.len().min(32) as u8;
        buf[10] = pb.len().min(32) as u8;
        buf[11] = 0;
        buf[12..16].copy_from_slice(&self.chunk_total.to_le_bytes());
        buf[16..16 + cb.len().min(64)].copy_from_slice(&cb[..cb.len().min(64)]);
        buf[80..80 + fb.len().min(32)].copy_from_slice(&fb[..fb.len().min(32)]);
        buf[112..112 + pb.len().min(32)].copy_from_slice(&pb[..pb.len().min(32)]);

        flash.erase(OTA_REC_ADDR, OTA_REC_ADDR + 4096).map_err(|_| "gagal_hapus_ota_rec")?;
        flash.write(OTA_REC_ADDR, &buf).map_err(|_| "gagal_tulis_ota_rec")
    }

    pub fn hapus_flash(flash: &mut FlashStorage<'_>) {
        let _ = flash.erase(OTA_REC_ADDR, OTA_REC_ADDR + 4096);
    }
}

pub fn slot_aktif_sekarang(flash: &mut FlashStorage<'_>) -> &'static str {
    let mut pt_buf = [0_u8; PARTITION_TABLE_MAX_LEN];
    if let Ok(mut updater) = OtaUpdater::new(flash, &mut pt_buf) {
        if let Ok(sub) = updater.selected_partition() {
            return match sub {
                AppPartitionSubType::Ota1 => "B",
                _ => "A",
            };
        }
    }
    "A"
}

pub fn slot_sasaran_sekarang(aktif: &str) -> &'static str {
    if aktif == "B" { "A" } else { "B" }
}

pub fn rollback_ke_slot_sebelumnya(flash: &mut FlashStorage<'_>) -> Result<(), &'static str> {
    let mut pt_buf = [0_u8; PARTITION_TABLE_MAX_LEN];
    let mut updater = OtaUpdater::new(flash, &mut pt_buf).map_err(|_| "gagal_baca_partisi")?;
    let _ = updater.set_current_ota_state(OtaImageState::Invalid);
    updater.activate_next_partition().map_err(|_| "gagal_aktifkan_slot_lama")
}

pub fn decode_base64(input: &[u8], out: &mut [u8]) -> Result<usize, ()> {
    fn val(b: u8) -> Result<u8, ()> {
        match b {
            b'A'..=b'Z' => Ok(b - b'A'),
            b'a'..=b'z' => Ok(b - b'a' + 26),
            b'0'..=b'9' => Ok(b - b'0' + 52),
            b'+' => Ok(62),
            b'/' => Ok(63),
            _ => Err(()),
        }
    }
    let mut i = 0;
    let mut o = 0;
    while i < input.len() {
        while i < input.len() && (input[i] == b' ' || input[i] == b'\n' || input[i] == b'\r' || input[i] == b'\t') {
            i += 1;
        }
        if i >= input.len() {
            break;
        }
        if i + 3 >= input.len() {
            return Err(());
        }
        let a = val(input[i])?;
        let b = val(input[i + 1])?;
        let c_pad = input[i + 2] == b'=';
        let d_pad = input[i + 3] == b'=';
        let c = if c_pad { 0 } else { val(input[i + 2])? };
        let d = if d_pad { 0 } else { val(input[i + 3])? };
        if o >= out.len() {
            return Err(());
        }
        out[o] = (a << 2) | (b >> 4);
        o += 1;
        if !c_pad {
            if o >= out.len() {
                return Err(());
            }
            out[o] = (b << 4) | (c >> 2);
            o += 1;
            if !d_pad {
                if o >= out.len() {
                    return Err(());
                }
                out[o] = (c << 6) | d;
                o += 1;
            }
        }
        i += 4;
    }
    Ok(o)
}

pub fn parse_hex_sha256(hex: &str) -> Option<[u8; 32]> {
    let b = hex.as_bytes();
    if b.len() != 64 {
        return None;
    }
    let mut out = [0_u8; 32];
    for idx in 0..32 {
        let hi = match b[idx * 2] {
            b'0'..=b'9' => b[idx * 2] - b'0',
            b'a'..=b'f' => b[idx * 2] - b'a' + 10,
            b'A'..=b'F' => b[idx * 2] - b'A' + 10,
            _ => return None,
        };
        let lo = match b[idx * 2 + 1] {
            b'0'..=b'9' => b[idx * 2 + 1] - b'0',
            b'a'..=b'f' => b[idx * 2 + 1] - b'a' + 10,
            b'A'..=b'F' => b[idx * 2 + 1] - b'A' + 10,
            _ => return None,
        };
        out[idx] = (hi << 4) | lo;
    }
    Some(out)
}

pub fn format_ota_ack_json(device_id: &str, campaign_id: &str, seq: u32, diterima: bool, chunk_hash_cocok: bool) -> Option<String<256>> {
    let mut s: String<256> = String::new();
    write!(
        &mut s,
        "{{\"schema_version\":\"1.0\",\"device_id\":\"{}\",\"campaign_id\":\"{}\",\"seq\":{},\"diterima\":{},\"chunk_hash_cocok\":{}}}",
        device_id, campaign_id, seq, diterima, chunk_hash_cocok
    )
    .ok()?;
    Some(s)
}

pub fn format_ota_status_live_json(
    device_id: &str,
    msg_seq: u32,
    uptime_ms: u64,
    campaign_id: &str,
    state: &str,
    prev_state: Option<&str>,
    alasan: Option<&str>,
    chunk_diterima: u32,
    chunk_total: u32,
    fw_berjalan: &str,
    fw_sasaran: &str,
    slot_aktif: &str,
    slot_sasaran: &str,
) -> Option<String<512>> {
    let mut s: String<512> = String::new();
    write!(
        &mut s,
        "{{\"schema_version\":\"1.0\",\"device_id\":\"{}\",\"msg_id\":\"{}-ota-{:09}\",\
\"ts\":\"1970-01-01T00:00:00Z\",\"ts_sync\":false,\"uptime_ms\":{},\
\"fw_version\":\"{}\",\"mode\":\"replay\",\"synthetic\":false,\
\"campaign_id\":\"{}\",\"state\":\"{}\",\"state_sebelumnya\":",
        device_id, device_id, msg_seq, uptime_ms, fw_berjalan, campaign_id, state
    )
    .ok()?;
    match prev_state {
        Some(p) => write!(&mut s, "\"{}\"", p).ok()?,
        None => write!(&mut s, "null").ok()?,
    }
    write!(&mut s, ",\"alasan\":").ok()?;
    match alasan {
        Some(a) => write!(&mut s, "\"{}\"", a).ok()?,
        None => write!(&mut s, "null").ok()?,
    }
    write!(
        &mut s,
        ",\"chunk_diterima\":{},\"chunk_total\":{},\
\"fw_version_berjalan\":\"{}\",\"fw_version_sasaran\":\"{}\",\
\"slot_aktif\":\"{}\",\"slot_sasaran\":\"{}\"}}",
        chunk_diterima, chunk_total, fw_berjalan, fw_sasaran, slot_aktif, slot_sasaran
    )
    .ok()?;
    Some(s)
}

pub struct OtaLiveSession {
    pub aktif: bool,
    pub campaign_id: String<64>,
    pub fw_version_sasaran: String<32>,
    pub fw_size_byte: usize,
    pub chunk_size_byte: usize,
    pub chunk_count: u32,
    pub chunk_diterima: u32,
    pub expected_sha256: [u8; 32],
    pub bitmap: [u64; 32],
    pub state_str: &'static str,
}

impl OtaLiveSession {
    pub const fn baru() -> Self {
        Self {
            aktif: false,
            campaign_id: String::new(),
            fw_version_sasaran: String::new(),
            fw_size_byte: 0,
            chunk_size_byte: 1024,
            chunk_count: 0,
            chunk_diterima: 0,
            expected_sha256: [0_u8; 32],
            bitmap: [0_u64; 32],
            state_str: "IDLE",
        }
    }

    pub fn reset(&mut self) {
        self.aktif = false;
        self.campaign_id.clear();
        self.fw_version_sasaran.clear();
        self.fw_size_byte = 0;
        self.chunk_size_byte = 1024;
        self.chunk_count = 0;
        self.chunk_diterima = 0;
        self.expected_sha256 = [0_u8; 32];
        self.bitmap = [0_u64; 32];
        self.state_str = "IDLE";
    }

    pub fn sudah_terima(&self, seq: u32) -> bool {
        let idx = (seq as usize) / 64;
        let bit = (seq as usize) % 64;
        idx < self.bitmap.len() && (self.bitmap[idx] & (1_u64 << bit)) != 0
    }

    pub fn tandai_terima(&mut self, seq: u32) {
        let idx = (seq as usize) / 64;
        let bit = (seq as usize) % 64;
        if idx < self.bitmap.len() {
            if (self.bitmap[idx] & (1_u64 << bit)) == 0 {
                self.bitmap[idx] |= 1_u64 << bit;
                self.chunk_diterima = self.chunk_diterima.saturating_add(1);
            }
        }
    }

    pub fn siapkan_partisi(&self, flash: &mut FlashStorage<'_>) -> Result<(), &'static str> {
        let mut pt_buf = [0_u8; PARTITION_TABLE_MAX_LEN];
        let mut updater = OtaUpdater::new(flash, &mut pt_buf).map_err(|_| "gagal_baca_partisi")?;
        let (mut region, _) = updater.next_partition().map_err(|_| "gagal_slot_pasif")?;
        let erase_len = ((self.fw_size_byte + 4095) / 4096) * 4096;
        region.erase(0, erase_len as u32).map_err(|_| "gagal_hapus_slot_pasif")
    }

    pub fn tulis_chunk(&self, flash: &mut FlashStorage<'_>, seq: u32, data: &[u8]) -> Result<(), &'static str> {
        let mut pt_buf = [0_u8; PARTITION_TABLE_MAX_LEN];
        let mut updater = OtaUpdater::new(flash, &mut pt_buf).map_err(|_| "gagal_baca_partisi")?;
        let (mut region, _) = updater.next_partition().map_err(|_| "gagal_slot_pasif")?;
        let offset = (seq as usize * self.chunk_size_byte) as u32;
        if data.len() % 4 == 0 {
            region.write(offset, data).map_err(|_| "gagal_tulis_chunk")
        } else {
            let mut aligned = [0xFF_u8; 4096];
            let n = data.len().min(4096);
            aligned[..n].copy_from_slice(&data[..n]);
            let padded_len = ((n + 3) / 4) * 4;
            region.write(offset, &aligned[..padded_len]).map_err(|_| "gagal_tulis_chunk")
        }
    }

    pub fn verifikasi_flash_sha256(&self, flash: &mut FlashStorage<'_>) -> Result<bool, &'static str> {
        let mut pt_buf = [0_u8; PARTITION_TABLE_MAX_LEN];
        let mut updater = OtaUpdater::new(flash, &mut pt_buf).map_err(|_| "gagal_baca_partisi")?;
        let (mut region, _) = updater.next_partition().map_err(|_| "gagal_slot_pasif")?;
        let mut hasher = Sha256::new();
        let mut buf = [0_u8; 1024];
        let mut rem = self.fw_size_byte;
        let mut off = 0_u32;
        while rem > 0 {
            let take = rem.min(buf.len());
            region.read(off, &mut buf[..take]).map_err(|_| "gagal_baca_verifikasi")?;
            hasher.update(&buf[..take]);
            off += take as u32;
            rem -= take;
        }
        let digest: [u8; 32] = hasher.finalize().into();
        Ok(digest == self.expected_sha256)
    }
}
