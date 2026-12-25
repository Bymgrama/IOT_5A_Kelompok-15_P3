//! Modul penyusunan muatan telemetri JSON Tugas P3 sesuai `kontrak/kontrak_mqtt_v1.0.md`
//! (Lampiran A, Bagian 9, bukti T-MQTT-01, T-MQTT-02, T-MQTT-05).

#![allow(dead_code)]

use core::fmt::Write;
use heapless::String;

use crate::inferensi::HasilInferensi;
use crate::model::{MODEL_ID, MODEL_SHA256};

pub const SCHEMA_VERSION: &str = "1.0";
pub const FW_VERSION: &str = match option_env!("OTA_FW_VERSION") {
    Some(v) => v,
    None => env!("CARGO_PKG_VERSION"),
};
pub const MAX_PAYLOAD_BYTES: usize = 4096;

pub const fn fw_version_code() -> u32 {
    match option_env!("OTA_FW_VERSION_CODE") {
        Some(s) => {
            let b = s.as_bytes();
            let mut v: u32 = 0;
            let mut i = 0;
            while i < b.len() {
                if b[i] >= b'0' && b[i] <= b'9' {
                    v = v * 10 + (b[i] - b'0') as u32;
                }
                i += 1;
            }
            if v == 0 { 1 } else { v }
        }
        None => 1,
    }
}

/// Pembatas laju publikasi di sisi perangkat (Aturan M6, bukti T-MQTT-02).
pub struct PembatasLaju {
    interval_min_ms: u64,
    terakhir_ms: Option<u64>,
    jumlah_ditahan: u32,
}

impl PembatasLaju {
    pub const fn baru(interval_min_ms: u64) -> Self {
        Self {
            interval_min_ms,
            terakhir_ms: None,
            jumlah_ditahan: 0,
        }
    }

    pub fn boleh_terbit(&mut self, sekarang_ms: u64) -> bool {
        match self.terakhir_ms {
            None => {
                self.terakhir_ms = Some(sekarang_ms);
                true
            }
            Some(prev) if sekarang_ms.saturating_sub(prev) >= self.interval_min_ms => {
                self.terakhir_ms = Some(sekarang_ms);
                true
            }
            Some(_) => {
                self.jumlah_ditahan = self.jumlah_ditahan.saturating_add(1);
                false
            }
        }
    }

    pub fn jumlah_ditahan(&self) -> u32 {
        self.jumlah_ditahan
    }
}

/// Menyusun muatan JSON `telemetry/inference` Tugas P3 (regresi, mode `replay`, `synthetic: false`).
/// Bila jam belum tersinkronisasi (`ts_sync = false`), perangkat menandai jujur (T-MQTT-05).
pub fn buat_muatan_inference(
    device_id: &str,
    seq: u32,
    uptime_ms: u64,
    ts_utc: &str,
    ts_sync: bool,
    hasil: &HasilInferensi,
    latensi_us: u64,
    sumber_cuplikan: &str,
) -> Option<String<1024>> {
    let mut s: String<1024> = String::new();
    write!(
        &mut s,
        "{{\"schema_version\":\"{}\",\"device_id\":\"{}\",\"msg_id\":\"{}-inf-{:09}\",\
\"ts\":\"{}\",\"ts_sync\":{},\"uptime_ms\":{},\"fw_version\":\"{}\",\
\"mode\":\"replay\",\"synthetic\":false,\
\"model_id\":\"{}\",\"model_sha256\":\"{}\",\"tugas\":\"regresi\",\
\"label\":\"etilena_metana\",\"skor\":[{:.4},{:.4}],\
\"nilai\":{{\"etilena_ppm\":{:.4},\"metana_ppm\":{:.4},\"ethylene_ppm\":{:.4},\"methane_ppm\":{:.4}}},\"nilai_satuan\":\"ppm\",\
\"latensi_inferensi_us\":{},\"sumber_cuplikan\":\"{}\"}}",
        SCHEMA_VERSION,
        device_id,
        device_id,
        seq,
        ts_utc,
        ts_sync,
        uptime_ms,
        FW_VERSION,
        MODEL_ID,
        MODEL_SHA256,
        hasil.etilena_ppm,
        hasil.metana_ppm,
        hasil.etilena_ppm,
        hasil.metana_ppm,
        hasil.etilena_ppm,
        hasil.metana_ppm,
        latensi_us,
        sumber_cuplikan
    )
    .ok()?;
    if s.len() <= MAX_PAYLOAD_BYTES {
        Some(s)
    } else {
        None
    }
}

/// Menyusun muatan JSON `state/online` (dipakai untuk `boot`, `shutdown`, dan LWT `will`).
pub fn buat_muatan_online(
    device_id: &str,
    seq: u32,
    uptime_ms: u64,
    ts_utc: &str,
    ts_sync: bool,
    status: &str,
    alasan: &str,
    slot_aktif: &str,
) -> Option<String<512>> {
    let mut s: String<512> = String::new();
    write!(
        &mut s,
        "{{\"schema_version\":\"{}\",\"device_id\":\"{}\",\"msg_id\":\"{}-state-{:09}\",\
\"ts\":\"{}\",\"ts_sync\":{},\"uptime_ms\":{},\"fw_version\":\"{}\",\
\"mode\":\"replay\",\"synthetic\":false,\
\"status\":\"{}\",\"alasan\":\"{}\",\"slot_aktif\":\"{}\"}}",
        SCHEMA_VERSION,
        device_id,
        device_id,
        seq,
        ts_utc,
        ts_sync,
        uptime_ms,
        FW_VERSION,
        status,
        alasan,
        slot_aktif
    )
    .ok()?;
    Some(s)
}

/// Menyusun muatan JSON `telemetry/health`.
pub fn buat_muatan_health(
    device_id: &str,
    seq: u32,
    uptime_ms: u64,
    ts_utc: &str,
    ts_sync: bool,
    heap_bebas: u32,
    rssi_dbm: i32,
    reconnect_count: u32,
    publish_gagal: u32,
    reset_reason: &str,
    slot_aktif: &str,
) -> Option<String<512>> {
    let mut s: String<512> = String::new();
    write!(
        &mut s,
        "{{\"schema_version\":\"{}\",\"device_id\":\"{}\",\"msg_id\":\"{}-hlth-{:09}\",\
\"ts\":\"{}\",\"ts_sync\":{},\"uptime_ms\":{},\"fw_version\":\"{}\",\
\"mode\":\"replay\",\"synthetic\":false,\
\"heap_bebas_byte\":{},\"rssi_dbm\":{},\"reconnect_count\":{},\
\"publish_gagal_count\":{},\"reset_reason\":\"{}\",\"slot_aktif\":\"{}\"}}",
        SCHEMA_VERSION,
        device_id,
        device_id,
        seq,
        ts_utc,
        ts_sync,
        uptime_ms,
        FW_VERSION,
        heap_bebas,
        rssi_dbm,
        reconnect_count,
        publish_gagal,
        reset_reason,
        slot_aktif
    )
    .ok()?;
    Some(s)
}
