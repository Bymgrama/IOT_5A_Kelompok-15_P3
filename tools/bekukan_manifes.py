#!/usr/bin/env python3
"""
Skrip pembekuan manifes himpunan uji Tugas P3 (Bagian 6.4, bukti T-VAL-01 & T-VAL-02).
WAJIB dijalankan dan di-commit ke Git SEBELUM penyetelan / pelatihan model pertama!

Protokol D3 (Gambar 6.1):
- Satu kampanye tunggal (`ethylene_methane.txt`, tidak digabung dengan `ethylene_CO.txt`).
- Pembagian blok waktu berurutan: blok pengembangan (80% waktu awal), diikuti JEDA
  (minimal >= 1 panjang jendela; di sini 120 s = 12x panjang jendela) yang dibuang,
  lalu blok uji beku (sisa waktu akhir).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.muat import bangun_jendela_d3, muat_konfigurasi


def hitung_batas_blok_waktu(t_mulai: np.ndarray, t_akhir: np.ndarray, prop_dev: float, jeda_s: float) -> dict:
    t_awal_rekaman = float(t_mulai[0])
    t_akhir_rekaman = float(t_akhir[-1])
    durasi_total = t_akhir_rekaman - t_awal_rekaman
    batas_dev_s = t_awal_rekaman + prop_dev * durasi_total
    batas_uji_mulai_s = batas_dev_s + jeda_s

    idx_dev = np.where(t_akhir <= batas_dev_s)[0]
    idx_uji = np.where(t_mulai >= batas_uji_mulai_s)[0]
    idx_jeda = np.where((t_akhir > batas_dev_s) & (t_mulai < batas_uji_mulai_s))[0]

    # Verifikasi keras anti-kebocoran (T-VAL-01): tidak ada irisan indeks & jarak waktu >= jeda_s
    assert len(set(idx_dev.tolist()) & set(idx_uji.tolist())) == 0, "Irisan dev & uji!"
    assert float(t_mulai[idx_uji[0]] - t_akhir[idx_dev[-1]]) >= jeda_s - 1e-6, "Jeda kurang dari syarat!"

    return {
        "batas_dev_s": round(batas_dev_s, 2),
        "batas_uji_mulai_s": round(batas_uji_mulai_s, 2),
        "idx_dev": idx_dev,
        "idx_uji": idx_uji,
        "idx_jeda": idx_jeda,
    }


def main() -> int:
    cfg = muat_konfigurasi()
    paket = bangun_jendela_d3(cfg)
    t_mulai = paket["t_mulai"]
    t_akhir = paket["t_akhir"]
    meta = paket["meta"]

    prop_dev = float(cfg["pembagian"]["proporsi_pengembangan"])
    jeda_s = float(cfg["pembagian"]["lebar_jeda_s"])
    panjang_w = float(cfg["praproses"]["panjang_jendela_s"])
    if jeda_s < panjang_w:
        raise ValueError(f"Lebar jeda ({jeda_s}s) harus >= panjang jendela ({panjang_w}s).")

    batas = hitung_batas_blok_waktu(t_mulai, t_akhir, prop_dev, jeda_s)
    idx_dev = batas["idx_dev"]
    idx_uji = batas["idx_uji"]
    idx_jeda = batas["idx_jeda"]

    waktu_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifes = {
        "schema_version": "1.0",
        "kelompok": "5A-Kel15 (Zakhwal Bintang & M Guntur R)",
        "tugas": cfg["tugas"],
        "dataset": cfg["dataset"],
        "dataset_doi": cfg["dataset_doi"],
        "sha256_arsip_dataset": meta["sha256_arsip"],
        "kampanye": cfg["data"]["berkas_kampanye"],
        "protokol": cfg["pembagian"]["protokol"],
        "panjang_jendela_s": panjang_w,
        "langkah_geser_s": float(cfg["praproses"]["langkah_geser_s"]),
        "lebar_jeda_s": jeda_s,
        "baris_mentah_dibaca": meta["baris_dibaca"],
        "baris_dibuang_sensor_non_positif": meta["baris_dibuang_non_positif"],
        "baris_sisa_ekor_tak_penuh": meta["baris_sisa_ekor_tak_penuh"],
        "jumlah_jendela_total": meta["jumlah_jendela"],
        "jumlah_jendela_pengembangan": int(len(idx_dev)),
        "jumlah_jendela_dibuang_jeda": int(len(idx_jeda)),
        "jumlah_jendela_uji": int(len(idx_uji)),
        "indeks_jendela_pengembangan": [int(idx_dev[0]), int(idx_dev[-1])],
        "indeks_jendela_jeda_dibuang": [int(idx_jeda[0]), int(idx_jeda[-1])],
        "indeks_jendela_uji": [int(idx_uji[0]), int(idx_uji[-1])],
        "rentang_waktu_pengembangan_s": [round(float(t_mulai[idx_dev[0]]), 2), round(float(t_akhir[idx_dev[-1]]), 2)],
        "rentang_waktu_jeda_s": [round(float(t_akhir[idx_dev[-1]]), 2), round(float(t_mulai[idx_uji[0]]), 2)],
        "rentang_waktu_uji_s": [round(float(t_mulai[idx_uji[0]]), 2), round(float(t_akhir[idx_uji[-1]]), 2)],
        "jarak_waktu_aktual_jeda_s": round(float(t_mulai[idx_uji[0]] - t_akhir[idx_dev[-1]]), 2),
        "seed": int(cfg["seed"]),
        "dibekukan_pada": waktu_utc,
        "catatan": (
            "Dibekukan dan di-commit ke Git sebelum penyetelan/pelatihan model pertama (T-VAL-02). "
            "Hanya memakai kampanye tunggal ethylene_methane.txt; jeda 120 s (12x panjang jendela) "
            "dibuang antara blok pengembangan dan blok uji untuk mencegah kebocoran jendela dan transien."
        ),
    }

    out_json = ROOT / "hasil" / "manifes_uji.json"
    out_sha = ROOT / "hasil" / "manifes_uji.json.sha256"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    teks = json.dumps(manifes, indent=2, ensure_ascii=False) + "\n"
    out_json.write_text(teks, encoding="utf-8")

    h = hashlib.sha256(out_json.read_bytes()).hexdigest()
    out_sha.write_text(f"{h}  hasil/manifes_uji.json\n", encoding="utf-8")
    print(f"[OK] Manifes uji P3 dibekukan: {out_json}")
    print(f"     SHA-256: {h}")
    print(
        f"     Dev={len(idx_dev)} jendela, Jeda dibuang={len(idx_jeda)} jendela "
        f"({manifes['jarak_waktu_aktual_jeda_s']} s), Uji beku={len(idx_uji)} jendela."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
