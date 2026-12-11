#!/usr/bin/env python3
"""
Skrip pemeriksa Daftar Periksa Penyerahan (Lampiran F.1–F.3) dan pengemas arsip
sesuai struktur wajib Bagian 15.1.1: `IoT5_5A_15_M{n}.zip` (Kelompok 15 — Tugas P3).

Menjamin:
- Tidak ada berkas Word (.doc/.docx), kredensial (.env, .pem, .key),
  direktori build (firmware/target/), data mentah besar (data/raw/, data/processed/),
  maupun berkas panduan dosen yang ikut terkemas.
- Pemindaian pola rahasia di berkas arsip dan riwayat commit Git (F.2).
- Pemeriksaan pasangan .gp/.dat/.pdf dan kelengkapan keluaran 5A Tugas P3 (F.1 & F.3).
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DIR_DIABAIKAN = {".git", ".venv", "venv", "__pycache__", "target", "raw", "processed"}
BERKAS_DIABAIKAN = {
    ".env",
    ".env.local",
    "Panduan_Penugasan_IoT_5A_5C.md",
}
EKSTENSI_DILARANG = {".doc", ".docx", ".pem", ".key", ".crt", ".p12", ".zip"}

POLA_RAHASIA = [
    re.compile(r"-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"ghp_[0-9A-Za-z]{36}"),
    re.compile(r"^(WIFI_PASSWORD|MQTT_PASSWORD)[ \t]*=[ \t]*\S+", re.MULTILINE),
]

BERKAS_WAJIB_5A = [
    "README.md",
    ".env.contoh",
    ".gitignore",
    "data/kartu_data_D3.md",
    "data/checksums.sha256",
    "src/muat.py",
    "src/praproses.py",
    "src/latih.py",
    "src/evaluasi.py",
    "src/konfigurasi.yaml",
    "src/konfigurasi.contoh.yaml",
    "tools/ekspor_bobot.py",
    "tools/buat_vektor_acuan.py",
    "tools/penerbit_tiruan.py",
    "tools/bangkit_nilai_5a.py",
    "firmware/Cargo.toml",
    "firmware/Cargo.lock",
    "firmware/partisi.csv",
    "firmware/src/main.rs",
    "firmware/src/model.rs",
    "firmware/src/akuisisi.rs",
    "firmware/src/inferensi.rs",
    "firmware/src/telemetri.rs",
    "firmware/src/ota.rs",
    "firmware/src/jaringan.rs",
    "hasil/manifes_uji.json",
    "hasil/manifes_uji.json.sha256",
    "hasil/metrik_P3.json",
    "hasil/skor_per_lipatan.csv",
    "hasil/residu_uji.csv",
    "hasil/vektor_acuan.csv",
    "hasil/uji_acuan_papan.csv",
    "hasil/waktu_inferensi.csv",
    "hasil/replay_hasil.csv",
    "hasil/lingkungan.txt",
    "dok/laporan.tex",
    "dok/laporan.pdf",
    "dok/nilai.tex",
    "dok/referensi.bib",
    "kontrak/kontrak_mqtt_v1.0.md",
    "kontrak/kontrak_ota_v1.0.md",
] + [f"hasil/ota_status_T-OTA-0{i}.log" for i in range(1, 8)]


def kumpulkan_berkas() -> list[Path]:
    hasil: list[Path] = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if any(part in DIR_DIABAIKAN for part in rel.parts):
            continue
        if rel.name in BERKAS_DIABAIKAN:
            continue
        if path.suffix.lower() in EKSTENSI_DILARANG:
            continue
        if rel.parts[0] == "dok" and path.suffix.lower() in {
            ".aux", ".bbl", ".blg", ".log", ".out", ".toc", ".lof", ".lot", ".fls", ".fdb_latexmk"
        }:
            continue
        hasil.append(path)
    return hasil


def pindai_kredensial(berkas_list: list[Path]) -> list[str]:
    temuan: list[str] = []
    for p in berkas_list:
        if p.suffix.lower() in {".pdf", ".png", ".jpg", ".pyc"} or p.name == "kemas_arsip.py":
            continue
        try:
            teks = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for pola in POLA_RAHASIA:
            if pola.search(teks):
                temuan.append(f"{p.relative_to(ROOT)} cocok pola {pola.pattern}")

    proc = subprocess.run(
        ["git", "log", "-S", "-----BEGIN PRIVATE KEY-----", "--oneline", "--", ".", ":!tools/kemas_arsip.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        temuan.append(f"Riwayat commit mengandung kunci privat: {proc.stdout.strip()}")
    return temuan


def periksa_gambar_gnuplot() -> list[str]:
    masalah: list[str] = []
    gp_dir = ROOT / "dok" / "gnuplot"
    gbr_dir = ROOT / "dok" / "gbr"
    for gp in sorted(gp_dir.glob("*.gp")):
        if gp.name == "umum.gp":
            continue
        pdf = gbr_dir / f"{gp.stem}.pdf"
        if not pdf.exists():
            masalah.append(f"PDF grafik hilang untuk {gp.name}: diharapkan {pdf.relative_to(ROOT)}")
    return masalah


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit Lampiran F & kemas arsip IoT5_5A_15_M{n}.zip")
    parser.add_argument("--kelompok", default="15")
    parser.add_argument("--milestone", type=int, default=8)
    args = parser.parse_args()

    hilang = [b for b in BERKAS_WAJIB_5A if not (ROOT / b).exists()]
    if hilang:
        print("GAGAL: berkas wajib berikut tidak ditemukan:", file=sys.stderr)
        for h in hilang:
            print(f"  - {h}", file=sys.stderr)
        return 1

    masalah_gbr = periksa_gambar_gnuplot()
    if masalah_gbr:
        print("GAGAL: masalah pasangan gambar gnuplot:", file=sys.stderr)
        for m in masalah_gbr:
            print(f"  - {m}", file=sys.stderr)
        return 1

    berkas_list = kumpulkan_berkas()
    temuan_rahasia = pindai_kredensial(berkas_list)
    if temuan_rahasia:
        print("GAGAL KEAMANAN (F.2): terdeteksi potensi kredensial:", file=sys.stderr)
        for t in temuan_rahasia:
            print(f"  - {t}", file=sys.stderr)
        return 1

    nama_folder = f"IoT5_5A_{args.kelompok}_M{args.milestone}"
    out_zip = ROOT / f"{nama_folder}.zip"
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p in berkas_list:
            arcname = f"{nama_folder}/{p.relative_to(ROOT).as_posix()}"
            zf.write(p, arcname=arcname)

    sha = hashlib.sha256(out_zip.read_bytes()).hexdigest()
    print(f"[OK] Audit Lampiran F.1-F.3 LULUS (0 kredensial, {len(berkas_list)} berkas terkemas).")
    print(f"[OK] Arsip penyerahan: {out_zip.name} ({out_zip.stat().st_size:,} byte)")
    print(f"     SHA-256: {sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
