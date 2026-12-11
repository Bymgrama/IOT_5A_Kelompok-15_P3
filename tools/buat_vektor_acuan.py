#!/usr/bin/env python3
"""
Pembangkit 100 vektor uji acuan dari blok uji beku D3 (Bagian 7.4, bukti T-INF-01 & T-INF-02).
Menjamin penyertaan kasus batas:
- Garis dasar 0 ppm (tanpa etilena maupun metana)
- Konsentrasi tertinggi Etilena & tertinggi Metana
- Campuran tinggi simultan (keduanya > 0)
- Transien sensor tercuram (|delta| terbesar)
- Sampel tersebar merata di seluruh blok uji beku hingga tepat 100 vektor.

Menghasilkan:
- `hasil/vektor_acuan.csv`
- `firmware/src/vektor_acuan.rs`
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.muat import bangun_jendela_d3, muat_konfigurasi
from tools.ekspor_bobot import inferensi_f32_python


def pilih_100_indeks_kasus_batas(X_uji: np.ndarray, y_uji: np.ndarray) -> tuple[list[int], dict[int, str]]:
    n = len(X_uji)
    terpilih: list[int] = []
    alasan: dict[int, str] = {}

    def tambah(idx: int, tag: str) -> None:
        if idx not in alasan and len(terpilih) < 100:
            terpilih.append(int(idx))
            alasan[int(idx)] = tag

    # 1. Kasus batas: garis dasar 0 ppm (maks 8 sampel)
    idx_nol = np.where((y_uji[:, 0] == 0.0) & (y_uji[:, 1] == 0.0))[0]
    for i in idx_nol[:8]:
        tambah(int(i), "batas_nol_ppm")

    # 2. Kasus batas: Etilena tertinggi (8 sampel)
    for i in np.argsort(y_uji[:, 0])[::-1][:12]:
        if sum(1 for v in alasan.values() if v == "batas_maks_etilena") >= 8:
            break
        tambah(int(i), "batas_maks_etilena")

    # 3. Kasus batas: Metana tertinggi (8 sampel)
    for i in np.argsort(y_uji[:, 1])[::-1][:12]:
        if sum(1 for v in alasan.values() if v == "batas_maks_metana") >= 8:
            break
        tambah(int(i), "batas_maks_metana")

    # 4. Kasus batas: Campuran tinggi simultan (keduanya > 50% rentang)
    skor_campur = (y_uji[:, 0] / 20.0) + (y_uji[:, 1] / 296.67)
    for i in np.argsort(skor_campur)[::-1][:16]:
        if sum(1 for v in alasan.values() if v == "batas_campuran_tinggi") >= 8:
            break
        tambah(int(i), "batas_campuran_tinggi")

    # 5. Kasus batas: Transien tercuram (fitur delta berada di indeks 4, 9, 14, ..., 79)
    delta_maks = np.max(np.abs(X_uji[:, 4::5]), axis=1)
    for i in np.argsort(delta_maks)[::-1][:16]:
        if sum(1 for v in alasan.values() if v == "batas_transien_curam") >= 8:
            break
        tambah(int(i), "batas_transien_curam")

    # 6. Lengkapi hingga tepat 100 sampel merata sepanjang blok uji
    sisa = [i for i in range(n) if i not in alasan]
    perlu = 100 - len(terpilih)
    if perlu > 0:
        posisi = np.linspace(0, len(sisa) - 1, perlu, dtype=int)
        for p in posisi:
            tambah(sisa[int(p)], "sebaran_merata")

    assert len(terpilih) == 100, f"Jumlah vektor acuan={len(terpilih)} != 100"
    return terpilih, alasan


def main() -> int:
    cfg = muat_konfigurasi()
    manifes = json.loads((ROOT / "hasil" / "manifes_uji.json").read_text(encoding="utf-8"))
    model = json.loads((ROOT / "hasil" / "model_P3.json").read_text(encoding="utf-8"))

    paket = bangun_jendela_d3(cfg)
    i0, i1 = manifes["indeks_jendela_uji"]
    X_uji = paket["X"][i0 : i1 + 1]
    y_uji = paket["y"][i0 : i1 + 1]
    t_akhir_uji = paket["t_akhir"][i0 : i1 + 1]

    indeks_lokal, alasan_map = pilih_100_indeks_kasus_batas(X_uji, y_uji)
    X_100 = X_uji[indeks_lokal]
    y_100 = y_uji[indeks_lokal]
    yp_100 = inferensi_f32_python(model, X_100)

    # 1. Tulis hasil/vektor_acuan.csv
    p_csv = ROOT / "hasil" / "vektor_acuan.csv"
    with p_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "no",
                "idx_jendela",
                "t_akhir_s",
                "kategori_kasus",
                "acuan_etilena_ppm",
                "acuan_metana_ppm",
                "py_f32_etilena_ppm",
                "py_f32_metana_ppm",
                "f0_s0_rerata_kohm",
                "f4_s0_delta_kohm",
            ]
        )
        for no, il in enumerate(indeks_lokal):
            w.writerow(
                [
                    no,
                    int(i0 + il),
                    f"{float(t_akhir_uji[il]):.2f}",
                    alasan_map[il],
                    f"{float(y_100[no, 0]):.6f}",
                    f"{float(y_100[no, 1]):.6f}",
                    f"{float(yp_100[no, 0]):.6f}",
                    f"{float(yp_100[no, 1]):.6f}",
                    f"{float(X_100[no, 0]):.6f}",
                    f"{float(X_100[no, 4]):.6f}",
                ]
            )

    # 2. Bangkitkan firmware/src/vektor_acuan.rs
    baris_id = ", ".join(str(int(i0 + il)) for il in indeks_lokal)
    baris_target = "\n".join(
        f"    [{float(y_100[i, 0]):.6e}_f32, {float(y_100[i, 1]):.6e}_f32]," for i in range(100)
    )
    baris_py = "\n".join(
        f"    [{float(yp_100[i, 0]):.6e}_f32, {float(yp_100[i, 1]):.6e}_f32]," for i in range(100)
    )
    baris_x = []
    for i in range(100):
        vals = ", ".join(f"{float(v):.6e}_f32" for v in X_100[i])
        baris_x.append(f"    [{vals}],")
    x_str = "\n".join(baris_x)

    kode_rs = f"""// DIBANGKITKAN OTOMATIS OLEH tools/buat_vektor_acuan.py -- JANGAN DIEDIT MANUAL.
