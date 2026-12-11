#!/usr/bin/env python3
"""
Skrip resmi pengunduhan dan verifikasi SHA-256 tiga himpunan data UCI (Bagian 4 & 5.3.1).
Mengunduh langsung dari repositori resmi UCI Machine Learning Repository,
menghitung SHA-256 sebelum ekstraksi, menulis `data/checksums.sha256`,
dan memverifikasi ulang hash (bukti T-DAT-01).
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
CHECKSUM_FILE = ROOT / "data" / "checksums.sha256"
META_FILE = ROOT / "data" / "unduh_meta.json"

DATASETS = [
    {
        "kode": "D1",
        "nama_resmi": "Gas Sensor Array Under Flow Modulation",
        "halaman_uci": "https://archive.ics.uci.edu/dataset/308/gas+sensor+array+under+flow+modulation",
        "url_unduh": "https://archive.ics.uci.edu/static/public/308/gas+sensor+array+under+flow+modulation.zip",
        "doi": "10.24432/C5BG7G",
        "lisensi": "CC BY 4.0",
        "nama_berkas": "D1_flow_modulation.zip",
    },
    {
        "kode": "D2",
        "nama_resmi": "Gas Sensor Array Drift Dataset at Different Concentrations",
        "halaman_uci": "https://archive.ics.uci.edu/dataset/270/gas+sensor+array+drift+dataset",
        "url_unduh": "https://archive.ics.uci.edu/static/public/270/gas+sensor+array+drift+dataset+at+different+concentrations.zip",
        "doi": "10.24432/C5MK6M",
        "lisensi": "CC BY 4.0",
        "nama_berkas": "D2_drift_concentrations.zip",
    },
    {
        "kode": "D3",
        "nama_resmi": "Gas Sensor Array Under Dynamic Gas Mixtures",
        "halaman_uci": "https://archive.ics.uci.edu/dataset/322/gas+sensor+array+under+dynamic+gas+mixtures",
        "url_unduh": "https://archive.ics.uci.edu/static/public/322/gas+sensor+array+under+dynamic+gas+mixtures.zip",
        "doi": "10.24432/C5WP4C",
        "lisensi": "CC BY 4.0",
        "nama_berkas": "D3_dynamic_gas_mixtures.zip",
    },
]

CHUNK_SIZE = 1024 * 1024  # 1 MiB


def hitung_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(CHUNK_SIZE)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def unduh_berkas(url: str, tujuan: Path) -> int:
    tujuan.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "IoT5-5A-DatasetDownloader/1.0"})
    total = 0
    with urllib.request.urlopen(req, timeout=120) as resp, tujuan.open("wb") as out:
        while True:
            chunk = resp.read(CHUNK_SIZE)
            if not chunk:
                break
            out.write(chunk)
            total += len(chunk)
    return total


def verifikasi_checksums() -> bool:
    if not CHECKSUM_FILE.exists():
        print(f"GAGAL: {CHECKSUM_FILE} tidak ditemukan.", file=sys.stderr)
        return False

    semua_cocok = True
    for baris in CHECKSUM_FILE.read_text(encoding="utf-8").splitlines():
        baris = baris.strip()
        if not baris or baris.startswith("#"):
            continue
        expected, rel_path = baris.split("  ", 1)
        target = ROOT / rel_path
        if not target.exists():
            print(f"GAGAL: berkas hilang -> {rel_path}", file=sys.stderr)
            semua_cocok = False
            continue
        actual = hitung_sha256(target)
        if actual == expected:
            print(f"[OK] {rel_path}  {actual}")
        else:
            print(f"[TIDAK COCOK] {rel_path}: harap={expected} aktual={actual}", file=sys.stderr)
            semua_cocok = False
    return semua_cocok


def main() -> int:
    parser = argparse.ArgumentParser(description="Unduh & verifikasi SHA-256 dataset UCI (D1, D2, D3).")
    parser.add_argument("--verifikasi-saja", action="store_true", help="Hanya verifikasi hash tanpa mengunduh ulang.")
    parser.add_argument("--paksa", action="store_true", help="Unduh ulang meski berkas sudah ada.")
    args = parser.parse_args()

    if args.verifikasi_saja:
        return 0 if verifikasi_checksums() else 1

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    baris_checksum: list[str] = []
    meta_hasil: list[dict] = []

    for ds in DATASETS:
        tujuan = RAW_DIR / ds["nama_berkas"]
        rel_path = f"data/raw/{ds['nama_berkas']}"
        if tujuan.exists() and not args.paksa:
            ukuran = tujuan.stat().st_size
            print(f"[{ds['kode']}] Sudah ada ({ukuran:,} byte): {rel_path}")
        else:
            print(f"[{ds['kode']}] Mengunduh dari {ds['url_unduh']} ...")
            ukuran = unduh_berkas(ds["url_unduh"], tujuan)
            print(f"[{ds['kode']}] Selesai ({ukuran:,} byte) -> {rel_path}")

        sha = hitung_sha256(tujuan)
        waktu_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        baris_checksum.append(f"{sha}  {rel_path}")
        meta_hasil.append(
            {
                "kode": ds["kode"],
                "nama_resmi": ds["nama_resmi"],
                "halaman_uci": ds["halaman_uci"],
                "url_unduh": ds["url_unduh"],
                "doi": ds["doi"],
                "lisensi": ds["lisensi"],
                "berkas": rel_path,
                "ukuran_byte": ukuran,
                "sha256": sha,
                "tanggal_unduh_utc": waktu_utc,
            }
        )

    CHECKSUM_FILE.write_text("\n".join(baris_checksum) + "\n", encoding="utf-8")
    META_FILE.write_text(json.dumps(meta_hasil, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nDitulis: {CHECKSUM_FILE.relative_to(ROOT)} dan {META_FILE.relative_to(ROOT)}")

    print("\n--- Pemeriksaan ulang SHA-256 (T-DAT-01) ---")
    return 0 if verifikasi_checksums() else 1


if __name__ == "__main__":
    raise SystemExit(main())
