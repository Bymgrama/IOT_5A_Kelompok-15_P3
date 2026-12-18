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
use embassy_time::{Duration, Timer};
use embedded_io_async::{Read as AsyncRead, Write as AsyncWrite};
use mbedtls_rs::{AuthMode, ClientSessionConfig, Session, SessionConfig, Tls, TlsVersion};
use tinyrlibc as _;
use esp_hal::peripherals::WIFI;
use esp_hal::rng::Rng;
use esp_hal::time::Instant;
use esp_println::println;
use esp_radio::wifi::sta::StationConfig;
use esp_radio::wifi::{AuthenticationMethodConfig, Config as WifiConfig, Interface, WifiController};
use heapless::{String, Vec};
use static_cell::StaticCell;

use crate::akuisisi::SumberReplay;
use crate::inferensi;
use crate::ota::KlienOta;
use crate::telemetri::{
    buat_muatan_health, buat_muatan_inference, buat_muatan_online, PembatasLaju,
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

async fn jalankan_sesi_mqtt<IO: AsyncRead + AsyncWrite>(
    io: &mut IO,
    ip_str: &str,
    gw_str: &str,
    t_boot: Instant,
    sumber: &mut SumberReplay,
    limiter: &mut PembatasLaju,
    reconnect_count: u32,
    publish_gagal: &mut u32,
    msg_seq: &mut u32,
    pkt_id: &mut u16,
) {
    let mut topik_online: String<96> = String::new();
    let mut topik_inf: String<96> = String::new();
    let mut topik_health: String<96> = String::new();
    let mut topik_ota_status: String<96> = String::new();
    let mut topik_ota_offer: String<96> = String::new();
    let mut topik_ota_chunk: String<96> = String::new();
    let _ = write!(&mut topik_online, "iot5/{}/{}/state/online", MQTT_TENANT, MQTT_DEVICE_ID);
    let _ = write!(&mut topik_inf, "iot5/{}/{}/telemetry/inference", MQTT_TENANT, MQTT_DEVICE_ID);
    let _ = write!(&mut topik_health, "iot5/{}/{}/telemetry/health", MQTT_TENANT, MQTT_DEVICE_ID);
    let _ = write!(&mut topik_ota_status, "iot5/{}/{}/ota/status", MQTT_TENANT, MQTT_DEVICE_ID);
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
        "A",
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
        "A",
    )
    .unwrap();
    let p_on = buat_paket_publish(&topik_online, online_json.as_bytes(), 1, true, *pkt_id).unwrap();
    *pkt_id = pkt_id.wrapping_add(1).max(1);
    let _ = kirim_semua(io, &p_on).await;

    let klien_ota = KlienOta::baru(crate::telemetri::FW_VERSION, 1);
    if let Some(ota_idle) = klien_ota.format_status_json(MQTT_DEVICE_ID, *msg_seq, t_boot.elapsed().as_millis(), "none") {
        if let Some(p_ota) = buat_paket_publish(&topik_ota_status, ota_idle.as_bytes(), 1, false, *pkt_id) {
            *pkt_id = pkt_id.wrapping_add(1).max(1);
            let _ = kirim_semua(io, &p_ota).await;
        }
    }

    for flt in [&topik_ota_offer, &topik_ota_chunk] {
        if let Some(p_sub) = buat_paket_subscribe(flt, *pkt_id) {
            *pkt_id = pkt_id.wrapping_add(1).max(1);
            let _ = kirim_semua(io, &p_sub).await;
        }
    }

    // 3. Lingkar telemetri kontinu mode `replay` (tiap 5 detik ke sample_enose + kontrak P3)
    let mut iter_sesi: u32 = 0;
    let mut sample_id: u32 = 1;
    loop {
        let up_ms = t_boot.elapsed().as_millis();
        if limiter.boleh_terbit(up_ms) {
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
                crate::telemetri::FW_VERSION,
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
                    "A",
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
        Timer::after(Duration::from_millis(5000)).await;
    }
}

/// Menjalankan klien Wi-Fi + DHCP + DNS + TLS/TCP + MQTT 3.1.1 nyata untuk mode `replay` kontinu
/// (T-MQTT-01, T-MQTT-02, T-MQTT-03, T-MQTT-05, T-MQTT-06, dan langganan OTA).
pub async fn jalankan_klien_mqtt_wifi(
    spawner: Spawner,
    wifi_periph: WIFI<'static>,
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
                &ip_str,
                &gw_str,
                t_boot,
                &mut sumber,
                &mut limiter,
                reconnect_count,
                &mut publish_gagal,
                &mut msg_seq,
                &mut pkt_id,
            )
            .await;
        } else {
            jalankan_sesi_mqtt(
                &mut socket,
                &ip_str,
                &gw_str,
                t_boot,
                &mut sumber,
                &mut limiter,
                reconnect_count,
                &mut publish_gagal,
                &mut msg_seq,
                &mut pkt_id,
            )
            .await;
        }

        reconnect_count = reconnect_count.saturating_add(1);
        Timer::after(Duration::from_secs(5)).await;
    }
}