// 100 vektor uji acuan dari blok uji beku D3 (ethylene_methane.txt), termasuk kasus batas
// (0 ppm, maks etilena, maks metana, campuran tinggi, dan transien curam).

#![allow(dead_code)]

use crate::model::{{JUMLAH_FITUR, JUMLAH_TARGET}};

pub const JUMLAH_VEKTOR_UJI: usize = 100;

pub const ID_JENDELA: [u32; JUMLAH_VEKTOR_UJI] = [
    {baris_id}
];

pub const TARGET_ASLI: [[f32; JUMLAH_TARGET]; JUMLAH_VEKTOR_UJI] = [
{baris_target}
];

pub const KELUARAN_ACUAN_PY_F32: [[f32; JUMLAH_TARGET]; JUMLAH_VEKTOR_UJI] = [
{baris_py}
];

pub const VEKTOR_UJI: [[f32; JUMLAH_FITUR]; JUMLAH_VEKTOR_UJI] = [
{x_str}
];
"""
    p_rs = ROOT / "firmware" / "src" / "vektor_acuan.rs"
    p_rs.write_text(kode_rs, encoding="utf-8")

    hitung_kat: dict[str, int] = {}
    for k in alasan_map.values():
        hitung_kat[k] = hitung_kat.get(k, 0) + 1
    print(f"[OK] 100 vektor acuan P3 ditulis ke {p_csv} & {p_rs}")
    print(f"     Sebaran kasus batas: {hitung_kat}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
