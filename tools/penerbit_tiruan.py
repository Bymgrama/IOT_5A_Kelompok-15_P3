#!/usr/bin/env python3
"""
Penerbit Tiruan (Stub) Kelas 5A — Kelompok 15 (Tugas P3: Regresi D3 `ethylene_methane.txt`).
Digunakan pada Milestone M2 agar pasangan Kelas 5C dapat menguji ingestion,
validasi skema, deduplikasi QoS 1, dan penyaringan data sintetis sebelum papan siap.

Aturan Integritas (Bagian 1.5 & 2.2):
- Seluruh muatan yang diterbitkan skrip ini WAJIB bertanda `"synthetic": true`.
- Kredensial broker dibaca hanya dari variabel lingkungan / `.env` lokal, tidak di-hardcode.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import random
import sys
import time
from pathlib import Path

try:
    import paho.mqtt.client as mqtt
except ImportError:
    mqtt = None  # mode --dry-run tetap berjalan tanpa paho-mqtt


def waktu_utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def buat_muatan_inference_sintetis(
    device_id: str,
    seq: int,
    uptime_ms: int,
    rng: random.Random,
    fw_version: str = "0.1.0-stub",
) -> dict:
    # Nilai sintetis dalam rentang kampanye ethylene_methane.txt (Etilena 0..20 ppm, Metana 0..296.67 ppm)
    etilena = round(rng.uniform(0.0, 20.0), 3)
    metana = round(rng.uniform(0.0, 296.67), 3)
    return {
        "schema_version": "1.0",
        "device_id": device_id,
        "msg_id": f"{device_id}-inf-{seq:09d}",
        "ts": waktu_utc_iso(),
        "ts_sync": True,
        "uptime_ms": uptime_ms,
        "fw_version": fw_version,
        "mode": "replay",
        "synthetic": True,
        "model_id": "P3-stub",
        "model_sha256": "0" * 64,
        "tugas": "regresi",
        "label": None,
        "skor": None,
        "nilai": {
            "etilena_ppm": etilena,
            "metana_ppm": metana,
        },
        "nilai_satuan": "ppm",
        "latensi_inferensi_us": rng.randint(150, 450),
        "sumber_cuplikan": f"D3:ethylene_methane:sintetis:{seq:05d}",
    }


def buat_muatan_health_sintetis(device_id: str, seq: int, uptime_ms: int) -> dict:
    return {
        "schema_version": "1.0",
        "device_id": device_id,
        "msg_id": f"{device_id}-hlth-{seq:09d}",
        "ts": waktu_utc_iso(),
        "ts_sync": True,
        "uptime_ms": uptime_ms,
        "fw_version": "0.1.0-stub",
        "mode": "replay",
        "synthetic": True,
        "heap_bebas_byte": 65536,
        "rssi_dbm": -58,
        "reconnect_count": 0,
        "publish_gagal_count": 0,
        "reset_reason": "power_on",
        "slot_aktif": "A",
    }


def buat_muatan_online_sintetis(device_id: str, seq: int, uptime_ms: int, status: str, alasan: str) -> dict:
    return {
        "schema_version": "1.0",
        "device_id": device_id,
        "msg_id": f"{device_id}-state-{seq:09d}",
        "ts": waktu_utc_iso(),
        "ts_sync": True,
        "uptime_ms": uptime_ms,
        "fw_version": "0.1.0-stub",
        "mode": "replay",
        "synthetic": True,
        "status": status,
        "alasan": alasan,
        "slot_aktif": "A",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Penerbit tiruan MQTT P3 (Kelompok 15, synthetic=true).")
    parser.add_argument("--broker", default=os.environ.get("MQTT_BROKER_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("MQTT_BROKER_PORT", "1883")))
    parser.add_argument("--tenant", default=os.environ.get("MQTT_TENANT", "kel15"))
    parser.add_argument("--device-id", default=os.environ.get("MQTT_DEVICE_ID", "g15-b01"))
    parser.add_argument("--jumlah", type=int, default=5, help="Jumlah pesan telemetry/inference sintetis.")
    parser.add_argument("--interval", type=float, default=1.0, help="Interval antar pesan (detik).")
    parser.add_argument("--seed", type=int, default=20261503)
    parser.add_argument("--dry-run", action="store_true", help="Cetak muatan ke stdout tanpa konek broker.")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    prefix = f"iot5/{args.tenant}/{args.device_id}"
    t0 = time.monotonic()

    if args.dry_run:
        m_on = buat_muatan_online_sintetis(args.device_id, 1, 0, "online", "boot")
        print(f"[DRY-RUN] {prefix}/state/online -> {json.dumps(m_on)}")
        for i in range(1, args.jumlah + 1):
            up_ms = int((time.monotonic() - t0) * 1000) + i * 1000
            m_inf = buat_muatan_inference_sintetis(args.device_id, i, up_ms, rng)
            assert m_inf["synthetic"] is True
            assert len(json.dumps(m_inf).encode("utf-8")) <= 4096
            print(f"[DRY-RUN] {prefix}/telemetry/inference -> {json.dumps(m_inf)}")
        m_hlth = buat_muatan_health_sintetis(args.device_id, 1, args.jumlah * 1000)
        print(f"[DRY-RUN] {prefix}/telemetry/health -> {json.dumps(m_hlth)}")
        return 0

    if mqtt is None:
        print("GAGAL: paho-mqtt belum terpasang.", file=sys.stderr)
        return 1

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{args.device_id}-stub")
    user = os.environ.get("MQTT_USERNAME")
    pw = os.environ.get("MQTT_PASSWORD")
    if user:
        client.username_pw_set(user, pw)

    lwt = buat_muatan_online_sintetis(args.device_id, 0, 0, "offline", "will")
    client.will_set(f"{prefix}/state/online", json.dumps(lwt), qos=1, retain=True)
    client.connect(args.broker, args.port, keepalive=30)
    client.loop_start()

    try:
        client.publish(
            f"{prefix}/state/online",
            json.dumps(buat_muatan_online_sintetis(args.device_id, 1, 0, "online", "boot")),
            qos=1,
            retain=True,
        ).wait_for_publish()
        for i in range(1, args.jumlah + 1):
            up_ms = int((time.monotonic() - t0) * 1000)
            payload = buat_muatan_inference_sintetis(args.device_id, i, up_ms, rng)
            client.publish(f"{prefix}/telemetry/inference", json.dumps(payload), qos=1).wait_for_publish()
            print(f"[TERBIT] {prefix}/telemetry/inference msg_id={payload['msg_id']} synthetic=True")
            time.sleep(args.interval)
        client.publish(
            f"{prefix}/telemetry/health",
            json.dumps(buat_muatan_health_sintetis(args.device_id, 1, int((time.monotonic() - t0) * 1000))),
            qos=1,
        ).wait_for_publish()
        client.publish(
            f"{prefix}/state/online",
            json.dumps(buat_muatan_online_sintetis(args.device_id, 2, int((time.monotonic() - t0) * 1000), "offline", "shutdown")),
            qos=1,
            retain=True,
        ).wait_for_publish()
    finally:
        client.loop_stop()
        client.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
