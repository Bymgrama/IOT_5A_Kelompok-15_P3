use std::fs;
use std::path::Path;

fn main() {
    println!("cargo:rustc-link-arg=-Tlinkall.x");

    // Injeksi konfigurasi & kredensial Wi-Fi/MQTT dari berkas lokal `../.env` saat build
    // (Bagian 17.1: kredensial TIDAK pernah ditulis di kode sumber atau masuk Git).
    let env_path = Path::new("../.env");
    println!("cargo:rerun-if-changed=../.env");
    if let Ok(content) = fs::read_to_string(env_path) {
        let kunci_diizinkan = [
            "WIFI_SSID",
            "WIFI_PASSWORD",
            "MQTT_BROKER_HOST",
            "MQTT_BROKER_PORT",
            "MQTT_USERNAME",
            "MQTT_PASSWORD",
            "MQTT_TENANT",
            "MQTT_DEVICE_ID",
        ];
        for raw_line in content.lines() {
            let line = raw_line.trim();
            if line.is_empty() || line.starts_with('#') {
                continue;
            }
            if let Some((k, v)) = line.split_once('=') {
                let key = k.trim();
                let val = v.trim().trim_matches('"').trim_matches('\'');
                if kunci_diizinkan.contains(&key) && !val.is_empty() {
                    println!("cargo:rustc-env={}={}", key, val);
                }
            }
        }
    }
}
