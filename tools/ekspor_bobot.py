#!/usr/bin/env python3
"""
Skrip kuantisasi (Gerbang Mutu G3), verifikasi anggaran memori (T-MOD-03), dan
pembangkit otomatis `firmware/src/model.rs` untuk Tugas P3 (Regresi D3).

Menguji skema `int8` terlebih dahulu sesuai `src/konfigurasi.yaml`; bila selisih
keluaran terhadap Python f32 melampaui ambang ppm yang ditetapkan sebelumnya,
kegagalan dicatat jujur pada `hasil/kuantisasi_simulasi.json` lalu kuantisasi
diulang menggunakan `i16` fixed-point simetris per baris.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.evaluasi import hitung_metrik_regresi
from src.muat import bangun_jendela_d3, muat_konfigurasi


def kuantisasi_matriks_per_baris(W: np.ndarray, qmax: int, dtype: np.dtype) -> tuple[np.ndarray, np.ndarray]:
    n_baris = W.shape[0]
    W_q = np.zeros_like(W, dtype=dtype)
    skala = np.ones(n_baris, dtype=np.float32)
    for i in range(n_baris):
        maks = float(np.max(np.abs(W[i])))
        s = maks / float(qmax) if maks > 1e-12 else 1.0
        skala[i] = np.float32(s)
        q = np.rint(W[i] / s)
        W_q[i] = np.clip(q, -qmax, qmax).astype(dtype)
    return W_q, skala


def inferensi_f32_python(model: dict, X: np.ndarray) -> np.ndarray:
    rerata = np.asarray(model["rerata"], dtype=np.float32)
    skala = np.asarray(model["skala"], dtype=np.float32)
    z_clip = float(model.get("z_clip", 10.0))
    z = np.clip((X.astype(np.float32) - rerata) / skala, -z_clip, z_clip).astype(np.float32)

    if model["tipe"] == "mlp_relu":
        W1 = np.asarray(model["W1"], dtype=np.float32)
        b1 = np.asarray(model["b1"], dtype=np.float32)
        W2 = np.asarray(model["W2"], dtype=np.float32)
        b2 = np.asarray(model["b2"], dtype=np.float32)
        h = np.maximum(0.0, z @ W1.T + b1).astype(np.float32)
        return (h @ W2.T + b2).astype(np.float32)
    else:
        W = np.asarray(model["W"], dtype=np.float32)
        b = np.asarray(model["b"], dtype=np.float32)
        return (z @ W.T + b).astype(np.float32)


def simulasi_kuantisasi(model: dict, X: np.ndarray, bits: int) -> tuple[np.ndarray, dict]:
    qmax = 127 if bits == 8 else 32767
    dtype = np.int8 if bits == 8 else np.int16
    rerata = np.asarray(model["rerata"], dtype=np.float32)
    skala = np.asarray(model["skala"], dtype=np.float32)
    z_clip = float(model.get("z_clip", 10.0))
    z = np.clip((X.astype(np.float32) - rerata) / skala, -z_clip, z_clip).astype(np.float32)

    if model["tipe"] == "mlp_relu":
        W1 = np.asarray(model["W1"], dtype=np.float32)
        b1 = np.asarray(model["b1"], dtype=np.float32)
        W2 = np.asarray(model["W2"], dtype=np.float32)
        b2 = np.asarray(model["b2"], dtype=np.float32)

        W1_q, s1 = kuantisasi_matriks_per_baris(W1, qmax, dtype)
        W2_q, s2 = kuantisasi_matriks_per_baris(W2, qmax, dtype)

        # Hitung persis seperti aritmetika f32 di firmware Rust
        dot1 = z @ W1_q.astype(np.float32).T
        h = np.maximum(0.0, b1[None, :] + dot1 * s1[None, :]).astype(np.float32)
        dot2 = h @ W2_q.astype(np.float32).T
        yp = (b2[None, :] + dot2 * s2[None, :]).astype(np.float32)

        bobot_byte = (
            W1_q.nbytes + s1.nbytes + b1.nbytes
            + W2_q.nbytes + s2.nbytes + b2.nbytes
            + rerata.nbytes + skala.nbytes
        )
        penyangga_byte = (X.shape[1] + W1.shape[0] + W2.shape[0]) * 4
        art = {
            "bits": bits,
            "rust_type": "i8" if bits == 8 else "i16",
            "W1_q": W1_q,
            "s1": s1,
            "b1": b1,
            "W2_q": W2_q,
            "s2": s2,
            "b2": b2,
            "bobot_total_byte": int(bobot_byte),
            "penyangga_kerja_byte": int(penyangga_byte),
        }
        return yp, art
    else:
        W = np.asarray(model["W"], dtype=np.float32)
        b = np.asarray(model["b"], dtype=np.float32)
        W_q, s = kuantisasi_matriks_per_baris(W, qmax, dtype)
        dot = z @ W_q.astype(np.float32).T
        yp = (b[None, :] + dot * s[None, :]).astype(np.float32)
        bobot_byte = W_q.nbytes + s.nbytes + b.nbytes + rerata.nbytes + skala.nbytes
        penyangga_byte = (X.shape[1] + W.shape[0]) * 4
        art = {
            "bits": bits,
            "rust_type": "i8" if bits == 8 else "i16",
            "W_q": W_q,
            "s": s,
            "b": b,
            "bobot_total_byte": int(bobot_byte),
            "penyangga_kerja_byte": int(penyangga_byte),
        }
        return yp, art


def fmt_f32_list(vals: np.ndarray, per_baris: int = 8) -> str:
    items = [f"{float(v):.8e}_f32" for v in vals]
    baris = []
    for i in range(0, len(items), per_baris):
        baris.append("    " + ", ".join(items[i : i + per_baris]) + ",")
    return "\n".join(baris)


def fmt_int_matriks(M: np.ndarray, per_baris: int = 16) -> str:
    baris_out = []
    for row in M:
        baris_out.append("    [")
        items = [str(int(v)) for v in row]
        for i in range(0, len(items), per_baris):
            baris_out.append("        " + ", ".join(items[i : i + per_baris]) + ",")
        baris_out.append("    ],")
    return "\n".join(baris_out)


def tulis_model_rs(model: dict, sha_model: str, art: dict, skema_nama: str) -> str:
    n_fitur = int(model["jumlah_fitur"])
    n_target = len(model["nama_target"])
    z_clip = float(model.get("z_clip", 10.0))
    rerata = np.asarray(model["rerata"], dtype=np.float32)
    skala = np.asarray(model["skala"], dtype=np.float32)

    if model["tipe"] != "mlp_relu":
        raise NotImplementedError("Generator model.rs ini mengharapkan model terpilih mlp_relu.")

    n_hidden = int(model["hidden"][0])
    kode = f"""// DIBANGKITKAN OTOMATIS OLEH tools/ekspor_bobot.py -- JANGAN DIEDIT MANUAL.
