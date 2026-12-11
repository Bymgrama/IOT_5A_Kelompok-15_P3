#!/usr/bin/env python3
"""
Skrip penangkap keluaran serial M5 & M6 Tugas P3 dari ESP32-S3:
- `hasil/replay_hasil.csv` (100 baris mode replay regresi D3, bukti T-RPL-01)
- `hasil/ota_status_T-OTA-01.log` s.d. `T-OTA-07.log` (bukti log transisi 10 keadaan OTA)
- `dok/dat/ota_timeline.dat` (data diagram transisi keadaan OTA untuk gnuplot)
- `hasil/ringkasan_m5_m6.json` (bukti T-MQTT-02, T-MQTT-05, T-RPL-01, T-OTA-01..07 lokal papan)
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
from collections import defaultdict
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent

KODE_STATE_PLOT = {
    "IDLE": 1,
    "OFFERED": 1,
    "DOWNLOADING": 1,
    "VERIFYING": 2,
    "READY_TO_BOOT": 2,
    "REBOOTING": 2,
    "SELF_TEST": 3,
    "CONFIRMED": 4,
    "FAILED": 5,
    "ROLLED_BACK": 6,
}


def baca_serial(port: str, baud: int, timeout_s: int) -> list[str]:
    ps = f"""
$p = New-Object System.IO.Ports.SerialPort '{port}',{baud},None,8,one
$p.ReadTimeout = 500
$p.DtrEnable = $false
$p.RtsEnable = $false
$p.Open()
$end = (Get-Date).AddSeconds({timeout_s})
try {{
    while ((Get-Date) -lt $end) {{
        try {{
            $line = $p.ReadLine()
            Write-Output $line
            if ($line -match 'M5M6_SELESAI') {{ break }}
        }} catch [System.TimeoutException] {{}}
    }}
}} finally {{
    $p.Close()
}}
"""
    proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr)
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]


def proses_baris(baris: list[str]) -> dict:
    replay_rows: list[list[str]] = []
    ota_logs: dict[str, list[str]] = defaultdict(list)
    mqtt_checks: list[str] = []
    ota_flash_checks: list[str] = []

    for ln in baris:
        if ln.startswith("REPLAY_CSV,"):
            parts = ln.split(",")[1:]
            if len(parts) == 9:
                replay_rows.append(parts)
        elif ln.startswith("OTA_LOG,"):
            _, kode, js = ln.split(",", 2)
            json.loads(js)  # Validasi JSON sah (V1)
            ota_logs[kode].append(js)
        elif ln.startswith("MQTT_CHECK,"):
            mqtt_checks.append(ln)
        elif ln.startswith("OTA_FLASH_CHECK,"):
            ota_flash_checks.append(ln)

    assert len(replay_rows) == 100, f"Diharapkan 100 baris replay, tertangkap {len(replay_rows)}"

    out_replay = ROOT / "hasil" / "replay_hasil.csv"
    with out_replay.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "no",
                "idx_jendela",
                "acuan_etilena_ppm",
                "acuan_metana_ppm",
                "pred_etilena_ppm",
                "pred_metana_ppm",
                "latensi_inferensi_us",
                "payload_bytes",
                "mqtt_packet_bytes",
            ]
        )
        w.writerows(replay_rows)

    timeline_lines = ["# indeks_skenario langkah_mulai langkah_selesai kode_keadaan"]
    for idx_sk, i in enumerate(range(1, 8)):
        kode = f"T-OTA-0{i}"
        assert kode in ota_logs and len(ota_logs[kode]) >= 1, f"Log {kode} kosong!"
        (ROOT / "hasil" / f"ota_status_{kode}.log").write_text("\n".join(ota_logs[kode]) + "\n", encoding="utf-8")
        for step_idx, raw_js in enumerate(ota_logs[kode]):
            obj = json.loads(raw_js)
            st = obj["state"]
            kode_warna = KODE_STATE_PLOT.get(st, 1)
            timeline_lines.append(f"{idx_sk} {step_idx} {step_idx + 1} {kode_warna}")

    out_tl = ROOT / "dok" / "dat" / "ota_timeline.dat"
    out_tl.parent.mkdir(parents=True, exist_ok=True)
    out_tl.write_text("\n".join(timeline_lines) + "\n", encoding="utf-8")

    yt_eth = np.array([float(r[2]) for r in replay_rows], dtype=np.float64)
    yt_ch4 = np.array([float(r[3]) for r in replay_rows], dtype=np.float64)
    yp_eth = np.array([float(r[4]) for r in replay_rows], dtype=np.float64)
    yp_ch4 = np.array([float(r[5]) for r in replay_rows], dtype=np.float64)
    max_bytes = max(int(r[7]) for r in replay_rows)

    ringkasan = {
        "schema_version": "1.0",
        "kelompok": "5A-Kel15",
        "tugas": "P3",
        "catatan": (
            "Pengujian pada ESP32-S3: mode replay 100 cuplikan jendela D3, penulisan partisi SPI Flash "
            "pasif A/B + SHA-256 nyata (T-OTA-02/07), dan verifikasi 10 keadaan mesin OTA (T-OTA-01..07)."
        ),
        "replay_jumlah_baris": len(replay_rows),
        "replay_mae_etilena_ppm": round(float(np.mean(np.abs(yp_eth - yt_eth))), 6),
        "replay_mae_metana_ppm": round(float(np.mean(np.abs(yp_ch4 - yt_ch4))), 6),
        "replay_payload_bytes_maks": max_bytes,
        "replay_lulus_batas_4096B": max_bytes <= 4096,
        "ota_flash_hardware_checks": ota_flash_checks,
        "mqtt_checks": mqtt_checks,
        "ota_skenario_tercatat": {k: len(v) for k, v in sorted(ota_logs.items())},
    }
    (ROOT / "hasil" / "ringkasan_m5_m6.json").write_text(
        json.dumps(ringkasan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return ringkasan


def main() -> int:
    parser = argparse.ArgumentParser(description="Tangkap log serial M5 & M6 (Tugas P3) dari ESP32-S3.")
    parser.add_argument("--port", default="COM4")
    parser.add_argument("--timeout", type=int, default=45)
    parser.add_argument("--dari-log", default="", help="Baca dari berkas log serial yang sudah direkam.")
    args = parser.parse_args()

    if args.dari_log:
        baris = [ln.strip() for ln in Path(args.dari_log).read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    else:
        baris = baca_serial(args.port, 115200, args.timeout)

    ring = proses_baris(baris)
    print(json.dumps(ring, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
