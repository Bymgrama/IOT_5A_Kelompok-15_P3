//! Modul jaringan Wi-Fi + DHCP + TCP + Klien MQTT 3.1.1 nyata (`no_std` + Embassy).
//!
//! Menggunakan:
//! - `esp-radio 1.0.0-beta.1` (Wi-Fi STA)
//! - `embassy-net 0.9.1` (DHCPv4 + TCP socket)
//! - Injeksi kredensial build-time dari `../.env` lewat `build.rs` (Bagian 17.1: nol rahasia di repo).

#![allow(dead_code)]

use core::fmt::Write as _;
use core::hint::black_box;
use core::net::Ipv4Addr;

use embassy_executor::Spawner;
use embassy_net::dns::DnsQueryType;
use embassy_net::tcp::TcpSocket;
use embassy_net::{Config as NetConfig, Runner, Stack, StackResources};
use embassy_time::{with_timeout, Duration, Timer};
use embedded_io_async::{Read as AsyncRead, Write as AsyncWrite};
use mbedtls_rs::{AuthMode, ClientSessionConfig, Session, SessionConfig, Tls, TlsVersion};
use tinyrlibc as _;
use esp_hal::peripherals::WIFI;
use esp_hal::rng::Rng;
use esp_hal::time::Instant;
use esp_println::println;
use esp_radio::wifi::sta::StationConfig;
use esp_radio::wifi::{AuthenticationMethodConfig, Config as WifiConfig, Interface, WifiController};
use esp_storage::FlashStorage;
use heapless::{String, Vec};
use sha2::{Digest, Sha256};
use static_cell::StaticCell;

use crate::akuisisi::SumberReplay;
use crate::inferensi;
use crate::ota::{
    decode_base64, format_ota_ack_json, format_ota_status_live_json, parse_hex_sha256,
    rollback_ke_slot_sebelumnya, slot_aktif_sekarang, slot_sasaran_sekarang, KlienOta,
    OtaBootRecord, OtaLiveSession, MAKS_CHUNK_LIVE, UKURAN_SLOT_OTA_NYATA,
};
use crate::telemetri::{
    buat_muatan_health, buat_muatan_inference, buat_muatan_online, fw_version_code, PembatasLaju,
    FW_VERSION,
};

pub const MQTT_TENANT: &str = match option_env!("MQTT_TENANT") {
    Some(v) => v,
    None => "kel15",
};

pub const MQTT_DEVICE_ID: &str = match option_env!("MQTT_DEVICE_ID") {
    Some(v) => v,
    None => "g15-b01",
};

pub const WIFI_SSID: Option<&str> = option_env!("WIFI_SSID");
pub const WIFI_PASSWORD: Option<&str> = option_env!("WIFI_PASSWORD");
pub const MQTT_BROKER_HOST: Option<&str> = option_env!("MQTT_BROKER_HOST");
pub const MQTT_BROKER_PORT_STR: Option<&str> = option_env!("MQTT_BROKER_PORT");
pub const MQTT_USERNAME: Option<&str> = option_env!("MQTT_USERNAME");
pub const MQTT_PASSWORD: Option<&str> = option_env!("MQTT_PASSWORD");

static STACK_RESOURCES: StaticCell<StackResources<4>> = StaticCell::new();

static TLS_RNG: StaticCell<EspRng> = StaticCell::new();

struct EspRng(Rng);

impl rand_core::TryRng for EspRng {
    type Error = core::convert::Infallible;

    fn try_next_u32(&mut self) -> Result<u32, Self::Error> {
        Ok(self.0.random())
    }
    fn try_next_u64(&mut self) -> Result<u64, Self::Error> {
        Ok(((self.0.random() as u64) << 32) | (self.0.random() as u64))
    }
    fn try_fill_bytes(&mut self, dest: &mut [u8]) -> Result<(), Self::Error> {
        self.0.read(dest);
        Ok(())
    }
}

impl rand_core::TryCryptoRng for EspRng {}

fn tulis_remaining_length<const N: usize>(buf: &mut Vec<u8, N>, mut len: usize) -> bool {
    loop {
        let mut byte = (len % 128) as u8;
        len /= 128;
        if len > 0 {
            byte |= 0x80;
        }
        if buf.push(byte).is_err() {
            return false;
        }
        if len == 0 {
            return true;
        }
    }
}

fn tulis_str_utf8<const N: usize>(buf: &mut Vec<u8, N>, s: &[u8]) -> bool {
    let n = s.len();
    if n > u16::MAX as usize {
        return false;
    }
    buf.push((n >> 8) as u8).is_ok()
        && buf.push((n & 0xFF) as u8).is_ok()
        && buf.extend_from_slice(s).is_ok()
}

/// Membangun paket MQTT 3.1.1 `CONNECT` dengan LWT `state/online` (QoS 1, retained)
/// serta opsional username & password (Bagian 9.4 & 9.5, T-MQTT-03).
pub fn buat_paket_connect_lwt(
    client_id: &str,
    will_topic: &str,
    will_payload: &[u8],
    keepalive_s: u16,
) -> Option<Vec<u8, 1024>> {
    buat_paket_connect_auth(
        client_id,
        will_topic,
        will_payload,
        keepalive_s,
        MQTT_USERNAME,
        MQTT_PASSWORD,
    )
}

