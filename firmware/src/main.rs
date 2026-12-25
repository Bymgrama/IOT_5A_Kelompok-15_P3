#![no_std]
#![no_main]

extern crate alloc;

use core::fmt::Write as _;
use core::hint::black_box;
use embassy_executor::Spawner;
use embassy_time::{Duration, Timer};
use esp_backtrace as _;
use esp_hal::clock::CpuClock;
use esp_hal::delay::Delay;
use esp_hal::time::Instant;
use esp_hal::timer::timg::TimerGroup;
use esp_println::println;
use esp_storage::FlashStorage;
use heapless::String;

mod akuisisi;
mod inferensi;
mod jaringan;
mod model;
mod ota;
mod telemetri;
mod vektor_acuan;

esp_bootloader_esp_idf::esp_app_desc!();

fn cetak_ota(kode: &str, klien: &ota::KlienOta, seq: &mut u32, uptime_ms: u64, camp: &str) {
    *seq = seq.wrapping_add(1);
    if let Some(js) = klien.format_status_json(jaringan::MQTT_DEVICE_ID, *seq, uptime_ms, camp) {
        println!("OTA_LOG,{},{}", kode, js);
    }
}

/// Menjalankan pengujian M4 murni tanpa menyalakan jaringan (Gambar 7.1):
/// 1. 100 vektor acuan D3 (T-INF-01 & T-INF-02)
/// 2. 10x pemanasan cache + 1.000 pengulangan waktu inferensi (T-INF-03)
fn jalankan_uji_m4(delay: &Delay) {
    println!(
        "M4_MULAI,kelompok=15,tugas=P3,model={},skema={},bobot_byte={},buf_byte={},cpu_mhz=240,cache=panas",
        model::MODEL_ID,
        model::SKEMA_KUANTISASI,
        model::UKURAN_BOBOT_BYTE,
        model::UKURAN_PENYANGGA_BYTE
    );

    for i in 0..vektor_acuan::JUMLAH_VEKTOR_UJI {
        let fitur = &vektor_acuan::VEKTOR_UJI[i];
        let target = vektor_acuan::TARGET_ASLI[i];
        let py = vektor_acuan::KELUARAN_ACUAN_PY_F32[i];

        let t0 = Instant::now();
        let hasil = inferensi::jalankan_inferensi(black_box(fitur));
        let dt_us = t0.elapsed().as_micros();

        let sel_eth = libm::fabsf(hasil.etilena_ppm - py[0]);
        let sel_ch4 = libm::fabsf(hasil.metana_ppm - py[1]);

        println!(
            "ACUAN_CSV,{},{},{:.6},{:.6},{:.6},{:.6},{:.6},{:.6},{:.6},{:.6},{}",
            i,
            vektor_acuan::ID_JENDELA[i],
            target[0],
            target[1],
            py[0],
            py[1],
            hasil.etilena_ppm,
            hasil.metana_ppm,
            sel_eth,
            sel_ch4,
            dt_us
        );
        delay.delay_millis(2);
    }

    // 10 kali pemanasan cache instruksi sebelum 1.000 pengulangan pengukuran waktu (Bagian 7.5)
    for w in 0..10 {
        let _ = black_box(inferensi::jalankan_inferensi(black_box(
            &vektor_acuan::VEKTOR_UJI[w % vektor_acuan::JUMLAH_VEKTOR_UJI],
        )));
    }
    for iter in 0..1000_u32 {
        let fitur = &vektor_acuan::VEKTOR_UJI[(iter as usize) % vektor_acuan::JUMLAH_VEKTOR_UJI];
        let t0 = Instant::now();
        let _ = black_box(inferensi::jalankan_inferensi(black_box(fitur)));
        let dt_us = t0.elapsed().as_micros();
        println!("WAKTU_CSV,{},{}", iter, dt_us);
    }

    println!("M4_SELESAI");
}

