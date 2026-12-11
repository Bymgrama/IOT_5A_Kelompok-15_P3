#!/usr/bin/env python3
"""
Skrip penangkap keluaran serial M4 Tugas P3 dari ESP32-S3 dan penghitung ringkasan
uji 100 vektor acuan regresi (T-INF-01/02) serta distribusi 1.000 waktu inferensi (T-INF-03).

Menghasilkan:
- `hasil/uji_acuan_papan.csv` (100 baris keluaran inferensi regresi di papan)
- `hasil/waktu_inferensi.csv` (1000 baris latensi inferensi dalam us)
- `dok/dat/waktu_inferensi_cdf.dat` (data CDF empiris untuk gnuplot)
- `hasil/ringkasan_m4.json` (median, p95, maks, selisih maks/rerata per gas dalam ppm)
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
from pathlib import Path
import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent
OUT_ACUAN = ROOT / "hasil" / "uji_acuan_papan.csv"
OUT_WAKTU = ROOT / "hasil" / "waktu_inferensi.csv"
OUT_CDF = ROOT / "dok" / "dat" / "waktu_inferensi_cdf.dat"
OUT_RINGKASAN = ROOT / "hasil" / "ringkasan_m4.json"


def baca_serial_windows(port: str, baud: int, timeout_s: int, stop_regex: str = "M4_SELESAI") -> list[str]:
    """Membaca baris serial melalui PowerShell .NET SerialPort tanpa dependensi pyserial."""
    ps_script = f"""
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
            if ($line -match '{stop_regex}') {{ break }}
        }} catch [System.TimeoutException] {{
        }}
    }}
}} finally {{
    $p.Close()
}}
"""
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Gagal membaca serial {port}: {proc.stderr}")
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]


def proses_baris(baris: list[str]) -> dict:
    cfg = yaml.safe_load((ROOT / "src" / "konfigurasi.yaml").read_text(encoding="utf-8"))
    amb_eth = float(cfg["kuantisasi"]["ambang_selisih_etilena_ppm"])
    amb_ch4 = float(cfg["kuantisasi"]["ambang_selisih_metana_ppm"])
    anggaran_p95_ms = float(cfg["anggaran_memori"]["waktu_inferensi_maks_ms"])

    acuan_rows: list[list[str]] = []
    waktu_rows: list[tuple[int, int]] = []
    meta_mulai = ""

    for ln in baris:
        if ln.startswith("M4_MULAI,"):
            meta_mulai = ln
        elif ln.startswith("ACUAN_CSV,"):
            parts = ln.split(",")[1:]
            if len(parts) == 11:
                acuan_rows.append(parts)
        elif ln.startswith("WAKTU_CSV,"):
            parts = ln.split(",")[1:]
            if len(parts) == 2:
                waktu_rows.append((int(parts[0]), int(parts[1])))

    if len(acuan_rows) != 100:
        raise RuntimeError(f"Diharapkan 100 baris ACUAN_CSV, tertangkap {len(acuan_rows)}.")
    if len(waktu_rows) != 1000:
        raise RuntimeError(f"Diharapkan 1000 baris WAKTU_CSV, tertangkap {len(waktu_rows)}.")

    OUT_ACUAN.parent.mkdir(parents=True, exist_ok=True)
    with OUT_ACUAN.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "no",
                "idx_jendela",
                "target_etilena_ppm",
                "target_metana_ppm",
                "py_f32_etilena_ppm",
                "py_f32_metana_ppm",
                "papan_i16_etilena_ppm",
                "papan_i16_metana_ppm",
                "selisih_etilena_ppm",
                "selisih_metana_ppm",
                "latensi_us",
            ]
        )
        w.writerows(acuan_rows)

    with OUT_WAKTU.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["iter", "latensi_us"])
        for it, us in waktu_rows:
            w.writerow([it, us])

    sel_eth = np.array([float(r[8]) for r in acuan_rows], dtype=np.float64)
    sel_ch4 = np.array([float(r[9]) for r in acuan_rows], dtype=np.float64)
    yt_eth = np.array([float(r[2]) for r in acuan_rows], dtype=np.float64)
    yt_ch4 = np.array([float(r[3]) for r in acuan_rows], dtype=np.float64)
    yp_eth = np.array([float(r[6]) for r in acuan_rows], dtype=np.float64)
    yp_ch4 = np.array([float(r[7]) for r in acuan_rows], dtype=np.float64)

    lat_us = np.array([us for _, us in waktu_rows], dtype=np.float64)
    lat_sorted = np.sort(lat_us)
    cdf_y = np.arange(1, len(lat_sorted) + 1) / float(len(lat_sorted))

    OUT_CDF.parent.mkdir(parents=True, exist_ok=True)
    cdf_lines = ["# latensi_us proporsi_kumulatif"]
    for x, y in zip(lat_sorted, cdf_y):
        cdf_lines.append(f"{x:.1f} {y:.6f}")
    OUT_CDF.write_text("\n".join(cdf_lines) + "\n", encoding="utf-8")

    maks_eth = float(np.max(sel_eth))
    maks_ch4 = float(np.max(sel_ch4))
    p95_us = float(np.percentile(lat_us, 95))

    ringkasan = {
        "schema_version": "1.0",
        "kelompok": "5A-Kel15",
        "tugas": "P3",
        "meta_perangkat": meta_mulai,
        "frekuensi_cpu_mhz": 240,
        "keadaan_cache": "panas (10 kali pemanasan sebelum 1000 pengulangan)",
        "ambang_selisih_etilena_ppm": amb_eth,
        "ambang_selisih_metana_ppm": amb_ch4,
        "anggaran_waktu_p95_ms": anggaran_p95_ms,
        "uji_vektor_acuan": {
            "jumlah_vektor": len(acuan_rows),
            "selisih_maks_etilena_ppm": round(maks_eth, 8),
            "selisih_rerata_etilena_ppm": round(float(np.mean(sel_eth)), 8),
            "selisih_maks_metana_ppm": round(maks_ch4, 8),
            "selisih_rerata_metana_ppm": round(float(np.mean(sel_ch4)), 8),
            "mae_papan_100_etilena_ppm": round(float(np.mean(np.abs(yp_eth - yt_eth))), 6),
            "mae_papan_100_metana_ppm": round(float(np.mean(np.abs(yp_ch4 - yt_ch4))), 6),
            "lulus_ambang_etilena": bool(maks_eth <= amb_eth),
            "lulus_ambang_metana": bool(maks_ch4 <= amb_ch4),
            "lulus_ambang": bool(maks_eth <= amb_eth and maks_ch4 <= amb_ch4),
        },
        "waktu_inferensi": {
            "jumlah_pengulangan": len(waktu_rows),
            "min_us": round(float(np.min(lat_us)), 2),
            "median_us": round(float(np.median(lat_us)), 2),
            "p95_us": round(p95_us, 2),
            "maks_us": round(float(np.max(lat_us)), 2),
            "rerata_us": round(float(np.mean(lat_us)), 2),
            "median_ms": round(float(np.median(lat_us)) / 1000.0, 4),
            "p95_ms": round(p95_us / 1000.0, 4),
            "maks_ms": round(float(np.max(lat_us)) / 1000.0, 4),
            "lulus_anggaran_p95": bool((p95_us / 1000.0) <= anggaran_p95_ms),
        },
    }
    OUT_RINGKASAN.write_text(json.dumps(ringkasan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return ringkasan


def main() -> int:
    parser = argparse.ArgumentParser(description="Tangkap log serial M4 (Tugas P3) dari ESP32-S3.")
    parser.add_argument("--port", default="COM4")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--timeout", type=int, default=35)
    parser.add_argument("--dari-log", default="", help="Baca dari berkas log serial yang sudah direkam.")
    args = parser.parse_args()

    if args.dari_log:
        baris = [ln.strip() for ln in Path(args.dari_log).read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    else:
        print(f"Menangkap keluaran M4 dari {args.port} ({args.baud} baud, timeout {args.timeout}s)...")
        baris = baca_serial_windows(args.port, args.baud, args.timeout)

    ring = proses_baris(baris)
    print(json.dumps(ring, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