pub fn buat_paket_connect_auth(
    client_id: &str,
    will_topic: &str,
    will_payload: &[u8],
    keepalive_s: u16,
    username: Option<&str>,
    password: Option<&str>,
) -> Option<Vec<u8, 1024>> {
    let mut body: Vec<u8, 1000> = Vec::new();
    if !tulis_str_utf8(&mut body, b"MQTT") {
        return None;
    }
    body.push(0x04).ok()?; // MQTT 3.1.1

    // CleanSession(0x02) | WillFlag(0x04) | WillQoS1(0x08) | WillRetain(0x20) = 0x2E
    let mut flags: u8 = 0x2E;
    if username.is_some() {
        flags |= 0x80;
        if password.is_some() {
            flags |= 0x40;
        }
    }
    body.push(flags).ok()?;
    body.push((keepalive_s >> 8) as u8).ok()?;
    body.push((keepalive_s & 0xFF) as u8).ok()?;

    if !tulis_str_utf8(&mut body, client_id.as_bytes()) {
        return None;
    }
    if !tulis_str_utf8(&mut body, will_topic.as_bytes()) {
        return None;
    }
    if !tulis_str_utf8(&mut body, will_payload) {
        return None;
    }
    if let Some(u) = username {
        if !tulis_str_utf8(&mut body, u.as_bytes()) {
            return None;
        }
        if let Some(p) = password {
            if !tulis_str_utf8(&mut body, p.as_bytes()) {
                return None;
            }
        }
    }

    let mut pkt: Vec<u8, 1024> = Vec::new();
    pkt.push(0x10).ok()?; // CONNECT
    if !tulis_remaining_length(&mut pkt, body.len()) {
        return None;
    }
    pkt.extend_from_slice(&body).ok()?;
    Some(pkt)
}

/// Membangun paket MQTT 3.1.1 `PUBLISH` (QoS 0 atau QoS 1, opsional retained).
pub fn buat_paket_publish(
    topic: &str,
    payload: &[u8],
    qos: u8,
    retained: bool,
    packet_id: u16,
) -> Option<Vec<u8, 1536>> {
    let mut body: Vec<u8, 1500> = Vec::new();
    if !tulis_str_utf8(&mut body, topic.as_bytes()) {
        return None;
    }
    if qos == 1 {
        body.push((packet_id >> 8) as u8).ok()?;
        body.push((packet_id & 0xFF) as u8).ok()?;
    }
    body.extend_from_slice(payload).ok()?;

    let mut flags: u8 = 0x30;
    if qos == 1 {
        flags |= 0x02;
    }
    if retained {
        flags |= 0x01;
    }

    let mut pkt: Vec<u8, 1536> = Vec::new();
    pkt.push(flags).ok()?;
    if !tulis_remaining_length(&mut pkt, body.len()) {
        return None;
    }
    pkt.extend_from_slice(&body).ok()?;
    Some(pkt)
}

/// Membangun paket MQTT 3.1.1 `SUBSCRIBE` (QoS 1) untuk satu filter topik.
pub fn buat_paket_subscribe(topic_filter: &str, packet_id: u16) -> Option<Vec<u8, 256>> {
    let mut body: Vec<u8, 240> = Vec::new();
    body.push((packet_id >> 8) as u8).ok()?;
    body.push((packet_id & 0xFF) as u8).ok()?;
    if !tulis_str_utf8(&mut body, topic_filter.as_bytes()) {
        return None;
    }
    body.push(0x01).ok()?; // Requested QoS 1

    let mut pkt: Vec<u8, 256> = Vec::new();
    pkt.push(0x82).ok()?; // SUBSCRIBE
    if !tulis_remaining_length(&mut pkt, body.len()) {
        return None;
    }
    pkt.extend_from_slice(&body).ok()?;
    Some(pkt)
}

pub const PAKET_PINGREQ: [u8; 2] = [0xC0, 0x00];

fn parse_ipv4(s: &str) -> Option<Ipv4Addr> {
    let mut octets = [0_u8; 4];
    let mut idx = 0;
    for part in s.split('.') {
        if idx >= 4 {
            return None;
        }
        octets[idx] = part.parse::<u8>().ok()?;
        idx += 1;
    }
    if idx == 4 {
        Some(Ipv4Addr::new(octets[0], octets[1], octets[2], octets[3]))
    } else {
        None
    }
}

fn parse_port() -> u16 {
    MQTT_BROKER_PORT_STR
        .and_then(|s| s.parse::<u16>().ok())
        .unwrap_or(1883)
}

#[embassy_executor::task]
async fn net_runner_task(mut runner: Runner<'static, Interface>) {
    runner.run().await;
}

#[embassy_executor::task]
async fn wifi_connection_task(mut controller: WifiController<'static>, ssid: &'static str, pass: Option<&'static str>) {
    loop {
        let auth = match pass {
            Some(p) if !p.is_empty() => match p.try_into() {
                Ok(pw) => AuthenticationMethodConfig::Wpa2Personal(pw),
                Err(_) => {
                    println!("[WIFI] Format password tidak valid.");
                    Timer::after(Duration::from_secs(10)).await;
                    continue;
                }
            },
            _ => AuthenticationMethodConfig::Open,
        };

        let Ok(ssid_val) = ssid.try_into() else {
            println!("[WIFI] Format SSID tidak valid.");
            Timer::after(Duration::from_secs(10)).await;
            return;
        };

        let cfg = WifiConfig::Station(
            StationConfig::default()
                .with_ssid(ssid_val)
                .with_authentication(auth),
        );
        if let Err(e) = controller.set_config(&cfg) {
            println!("[WIFI] Gagal set_config: {:?}", e);
            Timer::after(Duration::from_secs(5)).await;
            continue;
        }

        println!("[WIFI] Menyambung ke SSID '{}' ...", ssid);
        match controller.connect_async().await {
            Ok(_) => {
                println!("[WIFI] Tersambung! Memantau status sambungan...");
                let _ = controller.wait_for_disconnect_async().await;
                println!("[WIFI] Sambungan terputus, mencoba ulang dalam 5 detik...");
            }
            Err(e) => {
                println!("[WIFI] Gagal tersambung: {:?}, coba lagi 5 detik...", e);
            }
        }
        Timer::after(Duration::from_secs(5)).await;
    }
}

async fn kirim_semua<W: AsyncWrite>(io: &mut W, data: &[u8]) -> Result<(), ()> {
    let mut pos = 0;
    while pos < data.len() {
        match io.write(&data[pos..]).await {
            Ok(0) => return Err(()),
            Ok(n) => pos += n,
            Err(_) => return Err(()),
        }
    }
    io.flush().await.map_err(|_| ())
}