fn jalankan_uji_replay_dan_mqtt(delay: &Delay, t_boot: Instant) {
    let mut topik_online: String<96> = String::new();
    let _ = write!(
        &mut topik_online,
        "iot5/{}/{}/state/online",
        jaringan::MQTT_TENANT,
        jaringan::MQTT_DEVICE_ID
    );
    let lwt_json = telemetri::buat_muatan_online(
        jaringan::MQTT_DEVICE_ID,
        0,
        0,
        "1970-01-01T00:00:00Z",
        false,
        "offline",
        "will",
        "A",
    )
    .unwrap();
    let pkt_conn = jaringan::buat_paket_connect_lwt(
        jaringan::MQTT_DEVICE_ID,
        &topik_online,
        lwt_json.as_bytes(),
        30,
    )
    .unwrap();
    println!("MQTT_CHECK,connect_lwt_bytes={},lwt_json={}", pkt_conn.len(), lwt_json);

    let mut limiter = telemetri::PembatasLaju::baru(1000);
    let mut lolos_laju = 0_u32;
    for t_sim in [0_u64, 200, 500, 1000, 1400, 2000] {
        if limiter.boleh_terbit(t_sim) {
            lolos_laju += 1;
        }
    }
    println!(
        "MQTT_CHECK,rate_limit_lolos={},rate_limit_ditahan={}",
        lolos_laju,
        limiter.jumlah_ditahan()
    );

    let mut topik_inf: String<96> = String::new();
    let _ = write!(
        &mut topik_inf,
        "iot5/{}/{}/telemetry/inference",
        jaringan::MQTT_TENANT,
        jaringan::MQTT_DEVICE_ID
    );
    let mut sumber = akuisisi::SumberReplay::baru();
    let mut contoh_dicetak = false;
    while let Some((no, id_jendela, target_asli, fitur)) = sumber.berikutnya() {
        let t0 = Instant::now();
        let hasil = inferensi::jalankan_inferensi(black_box(fitur));
        let dt_us = t0.elapsed().as_micros();
        let up_ms = t_boot.elapsed().as_millis();

        let mut src_id: String<40> = String::new();
        let _ = write!(&mut src_id, "D3:eth_ch4:win{:04}", id_jendela);
        let payload = telemetri::buat_muatan_inference(
            jaringan::MQTT_DEVICE_ID,
            (no as u32) + 1,
            up_ms,
            "1970-01-01T00:00:00Z",
            false,
            &hasil,
            dt_us,
            &src_id,
        )
        .unwrap();
        let pkt_pub =
            jaringan::buat_paket_publish(&topik_inf, payload.as_bytes(), 1, false, (no as u16) + 1)
                .unwrap();

        if !contoh_dicetak {
            println!("MQTT_CHECK,sample_inf_json={}", payload);
            contoh_dicetak = true;
        }
        println!(
            "REPLAY_CSV,{},{},{:.4},{:.4},{:.4},{:.4},{},{},{}",
            no,
            id_jendela,
            target_asli[0],
            target_asli[1],
            hasil.etilena_ppm,
            hasil.metana_ppm,
            dt_us,
            payload.len(),
            pkt_pub.len()
        );
        delay.delay_millis(3);
    }
}

