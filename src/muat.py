#!/usr/bin/env python3
"""
Modul pembacaan bertahap (chunked streaming) dan ekstraksi jendela waktu Dataset D3
(Gas Sensor Array Under Dynamic Gas Mixtures, DOI: 10.24432/C5WP4C).

Mematuhi Bagian 4.2.3 & 5.3.1:
- Verifikasi SHA-256 arsip sebelum diekstrak/dibaca.
- Membaca berkas kampanye `ethylene_methane.txt` secara bertahap (tidak memuat 4,17 juta
  baris sekaligus ke RAM).
- Menyaring baris dengan pembacaan sensor <= 0 sebelum konversi `kOhm = 40000 / Si`,
  lalu mencatat jumlah baris terbaca dan terbuang secara eksplisit.
- Membangun jendela waktu berindeks (t_mulai, t_akhir) dan mengekstrak 5 fitur transien
  per sensor (rerata, simpangan, min, maks, delta) -> 80 fitur per jendela.
- Menyimpan hasil ekstraksi jendela ke berkas perantara `.npz` agar deterministik & cepat.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
import numpy as np
import yaml

from src.praproses import konversi_resistansi_kohm

ROOT = Path(__file__).resolve().parent.parent


def muat_konfigurasi(path: Path | None = None) -> dict:
    p = path or (ROOT / "src" / "konfigurasi.yaml")
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def hitung_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verifikasi_arsip_d3(cfg: dict) -> str:
    arsip = ROOT / cfg["data"]["arsip_zip"]
    berkas_cs = ROOT / cfg["data"]["berkas_checksum"]
    if not arsip.exists():
        raise FileNotFoundError(f"Arsip D3 tidak ditemukan: {arsip}")
    if not berkas_cs.exists():
        raise FileNotFoundError(f"Berkas checksum tidak ditemukan: {berkas_cs}")

    aktual = hitung_sha256(arsip)
    rel_target = cfg["data"]["arsip_zip"].replace("\\", "/")
    harapan = None
    for baris in berkas_cs.read_text(encoding="utf-8").splitlines():
        baris = baris.strip()
        if not baris or baris.startswith("#"):
            continue
        h_hex, rel = baris.split("  ", 1)
        if rel.replace("\\", "/") == rel_target:
            harapan = h_hex
            break
    if harapan is None:
        raise ValueError(f"Entri {rel_target} tidak ada di {berkas_cs}")
    if aktual != harapan:
        raise ValueError(f"SHA-256 arsip D3 tidak cocok! harap={harapan} aktual={aktual}")
    return aktual


def ekstrak_fitur_satu_jendela(blok_r: np.ndarray) -> np.ndarray:
    """
    blok_r: shape (W, 16) resistansi sensor dalam kOhm.
    Keluaran: vektor 80 fitur (urutan per sensor: rerata, simpangan, min, maks, delta).
    """
    rerata = np.mean(blok_r, axis=0)
    simpangan = np.std(blok_r, axis=0, ddof=0)
    nilai_min = np.min(blok_r, axis=0)
    nilai_maks = np.max(blok_r, axis=0)
    delta = blok_r[-1, :] - blok_r[0, :]
    # Susun [s0_mean, s0_std, s0_min, s0_max, s0_delta, s1_mean, ...]
    gabung = np.stack([rerata, simpangan, nilai_min, nilai_maks, delta], axis=1)
    return gabung.reshape(-1).astype(np.float32)


def bangun_jendela_d3(cfg: dict, paksa: bool = False) -> dict:
    """
    Membaca berkas kampanye D3 secara bertahap (chunked), menyaring baris Si <= 0,
    mengonversi ke resistansi kOhm, membangun jendela berurutan, dan menyimpan ke cache `.npz`.
    """
    sha_arsip = verifikasi_arsip_d3(cfg)
    cache_path = ROOT / cfg["data"]["berkas_fitur_cache"]
    if cache_path.exists() and not paksa:
        data = np.load(cache_path, allow_pickle=False)
        meta = json.loads(str(data["meta_json"]))
        if (
            meta.get("sha256_arsip") == sha_arsip
            and meta.get("berkas_kampanye") == cfg["data"]["berkas_kampanye"]
            and meta.get("baris_per_jendela") == int(cfg["praproses"]["baris_per_jendela"])
        ):
            return {
                "X": data["X"],
                "y": data["y"],
                "t_mulai": data["t_mulai"],
                "t_akhir": data["t_akhir"],
                "meta": meta,
            }

    arsip = ROOT / cfg["data"]["arsip_zip"]
    kampanye = cfg["data"]["berkas_kampanye"]
    pembilang = float(cfg["praproses"]["konversi_resistansi_pembilang"])
    w_baris = int(cfg["praproses"]["baris_per_jendela"])
    buang_non_pos = bool(cfg["praproses"]["buang_sensor_non_positif"])

    baris_dibaca = 0
    baris_kolom_rusak = 0
    baris_dibuang_non_positif = 0
    baris_sisa_ekor = 0

    buf_t = np.empty(w_baris, dtype=np.float64)
    buf_y = np.empty((w_baris, 2), dtype=np.float64)  # [etilena, metana]
    buf_s = np.empty((w_baris, 16), dtype=np.float64)
    pos = 0

    list_X: list[np.ndarray] = []
    list_y: list[np.ndarray] = []
    list_t0: list[float] = []
    list_t1: list[float] = []

    with zipfile.ZipFile(arsip, "r") as zf:
        with zf.open(kampanye, "r") as raw_f:
            text_f = io.TextIOWrapper(raw_f, encoding="utf-8", errors="replace")
            header = text_f.readline().strip()
            for line in text_f:
                parts = line.split()
                if not parts:
                    continue
                baris_dibaca += 1
                if len(parts) != 19:
                    baris_kolom_rusak += 1
                    continue
                vals = [float(x) for x in parts]
                # Urutan kolom berkas ethylene_methane.txt:
                # 0: Time (s), 1: Methane conc (ppm), 2: Ethylene conc (ppm), 3..18: 16 sensor
                s16 = vals[3:19]
                if buang_non_pos and any(v <= 0.0 for v in s16):
                    baris_dibuang_non_positif += 1
                    continue

                buf_t[pos] = vals[0]
                # Urutan target konsisten dengan konfigurasi: [etilena, metana]
                buf_y[pos, 0] = vals[2]
                buf_y[pos, 1] = vals[1]
                buf_s[pos, :] = s16
                pos += 1

                if pos == w_baris:
                    blok_r = konversi_resistansi_kohm(buf_s, pembilang=pembilang)
                    list_X.append(ekstrak_fitur_satu_jendela(blok_r))
                    # Target pada akhir jendela (sesuai konfigurasi agregasi_target = akhir_jendela)
                    list_y.append(buf_y[-1, :].astype(np.float32).copy())
                    list_t0.append(float(buf_t[0]))
                    list_t1.append(float(buf_t[-1]))
                    pos = 0

    baris_sisa_ekor = pos
    X = np.vstack(list_X).astype(np.float32)
    y = np.vstack(list_y).astype(np.float32)
    t_mulai = np.array(list_t0, dtype=np.float64)
    t_akhir = np.array(list_t1, dtype=np.float64)

    meta = {
        "sha256_arsip": sha_arsip,
        "berkas_kampanye": kampanye,
        "header": header,
        "baris_dibaca": int(baris_dibaca),
        "baris_kolom_rusak": int(baris_kolom_rusak),
        "baris_dibuang_non_positif": int(baris_dibuang_non_positif),
        "baris_sisa_ekor_tak_penuh": int(baris_sisa_ekor),
        "baris_dipakai_jendela": int(len(list_X) * w_baris),
        "baris_per_jendela": int(w_baris),
        "jumlah_jendela": int(X.shape[0]),
        "jumlah_fitur": int(X.shape[1]),
        "rentang_waktu_s": [round(float(t_mulai[0]), 2), round(float(t_akhir[-1]), 2)],
        "target_etilena_min_maks_ppm": [round(float(y[:, 0].min()), 4), round(float(y[:, 0].max()), 4)],
        "target_metana_min_maks_ppm": [round(float(y[:, 1].min()), 4), round(float(y[:, 1].max()), 4)],
    }

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        cache_path,
        X=X,
        y=y,
        t_mulai=t_mulai,
        t_akhir=t_akhir,
        meta_json=json.dumps(meta, ensure_ascii=False),
    )
    return {"X": X, "y": y, "t_mulai": t_mulai, "t_akhir": t_akhir, "meta": meta}


if __name__ == "__main__":
    cfg = muat_konfigurasi()
    hasil = bangun_jendela_d3(cfg)
    print(json.dumps(hasil["meta"], indent=2, ensure_ascii=False))