// kelompok     : 5A-Kel15 (Zakhwal Bintang & M Guntur R)
// sumber_model : hasil/model_P3.json
// sha256_model : {sha_model}
// seed         : {model['seed']}
// arsitektur   : MLP ReLU ({n_fitur} -> {n_hidden} -> {n_target})
// skema        : {skema_nama} simetris per baris

#![allow(dead_code)]

pub type BobotQ = {art['rust_type']};

pub const MODEL_ID: &str = "{model['model_id']}";
pub const MODEL_SHA256: &str = "{sha_model}";
pub const SKEMA_KUANTISASI: &str = "{skema_nama}";
pub const JUMLAH_FITUR: usize = {n_fitur};
pub const JUMLAH_TERSEMBUNYI: usize = {n_hidden};
pub const JUMLAH_TARGET: usize = {n_target};
pub const Z_CLIP: f32 = {z_clip:.1}_f32;
pub const UKURAN_BOBOT_BYTE: usize = {art['bobot_total_byte']};
pub const UKURAN_PENYANGGA_BYTE: usize = {art['penyangga_kerja_byte']};

pub const NAMA_TARGET: [&str; JUMLAH_TARGET] = ["etilena", "metana"];

// Parameter penskalaan robusta (median & IQR) dihitung HANYA dari blok pengembangan.
pub const FITUR_RERATA: [f32; JUMLAH_FITUR] = [
{fmt_f32_list(rerata)}
];

pub const FITUR_SKALA: [f32; JUMLAH_FITUR] = [
{fmt_f32_list(skala)}
];

// Lapisan 1: {n_fitur} -> {n_hidden} (ReLU)
pub const W1_Q: [[BobotQ; JUMLAH_FITUR]; JUMLAH_TERSEMBUNYI] = [
{fmt_int_matriks(art['W1_q'])}
];

pub const W1_SKALA: [f32; JUMLAH_TERSEMBUNYI] = [
{fmt_f32_list(art['s1'])}
];

pub const B1: [f32; JUMLAH_TERSEMBUNYI] = [
{fmt_f32_list(art['b1'])}
];

// Lapisan 2: {n_hidden} -> {n_target} (keluaran langsung ppm)
pub const W2_Q: [[BobotQ; JUMLAH_TERSEMBUNYI]; JUMLAH_TARGET] = [
{fmt_int_matriks(art['W2_q'])}
];

pub const W2_SKALA: [f32; JUMLAH_TARGET] = [
{fmt_f32_list(art['s2'])}
];