fn jalankan_uji_ota(delay: &Delay, t_boot: Instant) {
    let mut seq: u32 = 0;

    // T-OTA-01: Pembaruan normal IDLE -> CONFIRMED
    {
        let mut k = ota::KlienOta::baru("0.1.0", 1);
        let m = ota::ManifesOta {
            campaign_id: "ota-k15-t01",
            fw_version: "0.2.0",
            fw_version_code: 2,
            min_fw_version_code: 1,
            allow_downgrade: false,
            fw_size_byte: 4096,
            chunk_size_byte: 2048,
            chunk_count: 2,
            fw_sha256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            timeout_unduh_s: 120,
            timeout_self_test_s: 30,
        };
        cetak_ota("T-OTA-01", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.terima_manifes(&m);
        cetak_ota("T-OTA-01", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        let _ = k.terima_potongan(0);
        let _ = k.terima_potongan(1);
        cetak_ota("T-OTA-01", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.verifikasi_hash(true);
        cetak_ota("T-OTA-01", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.mulai_reboot();
        cetak_ota("T-OTA-01", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.masuk_self_test();
        cetak_ota("T-OTA-01", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        let inf_ok = ota::KlienOta::uji_mandiri_inferensi();
        k.selesaikan_self_test(true, inf_ok, true);
        cetak_ota("T-OTA-01", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.kembali_idle(Some("kampanye_selesai"));
        cetak_ota("T-OTA-01", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        delay.delay_millis(10);
    }

    // T-OTA-02: Hash salah -> FAILED (hash_tidak_cocok)
    {
        let mut k = ota::KlienOta::baru("0.1.0", 1);
        let m = ota::ManifesOta {
            campaign_id: "ota-k15-t02",
            fw_version: "0.2.0",
            fw_version_code: 2,
            min_fw_version_code: 1,
            allow_downgrade: false,
            fw_size_byte: 2048,
            chunk_size_byte: 2048,
            chunk_count: 1,
            fw_sha256: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            timeout_unduh_s: 120,
            timeout_self_test_s: 30,
        };
        k.terima_manifes(&m);
        let _ = k.terima_potongan(0);
        cetak_ota("T-OTA-02", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.verifikasi_hash(false);
        cetak_ota("T-OTA-02", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.kembali_idle(Some("kampanye_dibatalkan"));
        cetak_ota("T-OTA-02", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        delay.delay_millis(10);
    }

    // T-OTA-03: Unduhan terputus / timeout -> FAILED (unduh_tidak_lengkap)
    {
        let mut k = ota::KlienOta::baru("0.1.0", 1);
        let m = ota::ManifesOta {
            campaign_id: "ota-k15-t03",
            fw_version: "0.2.0",
            fw_version_code: 2,
            min_fw_version_code: 1,
            allow_downgrade: false,
            fw_size_byte: 6144,
            chunk_size_byte: 2048,
            chunk_count: 3,
            fw_sha256: "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
            timeout_unduh_s: 120,
            timeout_self_test_s: 30,
        };
        k.terima_manifes(&m);
        let _ = k.terima_potongan(0);
        cetak_ota("T-OTA-03", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.timeout_unduhan();
        cetak_ota("T-OTA-03", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.kembali_idle(Some("kampanye_dibatalkan"));
        cetak_ota("T-OTA-03", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        delay.delay_millis(10);
    }

    // T-OTA-04: Uji mandiri gagal -> ROLLED_BACK (self_test_gagal)
    {
        let mut k = ota::KlienOta::baru("0.1.0", 1);
        let m = ota::ManifesOta {
            campaign_id: "ota-k15-t04",
            fw_version: "0.2.0-failtest",
            fw_version_code: 2,
            min_fw_version_code: 1,
            allow_downgrade: false,
            fw_size_byte: 2048,
            chunk_size_byte: 2048,
            chunk_count: 1,
            fw_sha256: "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
            timeout_unduh_s: 120,
            timeout_self_test_s: 30,
        };
        k.terima_manifes(&m);
        let _ = k.terima_potongan(0);
        k.verifikasi_hash(true);
        k.mulai_reboot();
        k.masuk_self_test();
        cetak_ota("T-OTA-04", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.selesaikan_self_test(true, false, true);
        cetak_ota("T-OTA-04", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.kembali_idle(Some("kampanye_dibatalkan"));
        cetak_ota("T-OTA-04", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        delay.delay_millis(10);
    }

    // T-OTA-05: Gagal boot / watchdog -> ROLLED_BACK (boot_gagal_watchdog)
    {
        let mut k = ota::KlienOta::baru("0.1.0", 1);
        let m = ota::ManifesOta {
            campaign_id: "ota-k15-t05",
            fw_version: "0.2.0-bootfail",
            fw_version_code: 2,
            min_fw_version_code: 1,
            allow_downgrade: false,
            fw_size_byte: 2048,
            chunk_size_byte: 2048,
            chunk_count: 1,
            fw_sha256: "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
            timeout_unduh_s: 120,
            timeout_self_test_s: 30,
        };
        k.terima_manifes(&m);
        let _ = k.terima_potongan(0);
        k.verifikasi_hash(true);
        k.mulai_reboot();
        cetak_ota("T-OTA-05", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.picu_rollback_watchdog();
        cetak_ota("T-OTA-05", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.kembali_idle(Some("kampanye_dibatalkan"));
        cetak_ota("T-OTA-05", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        delay.delay_millis(10);
    }

    // T-OTA-06: Penurunan versi ditolak di OFFERED -> FAILED (versi_turun)
    {
        let mut k = ota::KlienOta::baru("0.2.0", 2);
        let m = ota::ManifesOta {
            campaign_id: "ota-k15-t06",
            fw_version: "0.1.0",
            fw_version_code: 1,
            min_fw_version_code: 1,
            allow_downgrade: false,
            fw_size_byte: 2048,
            chunk_size_byte: 2048,
            chunk_count: 1,
            fw_sha256: "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
            timeout_unduh_s: 120,
            timeout_self_test_s: 30,
        };
        k.terima_manifes(&m);
        cetak_ota("T-OTA-06", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        delay.delay_millis(10);
    }

    // T-OTA-07: Potongan ganda & tidak berurutan (2, 0, 2, 1, 0) -> idempoten
    {
        let mut k = ota::KlienOta::baru("0.1.0", 1);
        let m = ota::ManifesOta {
            campaign_id: "ota-k15-t07",
            fw_version: "0.2.0",
            fw_version_code: 2,
            min_fw_version_code: 1,
            allow_downgrade: false,
            fw_size_byte: 6144,
            chunk_size_byte: 2048,
            chunk_count: 3,
            fw_sha256: "1111111111111111111111111111111111111111111111111111111111111111",
            timeout_unduh_s: 120,
            timeout_self_test_s: 30,
        };
        k.terima_manifes(&m);
        for s in [2_u32, 0, 2, 1, 0] {
            let _ = k.terima_potongan(s);
        }
        cetak_ota("T-OTA-07", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        k.verifikasi_hash(true);
        cetak_ota("T-OTA-07", &k, &mut seq, t_boot.elapsed().as_millis(), m.campaign_id);
        delay.delay_millis(10);
    }
}

#[esp_rtos::main]
async fn main(spawner: Spawner) {
    let config = esp_hal::Config::default().with_cpu_clock(CpuClock::max());
    let peripherals = esp_hal::init(config);

    // Alokasi heap 96 KiB untuk driver Wi-Fi esp-radio + Embassy + TLS
    esp_alloc::heap_allocator!(size: 128 * 1024);

    let timg0 = TimerGroup::new(peripherals.TIMG0);
    esp_rtos::start(timg0.timer0, peripherals.FROM_CPU_INTR0);

    let mut flash = FlashStorage::new(peripherals.FLASH);
    let delay = Delay::new();
    let t_boot = Instant::now();

    // Tunggu 2 detik agar penangkap serial host siap menangkap baris pertama
    Timer::after(Duration::from_secs(2)).await;

    // Cek apakah baru saja terjadi reset watchdog saat pending SELF_TEST (T-OTA-05)
    let is_wdt_reset = matches!(
        esp_hal::system::reset_reason(),
        Some(
            esp_hal::rtc_cntl::SocResetReason::CoreMwdt0
                | esp_hal::rtc_cntl::SocResetReason::CoreMwdt1
                | esp_hal::rtc_cntl::SocResetReason::CoreRtcWdt
                | esp_hal::rtc_cntl::SocResetReason::CpuMwdt0
                | esp_hal::rtc_cntl::SocResetReason::CpuMwdt1
                | esp_hal::rtc_cntl::SocResetReason::CpuRtcWdt
                | esp_hal::rtc_cntl::SocResetReason::SysRtcWdt
                | esp_hal::rtc_cntl::SocResetReason::SysSuperWdt
        )
    );
    if let Some(mut rec) = ota::OtaBootRecord::baca_flash(&mut flash) {
        let slot_aktif_b = ota::slot_aktif_sekarang(&mut flash) == "B";
        if rec.pending_self_test && is_wdt_reset {
            if slot_aktif_b == rec.target_slot_b {
                println!("[OTA-WDT] Watchdog reset terdeteksi saat pending SELF_TEST! Rollback ke slot lama...");
                rec.was_wdt_rollback = true;
                rec.pending_self_test = false;
                let _ = rec.tulis_flash(&mut flash);
                let _ = ota::rollback_ke_slot_sebelumnya(&mut flash);
                Timer::after(Duration::from_millis(200)).await;
                esp_hal::system::software_reset();
            }
        } else if rec.pending_self_test && cfg!(feature = "ota_wdthang") {
            println!("[OTA-WDT] Simulasi hang saat SELF_TEST (T-OTA-05)! TIMG1 WDT 15 detik aktif...");
            let mut timg1 = TimerGroup::new(peripherals.TIMG1);
            timg1.wdt.set_timeout(
                esp_hal::timer::timg::MwdtStage::Stage0,
                esp_hal::time::Duration::from_secs(15),
            );
            timg1.wdt.enable();
            loop {
                core::hint::spin_loop();
            }
        }
    }

    // Fase 1: Uji M4 (inferensi murni tanpa jaringan — 100 vektor acuan + 1000x waktu inferensi)
    jalankan_uji_m4(&delay);

    // Fase 2: Uji M5 & M6 (partisi SPI Flash A/B nyata, mode replay, MQTT check, OTA T-OTA-01..07)
    println!(
        "M5M6_MULAI,kelompok=15,tugas=P3,fw={},device={},heap_free={}",
        telemetri::FW_VERSION,
        jaringan::MQTT_DEVICE_ID,
        esp_alloc::HEAP.free()
    );

    match ota::KlienOta::uji_flash_partisi_nyata(&mut flash) {
        Ok(h) => {
            println!(
                "OTA_FLASH_CHECK,status=OK,slot_aktif={},slot_pasif={},ukuran_slot_pasif={},t_ota_07_idempoten_sha256_cocok={},t_ota_02_hash_salah_ditolak={},sha256_prefix={:02x}{:02x}{:02x}{:02x}",
                h.slot_aktif,
                h.slot_pasif,
                h.ukuran_slot_pasif,
                h.hash_flash_cocok,
                h.hash_salah_ditolak,
                h.sha256_prefix[0],
                h.sha256_prefix[1],
                h.sha256_prefix[2],
                h.sha256_prefix[3]
            );
        }
        Err(e) => println!("OTA_FLASH_CHECK,status=ERR,alasan={}", e),
    }

    jalankan_uji_replay_dan_mqtt(&delay, t_boot);
    jalankan_uji_ota(&delay, t_boot);
    println!("M5M6_SELESAI");

    // Jika WIFI_SSID & MQTT_BROKER_HOST telah diisi di .env saat build, jalankan klien Wi-Fi + MQTT nyata
    if let (Some(ssid), Some(broker_host)) = (jaringan::WIFI_SSID, jaringan::MQTT_BROKER_HOST) {
        jaringan::jalankan_klien_mqtt_wifi(
            spawner,
            peripherals.WIFI,
            &mut flash,
            ssid,
            jaringan::WIFI_PASSWORD,
            broker_host,
            t_boot,
        )
        .await;
    }

    println!("[JARINGAN] WIFI_SSID/MQTT_BROKER_HOST belum diisi di .env (menunggu broker Kelas 5C).");
    let mut detak: u32 = 0;
    loop {
        detak = detak.wrapping_add(1);
        println!("[READY] Kelompok 15 (P3) menunggu integrasi broker 5C. Detak #{}", detak);
        Timer::after(Duration::from_secs(5)).await;
    }
}