fn json_find_key<'a>(json: &'a str, key: &str) -> Option<&'a str> {
    let kb = key.as_bytes();
    let jb = json.as_bytes();
    let mut i = 0;
    while i + kb.len() + 2 < jb.len() {
        if jb[i] == b'"'
            && jb[i + 1..].starts_with(kb)
            && jb[i + 1 + kb.len()] == b'"'
        {
            let mut j = i + 2 + kb.len();
            while j < jb.len() && (jb[j] == b' ' || jb[j] == b'\t' || jb[j] == b'\r' || jb[j] == b'\n') {
                j += 1;
            }
            if j < jb.len() && jb[j] == b':' {
                j += 1;
                while j < jb.len() && (jb[j] == b' ' || jb[j] == b'\t' || jb[j] == b'\r' || jb[j] == b'\n') {
                    j += 1;
                }
                return Some(&json[j..]);
            }
        }
        i += 1;
    }
    None
}

fn json_str<'a>(json: &'a str, key: &str) -> Option<&'a str> {
    let rest = json_find_key(json, key)?;
    let rb = rest.as_bytes();
    if rb.first().copied() != Some(b'"') {
        return None;
    }
    let mut i = 1;
    while i < rb.len() {
        if rb[i] == b'\\' {
            i += 2;
            continue;
        }
        if rb[i] == b'"' {
            return Some(&rest[1..i]);
        }
        i += 1;
    }
    None
}

fn json_u64(json: &str, key: &str) -> Option<u64> {
    let rest = json_find_key(json, key)?;
    let rb = rest.as_bytes();
    let mut i = 0;
    let mut val: u64 = 0;
    let mut any = false;
    while i < rb.len() && rb[i] >= b'0' && rb[i] <= b'9' {
        val = val.saturating_mul(10).saturating_add((rb[i] - b'0') as u64);
        any = true;
        i += 1;
    }
    if any { Some(val) } else { None }
}

fn json_bool(json: &str, key: &str) -> Option<bool> {
    let rest = json_find_key(json, key)?;
    if rest.starts_with("true") {
        Some(true)
    } else if rest.starts_with("false") {
        Some(false)
    } else {
        None
    }
}

enum MqttRxPacket<'a> {
    Publish {
        qos: u8,
        packet_id: Option<u16>,
        topic: &'a str,
        payload: &'a [u8],
    },
    Other,
}

fn parse_mqtt_packet(buf: &[u8]) -> Option<(MqttRxPacket<'_>, usize)> {
    if buf.len() < 2 {
        return None;
    }
    let hdr = buf[0];
    let pkt_type = hdr >> 4;
    let mut mult: usize = 1;
    let mut rem_len: usize = 0;
    let mut idx: usize = 1;
    loop {
        if idx >= buf.len() {
            return None;
        }
        let b = buf[idx];
        idx += 1;
        rem_len += ((b & 0x7F) as usize) * mult;
        if (b & 0x80) == 0 {
            break;
        }
        mult *= 128;
        if idx > 5 {
            return None;
        }
    }
    let total_len = idx + rem_len;
    if buf.len() < total_len {
        return None;
    }
    let body = &buf[idx..total_len];
    if pkt_type == 3 {
        let qos = (hdr >> 1) & 0x03;
        if body.len() < 2 {
            return Some((MqttRxPacket::Other, total_len));
        }
        let tlen = ((body[0] as usize) << 8) | (body[1] as usize);
        if 2 + tlen > body.len() {
            return Some((MqttRxPacket::Other, total_len));
        }
        let topic = core::str::from_utf8(&body[2..2 + tlen]).unwrap_or("");
        let mut pos = 2 + tlen;
        let packet_id = if qos > 0 {
            if pos + 2 > body.len() {
                return Some((MqttRxPacket::Other, total_len));
            }
            let pid = ((body[pos] as u16) << 8) | (body[pos + 1] as u16);
            pos += 2;
            Some(pid)
        } else {
            None
        };
        let payload = &body[pos..];
        Some((
            MqttRxPacket::Publish {
                qos,
                packet_id,
                topic,
                payload,
            },
            total_len,
        ))
    } else {
        Some((MqttRxPacket::Other, total_len))
    }
}

async fn terbit_ota_status<IO: AsyncWrite>(
    io: &mut IO,
    topik: &str,
    msg_seq: &mut u32,
    pkt_id: &mut u16,
    uptime_ms: u64,
    campaign_id: &str,
    state: &str,
    prev_state: Option<&str>,
    alasan: Option<&str>,
    chunk_diterima: u32,
    chunk_total: u32,
    fw_sasaran: &str,
    slot_aktif: &str,
    slot_sasaran: &str,
) {
    *msg_seq = msg_seq.wrapping_add(1);
    if let Some(js) = format_ota_status_live_json(
        MQTT_DEVICE_ID,
        *msg_seq,
        uptime_ms,
        campaign_id,
        state,
        prev_state,
        alasan,
        chunk_diterima,
        chunk_total,
        FW_VERSION,
        fw_sasaran,
        slot_aktif,
        slot_sasaran,
    ) {
        if let Some(pkt) = buat_paket_publish(topik, js.as_bytes(), 1, false, *pkt_id) {
            *pkt_id = pkt_id.wrapping_add(1).max(1);
            let _ = kirim_semua(io, &pkt).await;
        }
    }
}