pub const B2: [f32; JUMLAH_TARGET] = [
{fmt_f32_list(art['b2'])}
];
"""
    p_rs = ROOT / "firmware" / "src" / "model.rs"
    p_rs.write_text(kode, encoding="utf-8")
    sha_rs = hashlib.sha256(p_rs.read_bytes()).hexdigest()
    (ROOT / "firmware" / "src" / "model.rs.sha256").write_text(
        f"{sha_rs}  firmware/src/model.rs\n", encoding="utf-8"
    )
    return sha_rs


def main() -> int:
    cfg = muat_konfigurasi()
    p_model = ROOT / "hasil" / "model_P3.json"
    model = json.loads(p_model.read_text(encoding="utf-8"))
    sha_model = hashlib.sha256(p_model.read_bytes()).hexdigest()

    manifes = json.loads((ROOT / "hasil" / "manifes_uji.json").read_text(encoding="utf-8"))
    paket = bangun_jendela_d3(cfg)
    i0, i1 = manifes["indeks_jendela_uji"]
    X_uji = paket["X"][i0 : i1 + 1]
    y_uji = paket["y"][i0 : i1 + 1]
    nama_target = list(cfg["data"]["nama_target"])

    yp_f32 = inferensi_f32_python(model, X_uji)
    met_f32 = hitung_metrik_regresi(y_uji, yp_f32, nama_target)

    amb_eth = float(cfg["kuantisasi"]["ambang_selisih_etilena_ppm"])
    amb_ch4 = float(cfg["kuantisasi"]["ambang_selisih_metana_ppm"])
    bobot_maks = int(cfg["anggaran_memori"]["bobot_maks_byte"])
    buf_maks = int(cfg["anggaran_memori"]["penyangga_kerja_maks_byte"])

    hasil_sim: dict = {}
    art_map: dict = {}
    for nama_skema, bits in [("int8", 8), ("i16", 16)]:
        yp_q, art = simulasi_kuantisasi(model, X_uji, bits)
        met_q = hitung_metrik_regresi(y_uji, yp_q, nama_target)
        sel = np.abs(yp_q - yp_f32)
        maks_eth = float(np.max(sel[:, 0]))
        maks_ch4 = float(np.max(sel[:, 1]))
        rerata_eth = float(np.mean(sel[:, 0]))
        rerata_ch4 = float(np.mean(sel[:, 1]))
        lulus_ambang = (maks_eth <= amb_eth) and (maks_ch4 <= amb_ch4)
        lulus_memori = (art["bobot_total_byte"] <= bobot_maks) and (art["penyangga_kerja_byte"] <= buf_maks)
        hasil_sim[nama_skema] = {
            "bits": bits,
            "metrik_uji": met_q,
            "selisih_maks_etilena_ppm": round(maks_eth, 8),
            "selisih_rerata_etilena_ppm": round(rerata_eth, 8),
            "selisih_maks_metana_ppm": round(maks_ch4, 8),
            "selisih_rerata_metana_ppm": round(rerata_ch4, 8),
            "bobot_total_byte": art["bobot_total_byte"],
            "penyangga_kerja_byte": art["penyangga_kerja_byte"],
            "lulus_ambang_selisih": bool(lulus_ambang),
            "lulus_anggaran_memori": bool(lulus_memori),
            "lulus_g3": bool(lulus_ambang and lulus_memori),
        }
        art_map[nama_skema] = art

    if hasil_sim["int8"]["lulus_g3"]:
        terpilih = "int8"
    elif hasil_sim["i16"]["lulus_g3"]:
        terpilih = "i16"
    else:
        raise RuntimeError("Baik int8 maupun i16 gagal melewati Gerbang Mutu G3!")

    sha_rs = tulis_model_rs(model, sha_model, art_map[terpilih], terpilih)

    ringkasan = {
        "schema_version": "1.0",
        "sumber_model": "hasil/model_P3.json",
        "sha256_model": sha_model,
        "sha256_model_rs": sha_rs,
        "ambang_selisih_etilena_ppm": amb_eth,
        "ambang_selisih_metana_ppm": amb_ch4,
        "anggaran_bobot_maks_byte": bobot_maks,
        "anggaran_penyangga_maks_byte": buf_maks,
        "python_f32": met_f32,
        "simulasi": hasil_sim,
        "skema_terpilih": terpilih,
    }
    p_out = ROOT / "hasil" / "kuantisasi_simulasi.json"
    p_out.write_text(json.dumps(ringkasan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"[OK] Simulasi G3 selesai -> skema terpilih: {terpilih}")
    for sk in ["int8", "i16"]:
        s = hasil_sim[sk]
        print(
            f"     {sk:4s}: maks_eth={s['selisih_maks_etilena_ppm']:.6f} ppm (<= {amb_eth}), "
            f"maks_ch4={s['selisih_maks_metana_ppm']:.6f} ppm (<= {amb_ch4}), "
            f"bobot={s['bobot_total_byte']} B, buf={s['penyangga_kerja_byte']} B, lulus_G3={s['lulus_g3']}"
        )
    print(f"[OK] firmware/src/model.rs ditulis (SHA-256: {sha_rs[:16]}...)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