async fn jalankan_sesi_mqtt<IO: AsyncRead + AsyncWrite>(
    io: &mut IO,
    flash: &mut FlashStorage<'_>,
    ip_str: &str,
    gw_str: &str,
    t_boot: Instant,
    sumber: &mut SumberReplay,
    limiter: &mut PembatasLaju,
    reconnect_count: u32,
    publish_gagal: &mut u32,
    msg_seq: &mut u32,
    pkt_id: &mut u16,
    boot_ota_reported: &mut bool,
) {
    let slot_aktif = slot_aktif_sekarang(flash);
    let slot_sasaran = slot_sasaran_sekarang(slot_aktif);

    let mut topik_online: String<96> = String::new();
    let mut topik_inf: String<96> = String::new();
    let mut topik_health: String<96> = String::new();
    let mut topik_ota_status: String<96> = String::new();
    let mut topik_ota_ack: String<96> = String::new();
    let mut topik_ota_offer: String<96> = String::new();
    let mut topik_ota_chunk: String<96> = String::new();
    let _ = write!(&mut topik_online, "iot5/{}/{}/state/online", MQTT_TENANT, MQTT_DEVICE_ID);
    let _ = write!(&mut topik_inf, "iot5/{}/{}/telemetry/inference", MQTT_TENANT, MQTT_DEVICE_ID);
    let _ = write!(&mut topik_health, "iot5/{}/{}/telemetry/health", MQTT_TENANT, MQTT_DEVICE_ID);
    let _ = write!(&mut topik_ota_status, "iot5/{}/{}/ota/status", MQTT_TENANT, MQTT_DEVICE_ID);
    let _ = write!(&mut topik_ota_ack, "iot5/{}/{}/ota/ack", MQTT_TENANT, MQTT_DEVICE_ID);
    let _ = write!(&mut topik_ota_offer, "iot5/{}/{}/ota/offer", MQTT_TENANT, MQTT_DEVICE_ID);
    let _ = write!(&mut topik_ota_chunk, "iot5/{}/{}/ota/chunk", MQTT_TENANT, MQTT_DEVICE_ID);

    // 1. Kirim CONNECT + LWT state/online (offline/will, QoS 1, retained)
    let lwt_json = buat_muatan_online(
        MQTT_DEVICE_ID,
        0,
        t_boot.elapsed().as_millis(),
        "1970-01-01T00:00:00Z",
        false,
        "offline",
        "will",
        slot_aktif,
    )
    .unwrap();
    let pkt_conn = buat_paket_connect_lwt(MQTT_DEVICE_ID, &topik_online, lwt_json.as_bytes(), 30).unwrap();
    if kirim_semua(io, &pkt_conn).await.is_err() {
        return;
    }

    // Baca CONNACK (4 byte: 0x20, 0x02, flags, rc)
    let mut ack = [0_u8; 4];
    match io.read(&mut ack).await {
        Ok(n) if n >= 4 && ack[0] == 0x20 && ack[3] == 0x00 => {
            println!("[MQTT] CONNACK OK! Terhubung ke broker HiveMQ.");
        }
        other => {
            println!("[MQTT] CONNACK gagal ({:?}), coba lagi...", other);
            return;
        }
    }

    // 2. Terbitkan state/online (online/boot, retained) & subscribe OTA
    *msg_seq = msg_seq.wrapping_add(1);
    let online_json = buat_muatan_online(
        MQTT_DEVICE_ID,
        *msg_seq,
        t_boot.elapsed().as_millis(),
        "1970-01-01T00:00:00Z",
        false,
        "online",
        "boot",
        slot_aktif,
    )
    .unwrap();
    let p_on = buat_paket_publish(&topik_online, online_json.as_bytes(), 1, true, *pkt_id).unwrap();
    *pkt_id = pkt_id.wrapping_add(1).max(1);
    let _ = kirim_semua(io, &p_on).await;

    for flt in [&topik_ota_offer, &topik_ota_chunk] {
        if let Some(p_sub) = buat_paket_subscribe(flt, *pkt_id) {
            *pkt_id = pkt_id.wrapping_add(1).max(1);
            let _ = kirim_semua(io, &p_sub).await;
        }
    }

    // 2b. Laporkan hasil SELF_TEST / ROLLBACK pasca-boot bila ada catatan OTA di flash
    if !*boot_ota_reported {
        *boot_ota_reported = true;
        if let Some(rec) = OtaBootRecord::baca_flash(flash) {
            let cid = rec.campaign_id.as_str();
            let fw_sas = rec.fw_version_sasaran.as_str();
            let slot_aktif_b = slot_aktif == "B";
            if rec.was_wdt_rollback {
                println!("[OTA-WDT] Melaporkan ROLLED_BACK (boot_gagal_watchdog) ke dasbor...");
                OtaBootRecord::hapus_flash(flash);
                terbit_ota_status(
                    io,
                    &topik_ota_status,
                    msg_seq,
                    pkt_id,
                    t_boot.elapsed().as_millis(),
                    cid,
                    "ROLLED_BACK",
                    Some("REBOOTING"),
                    Some("boot_gagal_watchdog"),
                    rec.chunk_total,
                    rec.chunk_total,
                    fw_sas,
                    slot_aktif,
                    slot_sasaran,
                )
                .await;
            } else if rec.pending_self_test {
                if cfg!(feature = "ota_failtest") {
                    println!("[OTA-SELF-TEST] Simulasi SELF_TEST GAGAL! Melakukan rollback...");
                    terbit_ota_status(
                        io,
                        &topik_ota_status,
                        msg_seq,
                        pkt_id,
                        t_boot.elapsed().as_millis(),
                        cid,
                        "SELF_TEST",
                        Some("REBOOTING"),
                        None,
                        rec.chunk_total,
                        rec.chunk_total,
                        fw_sas,
                        slot_aktif,
                        slot_sasaran,
                    )
                    .await;
                    Timer::after(Duration::from_millis(400)).await;
                    terbit_ota_status(
                        io,
                        &topik_ota_status,
                        msg_seq,
                        pkt_id,
                        t_boot.elapsed().as_millis(),
                        cid,
                        "ROLLED_BACK",
                        Some("SELF_TEST"),
                        Some("self_test_gagal"),
                        rec.chunk_total,
                        rec.chunk_total,
                        fw_sas,
                        slot_aktif,
                        slot_sasaran,
                    )
                    .await;
                    OtaBootRecord::hapus_flash(flash);
                    let _ = rollback_ke_slot_sebelumnya(flash);
                    Timer::after(Duration::from_millis(600)).await;
                    esp_hal::system::software_reset();
                } else if slot_aktif_b != rec.target_slot_b {
                    println!("[OTA-WDT] Bootloader melakukan rollback ke slot {}!", slot_aktif);
                    OtaBootRecord::hapus_flash(flash);
                    terbit_ota_status(
                        io,
                        &topik_ota_status,
                        msg_seq,
                        pkt_id,
                        t_boot.elapsed().as_millis(),
                        cid,
                        "ROLLED_BACK",
                        Some("REBOOTING"),
                        Some("boot_gagal_watchdog"),
                        rec.chunk_total,
                        rec.chunk_total,
                        fw_sas,
                        slot_aktif,
                        slot_sasaran,
                    )
                    .await;
                } else {
                    println!("[OTA-SELF-TEST] SELF_TEST LULUS! Mengonfirmasi slot {} sebagai Valid...", slot_aktif);
                    terbit_ota_status(
                        io,
                        &topik_ota_status,
                        msg_seq,
                        pkt_id,
                        t_boot.elapsed().as_millis(),
                        cid,
                        "SELF_TEST",
                        Some("REBOOTING"),
                        None,
                        rec.chunk_total,
                        rec.chunk_total,
                        fw_sas,
                        slot_aktif,
                        slot_sasaran,
                    )
                    .await;
                    let _ = KlienOta::konfirmasi_slot_aktif_flash(flash);
                    OtaBootRecord::hapus_flash(flash);
                    Timer::after(Duration::from_millis(300)).await;
                    terbit_ota_status(
                        io,
                        &topik_ota_status,
                        msg_seq,
                        pkt_id,
                        t_boot.elapsed().as_millis(),
                        cid,
                        "CONFIRMED",
                        Some("SELF_TEST"),
                        None,
                        rec.chunk_total,
                        rec.chunk_total,
                        fw_sas,
                        slot_aktif,
                        slot_sasaran,
                    )
                    .await;
                }
            } else {
                OtaBootRecord::hapus_flash(flash);
                terbit_ota_status(
                    io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
                    "none", "IDLE", None, None, 0, 0, "", slot_aktif, slot_sasaran,
                ).await;
            }
        } else {
            terbit_ota_status(
                io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
                "none", "IDLE", None, None, 0, 0, "", slot_aktif, slot_sasaran,
            ).await;
        }
    } else {
        terbit_ota_status(
            io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
            "none", "IDLE", None, None, 0, 0, "", slot_aktif, slot_sasaran,
        ).await;
    }

    // 3. Lingkar telemetri kontinu + penerima OTA live
    let mut ota_sesi = OtaLiveSession::baru();
    let mut rx_stream = [0_u8; 6144];
    let mut rx_len: usize = 0;
    let mut tmp_rx = [0_u8; 1024];
    let mut iter_sesi: u32 = 0;
    let mut sample_id: u32 = 1;

    loop {
        let up_ms = t_boot.elapsed().as_millis();
        if !ota_sesi.aktif && limiter.boleh_terbit(up_ms) {
            let (_no, id_jendela, _target_asli, fitur) = match sumber.berikutnya() {
                Some(v) => v,
                None => {
                    sumber.ulang();
                    sumber.berikutnya().unwrap()
                }
            };
            let t0 = Instant::now();
            let hasil = inferensi::jalankan_inferensi(black_box(fitur));
            let dt_us = t0.elapsed().as_micros();

            // 3a. Terbitkan ke topik kontrak resmi P3 (iot5/.../telemetry/inference)
            *msg_seq = msg_seq.wrapping_add(1);
            let mut src_id: String<40> = String::new();
            let _ = write!(&mut src_id, "D3:eth_ch4:win{:04}", id_jendela);
            let payload = buat_muatan_inference(
                MQTT_DEVICE_ID,
                *msg_seq,
                up_ms,
                "1970-01-01T00:00:00Z",
                false,
                &hasil,
                dt_us,
                &src_id,
            )
            .unwrap();
            let p_inf = buat_paket_publish(&topik_inf, payload.as_bytes(), 1, false, *pkt_id).unwrap();
            *pkt_id = pkt_id.wrapping_add(1).max(1);

            if kirim_semua(io, &p_inf).await.is_err() {
                *publish_gagal = publish_gagal.saturating_add(1);
                println!("[MQTT] Kirim P3 inference gagal, menyambung ulang...");
                break;
            }

            // 3b. Terbitkan juga ke topik `sample_enose` untuk dashboard teman 5C
            let mut leg_payload: String<512> = String::new();
            let _ = write!(
                &mut leg_payload,
                "{{\"sample_id\":{},\"score\":{:.2},\"accuracy\":{:.2},\"source\":\"enose\",\"device_id\":\"{}\",\"firmware_version\":\"{}\",\"suhu\":{:.2},\"kelembapan\":{:.2},\"dht2_temp\":0.00,\"dht2_hum\":0.00,\"status\":\"Normal\",\"cycle_tick\":{},\"features\":[{:.0},{:.0},{:.0},{:.0},{:.0},{:.0},{:.0},{:.0}],\"network_ip\":\"{}\",\"network_gateway\":\"{}\",\"network_mask\":\"24\",\"wifi_connected\":true}}",
                sample_id,
                hasil.etilena_ppm,
                hasil.metana_ppm,
                MQTT_DEVICE_ID,
                FW_VERSION,
                hasil.etilena_ppm,
                hasil.metana_ppm,
                iter_sesi * 5,
                fitur[0], fitur[5], fitur[10], fitur[15],
                fitur[20], fitur[25], fitur[30], fitur[35],
                ip_str,
                gw_str
            );
            if let Some(p_leg) = buat_paket_publish("sample_enose", leg_payload.as_bytes(), 0, false, 0) {
                if kirim_semua(io, &p_leg).await.is_err() {
                    *publish_gagal = publish_gagal.saturating_add(1);
                    break;
                }
            }
            println!(
                ">>> SUKSES PUBLISH sample={} win={} | etilena={:.2} ppm, metana={:.2} ppm ({} us)",
                sample_id, id_jendela, hasil.etilena_ppm, hasil.metana_ppm, dt_us
            );
            sample_id = if sample_id >= 18 { 1 } else { sample_id + 1 };
            iter_sesi = iter_sesi.wrapping_add(1);

            if iter_sesi % 6 == 0 {
                *msg_seq = msg_seq.wrapping_add(1);
                let hlth = buat_muatan_health(
                    MQTT_DEVICE_ID,
                    *msg_seq,
                    up_ms,
                    "1970-01-01T00:00:00Z",
                    false,
                    esp_alloc::HEAP.free() as u32,
                    -55,
                    reconnect_count,
                    *publish_gagal,
                    "power_on",
                    slot_aktif,
                )
                .unwrap();
                if let Some(p_h) = buat_paket_publish(&topik_health, hlth.as_bytes(), 1, false, *pkt_id) {
                    *pkt_id = pkt_id.wrapping_add(1).max(1);
                    if kirim_semua(io, &p_h).await.is_err() {
                        break;
                    }
                }
            } else if iter_sesi % 3 == 0 {
                if kirim_semua(io, &PAKET_PINGREQ).await.is_err() {
                    break;
                }
            }
        }

        // Baca paket MQTT masuk (ota/offer, ota/chunk, PUBACK, SUBACK) dengan timeout
        let wait_ms = if ota_sesi.aktif { 10000 } else { 4500 };
        match with_timeout(Duration::from_millis(wait_ms), io.read(&mut tmp_rx)).await {
            Ok(Ok(0)) => {
                println!("[MQTT] Koneksi ditutup broker, menyambung ulang...");
                break;
            }
            Ok(Ok(n)) => {
                if rx_len + n > rx_stream.len() {
                    rx_len = 0;
                }
                rx_stream[rx_len..rx_len + n].copy_from_slice(&tmp_rx[..n]);
                rx_len += n;

                let mut offset = 0;
                while let Some((pkt, consumed)) = parse_mqtt_packet(&rx_stream[offset..rx_len]) {
                    if let MqttRxPacket::Publish { qos, packet_id, topic, payload } = pkt {
                        if qos == 1 {
                            if let Some(pid) = packet_id {
                                let puback = [0x40_u8, 0x02, (pid >> 8) as u8, (pid & 0xFF) as u8];
                                let _ = kirim_semua(io, &puback).await;
                            }
                        }
                        if let Ok(js) = core::str::from_utf8(payload) {
                            if topic == topik_ota_offer.as_str() {
                                let cid = json_str(js, "campaign_id").unwrap_or("unknown");
                                let fw_v = json_str(js, "fw_version").unwrap_or("");
                                let fw_code = json_u64(js, "fw_version_code").unwrap_or(0) as u32;
                                let fw_sz = json_u64(js, "fw_size_byte").unwrap_or(0) as usize;
                                let ch_sz = json_u64(js, "chunk_size_byte").unwrap_or(1024) as usize;
                                let ch_cnt = json_u64(js, "chunk_count").unwrap_or(0) as u32;
                                let allow_dg = json_bool(js, "allow_downgrade").unwrap_or(false);
                                let sha_hex = json_str(js, "fw_sha256").unwrap_or("");

                                println!("[OTA] OFFER diterima: campaign={} fw={} (code={}) size={} chunks={}", cid, fw_v, fw_code, fw_sz, ch_cnt);

                                if !allow_dg && fw_code <= fw_version_code() {
                                    println!("[OTA] Ditolak: versi_turun ({} <= {})", fw_code, fw_version_code());
                                    terbit_ota_status(
                                        io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
                                        cid, "FAILED", Some("OFFERED"), Some("versi_turun"),
                                        0, ch_cnt, fw_v, slot_aktif, slot_sasaran,
                                    ).await;
                                } else if fw_sz == 0 || fw_sz as u32 > UKURAN_SLOT_OTA_NYATA || ch_cnt == 0 || ch_cnt as usize > MAKS_CHUNK_LIVE || ch_sz > 4096 {
                                    println!("[OTA] Ditolak: ukuran_melebihi_slot");
                                    terbit_ota_status(
                                        io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
                                        cid, "FAILED", Some("OFFERED"), Some("ukuran_melebihi_slot"),
                                        0, ch_cnt, fw_v, slot_aktif, slot_sasaran,
                                    ).await;
                                } else if let Some(exp_sha) = parse_hex_sha256(sha_hex) {
                                    ota_sesi.reset();
                                    let _ = ota_sesi.campaign_id.push_str(cid);
                                    let _ = ota_sesi.fw_version_sasaran.push_str(fw_v);
                                    ota_sesi.fw_size_byte = fw_sz;
                                    ota_sesi.chunk_size_byte = ch_sz;
                                    ota_sesi.chunk_count = ch_cnt;
                                    ota_sesi.expected_sha256 = exp_sha;
                                    if let Err(e) = ota_sesi.siapkan_partisi(flash) {
                                        println!("[OTA] Gagal hapus slot pasif: {}", e);
                                        terbit_ota_status(
                                            io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
                                            cid, "FAILED", Some("OFFERED"), Some(e),
                                            0, ch_cnt, fw_v, slot_aktif, slot_sasaran,
                                        ).await;
                                        ota_sesi.reset();
                                    } else {
                                        ota_sesi.aktif = true;
                                        ota_sesi.state_str = "DOWNLOADING";
                                        println!("[OTA] Menghapus slot {} selesai, mulai DOWNLOADING {} chunks...", slot_sasaran, ch_cnt);
                                        terbit_ota_status(
                                            io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
                                            cid, "DOWNLOADING", Some("OFFERED"), None,
                                            0, ch_cnt, fw_v, slot_aktif, slot_sasaran,
                                        ).await;
                                    }
                                } else {
                                    terbit_ota_status(
                                        io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
                                        cid, "FAILED", Some("OFFERED"), Some("manifes_tidak_valid"),
                                        0, ch_cnt, fw_v, slot_aktif, slot_sasaran,
                                    ).await;
                                }
                            } else if topic == topik_ota_chunk.as_str() && ota_sesi.aktif {
                                let cid = json_str(js, "campaign_id").unwrap_or("");
                                let seq = json_u64(js, "seq").unwrap_or(u64::MAX) as u32;
                                let b64_data = json_str(js, "data").unwrap_or("");
                                let ch_sha_hex = json_str(js, "chunk_sha256").unwrap_or("");
                                if cid == ota_sesi.campaign_id.as_str() && seq < ota_sesi.chunk_count {
                                    let mut raw_buf = [0_u8; 4096];
                                    let mut ok_hash = false;
                                    let mut diterima = false;
                                    if let Ok(raw_len) = decode_base64(b64_data.as_bytes(), &mut raw_buf) {
                                        if let Some(exp_ch_sha) = parse_hex_sha256(ch_sha_hex) {
                                            let got_sha: [u8; 32] = Sha256::digest(&raw_buf[..raw_len]).into();
                                            if got_sha == exp_ch_sha {
                                                ok_hash = true;
                                                if ota_sesi.sudah_terima(seq) {
                                                    diterima = true;
                                                } else if ota_sesi.tulis_chunk(flash, seq, &raw_buf[..raw_len]).is_ok() {
                                                    ota_sesi.tandai_terima(seq);
                                                    diterima = true;
                                                }
                                            }
                                        }
                                    }
                                    if let Some(ack_js) = format_ota_ack_json(MQTT_DEVICE_ID, cid, seq, diterima, ok_hash) {
                                        if let Some(p_ack) = buat_paket_publish(&topik_ota_ack, ack_js.as_bytes(), 0, false, 0) {
                                            let _ = kirim_semua(io, &p_ack).await;
                                        }
                                    }
                                    if ota_sesi.chunk_diterima % 25 == 0 || ota_sesi.chunk_diterima == ota_sesi.chunk_count {
                                        println!("[OTA] Progress: {}/{}", ota_sesi.chunk_diterima, ota_sesi.chunk_count);
                                        terbit_ota_status(
                                            io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
                                            cid, "DOWNLOADING", Some("DOWNLOADING"), None,
                                            ota_sesi.chunk_diterima, ota_sesi.chunk_count,
                                            ota_sesi.fw_version_sasaran.as_str(), slot_aktif, slot_sasaran,
                                        ).await;
                                    }
                                    if ota_sesi.chunk_diterima == ota_sesi.chunk_count {
                                        println!("[OTA] Semua chunk diterima! Memverifikasi SHA-256 di flash...");
                                        terbit_ota_status(
                                            io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
                                            cid, "VERIFYING", Some("DOWNLOADING"), None,
                                            ota_sesi.chunk_diterima, ota_sesi.chunk_count,
                                            ota_sesi.fw_version_sasaran.as_str(), slot_aktif, slot_sasaran,
                                        ).await;
                                        match ota_sesi.verifikasi_flash_sha256(flash) {
                                            Ok(true) => {
                                                println!("[OTA] SHA-256 COCOK! Mengaktifkan slot {} & reboot...", slot_sasaran);
                                                terbit_ota_status(
                                                    io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
                                                    cid, "READY_TO_BOOT", Some("VERIFYING"), None,
                                                    ota_sesi.chunk_diterima, ota_sesi.chunk_count,
                                                    ota_sesi.fw_version_sasaran.as_str(), slot_aktif, slot_sasaran,
                                                ).await;
                                                let mut rec = OtaBootRecord::empty();
                                                rec.pending_self_test = true;
                                                rec.was_wdt_rollback = false;
                                                rec.prev_slot_b = slot_aktif == "B";
                                                rec.target_slot_b = slot_sasaran == "B";
                                                rec.chunk_total = ota_sesi.chunk_count;
                                                let _ = rec.campaign_id.push_str(cid);
                                                let _ = rec.fw_version_sasaran.push_str(ota_sesi.fw_version_sasaran.as_str());
                                                let _ = rec.fw_version_prev.push_str(FW_VERSION);
                                                let _ = rec.tulis_flash(flash);

                                                let mut pt_buf = [0_u8; esp_bootloader_esp_idf::partitions::PARTITION_TABLE_MAX_LEN];
                                                if let Ok(mut updater) = esp_bootloader_esp_idf::ota_updater::OtaUpdater::new(flash, &mut pt_buf) {
                                                    let _ = updater.activate_next_partition();
                                                    let _ = updater.set_current_ota_state(esp_bootloader_esp_idf::ota::OtaImageState::New);
                                                }
                                                terbit_ota_status(
                                                    io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
                                                    cid, "REBOOTING", Some("READY_TO_BOOT"), None,
                                                    ota_sesi.chunk_diterima, ota_sesi.chunk_count,
                                                    ota_sesi.fw_version_sasaran.as_str(), slot_aktif, slot_sasaran,
                                                ).await;
                                                Timer::after(Duration::from_millis(800)).await;
                                                esp_hal::system::software_reset();
                                            }
                                            Ok(false) => {
                                                println!("[OTA] VERIFIKASI GAGAL: hash_tidak_cocok!");
                                                terbit_ota_status(
                                                    io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
                                                    cid, "FAILED", Some("VERIFYING"), Some("hash_tidak_cocok"),
                                                    ota_sesi.chunk_diterima, ota_sesi.chunk_count,
                                                    ota_sesi.fw_version_sasaran.as_str(), slot_aktif, slot_sasaran,
                                                ).await;
                                                ota_sesi.reset();
                                            }
                                            Err(e) => {
                                                println!("[OTA] Error baca flash verifikasi: {}", e);
                                                terbit_ota_status(
                                                    io, &topik_ota_status, msg_seq, pkt_id, t_boot.elapsed().as_millis(),
                                                    cid, "FAILED", Some("VERIFYING"), Some(e),
                                                    ota_sesi.chunk_diterima, ota_sesi.chunk_count,
                                                    ota_sesi.fw_version_sasaran.as_str(), slot_aktif, slot_sasaran,
                                                ).await;
                                                ota_sesi.reset();
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                    offset += consumed;
                }
                if offset > 0 {
                    let rem = rx_len - offset;
                    rx_stream.copy_within(offset..rx_len, 0);
                    rx_len = rem;
                }
            }
            Ok(Err(_)) => {
                println!("[MQTT] Error baca socket, menyambung ulang...");
                break;
            }
            Err(_) => {
                if ota_sesi.aktif {
                    if kirim_semua(io, &PAKET_PINGREQ).await.is_err() {
                        break;
                    }
                }
            }
        }
    }
}

/// Menjalankan klien Wi-Fi + DHCP + DNS + TLS/TCP + MQTT 3.1.1 nyata untuk mode `replay` kontinu
/// (T-MQTT-01, T-MQTT-02, T-MQTT-03, T-MQTT-05, T-MQTT-06, dan langganan OTA).
pub async fn jalankan_klien_mqtt_wifi(
    spawner: Spawner,
    wifi_periph: WIFI<'static>,
    flash: &mut FlashStorage<'static>,
    ssid: &'static str,
    pass: Option<&'static str>,
    broker_host: &'static str,
    t_boot: Instant,
) -> ! {
    let broker_port = parse_port();
    let use_tls = broker_port == 8883;

    let controller = WifiController::new(wifi_periph, Default::default())
        .expect("gagal inisialisasi WifiController");
    let sta_iface = Interface::station();

    let net_cfg = NetConfig::dhcpv4(Default::default());
    let seed: u64 = 0x2026_2027_0002_0001;
    let (stack, runner): (Stack<'static>, Runner<'static, Interface>) =
        embassy_net::new(sta_iface, net_cfg, STACK_RESOURCES.init(StackResources::new()), seed);

    spawner.spawn(wifi_connection_task(controller, ssid, pass).expect("gagal spawn wifi_connection_task"));
    spawner.spawn(net_runner_task(runner).expect("gagal spawn net_runner_task"));

    println!("[NET] Menunggu IP DHCP...");
    let mut ip_str: String<24> = String::new();
    let mut gw_str: String<24> = String::new();
    loop {
        if let Some(cfg) = stack.config_v4() {
            let _ = write!(&mut ip_str, "{}", cfg.address.address());
            if let Some(gw) = cfg.gateway {
                let _ = write!(&mut gw_str, "{}", gw);
            } else {
                let _ = gw_str.push_str("0.0.0.0");
            }
            println!("[NET] IPv4 diperoleh: {}", cfg.address);
            break;
        }
        Timer::after(Duration::from_millis(500)).await;
    }

    // Resolve IP broker (mendukung IPv4 literal maupun hostname DNS seperti HiveMQ Cloud)
    let broker_ip = match parse_ipv4(broker_host) {
        Some(ip) => ip,
        None => {
            println!("[DNS] Mencari IP untuk '{}' ...", broker_host);
            loop {
                match stack.dns_query(broker_host, DnsQueryType::A).await {
                    Ok(addrs) if !addrs.is_empty() => {
                        let embassy_net::IpAddress::Ipv4(v4) = addrs[0];
                        println!("[DNS] Terpecahkan: {} -> {}", broker_host, v4);
                        break v4;
                    }
                    other => {
                        println!("[DNS] Gagal ({:?}), ulang 3 detik...", other);
                        Timer::after(Duration::from_secs(3)).await;
                    }
                }
            }
        }
    };

    let mut rx_buf = [0_u8; 4096];
    let mut tx_buf = [0_u8; 4096];
    let tls = if use_tls {
        Some(Tls::new(TLS_RNG.init(EspRng(Rng::new()))).expect("gagal init MbedTLS"))
    } else {
        None
    };
    let mut reconnect_count: u32 = 0;
    let mut publish_gagal: u32 = 0;
    let mut msg_seq: u32 = 0;
    let mut pkt_id: u16 = 1;
    let mut boot_ota_reported = false;
    let mut sumber = SumberReplay::baru();
    let mut limiter = PembatasLaju::baru(4500);

    loop {
        let mut socket = TcpSocket::new(stack, &mut rx_buf, &mut tx_buf);
        socket.set_timeout(Some(Duration::from_secs(20)));

        println!("[MQTT] Menyambung TCP ke {}:{} (tls={})...", broker_ip, broker_port, use_tls);
        if let Err(e) = socket.connect((broker_ip, broker_port)).await {
            println!("[MQTT] Gagal sambung TCP: {:?}, ulang 5 detik...", e);
            reconnect_count = reconnect_count.saturating_add(1);
            Timer::after(Duration::from_secs(5)).await;
            continue;
        }

        if let Some(ref tls) = tls {
            let mut sni_buf: Vec<u8, 128> = Vec::new();
            let _ = sni_buf.extend_from_slice(broker_host.as_bytes());
            let _ = sni_buf.push(0);
            let server_name_cstr = core::ffi::CStr::from_bytes_with_nul(&sni_buf).ok();

            let mut cfg = ClientSessionConfig::new();
            cfg.auth_mode = AuthMode::None;
            cfg.min_version = TlsVersion::Tls1_2;
            cfg.server_name = server_name_cstr;

            println!("[TLS] Melakukan handshake TLS 1.2 ke {} ...", broker_host);
            let mut tls_session =
                match Session::new(tls.reference(), socket, &SessionConfig::Client(cfg)) {
                    Ok(s) => s,
                    Err(e) => {
                        println!("[TLS] Handshake gagal: {:?}, ulang 5 detik...", e);
                        reconnect_count = reconnect_count.saturating_add(1);
                        Timer::after(Duration::from_secs(5)).await;
                        continue;
                    }
                };
            println!("[TLS] Handshake OK!");
            jalankan_sesi_mqtt(
                &mut tls_session,
                flash,
                &ip_str,
                &gw_str,
                t_boot,
                &mut sumber,
                &mut limiter,
                reconnect_count,
                &mut publish_gagal,
                &mut msg_seq,
                &mut pkt_id,
                &mut boot_ota_reported,
            )
            .await;
        } else {
            jalankan_sesi_mqtt(
                &mut socket,
                flash,
                &ip_str,
                &gw_str,
                t_boot,
                &mut sumber,
                &mut limiter,
                reconnect_count,
                &mut publish_gagal,
                &mut msg_seq,
                &mut pkt_id,
                &mut boot_ota_reported,
            )
            .await;
        }

        reconnect_count = reconnect_count.saturating_add(1);
        Timer::after(Duration::from_secs(5)).await;
    }
}
