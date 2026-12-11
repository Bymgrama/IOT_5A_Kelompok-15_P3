#!/usr/bin/env python3
"""
Skrip pelatihan dan validasi silang bersarang (Nested Blocked Time-Series CV dengan jeda)
untuk Tugas P3 — Dataset D3 (`ethylene_methane.txt`, Regresi Konsentrasi Simultan Etilena & Metana).

Mematuhi Bagian 5.3.3, 5.3.4, 6.2.3, 6.3, dan 6.4:
- Memverifikasi hash `hasil/manifes_uji.json` sebelum memulai.
- Membandingkan garis dasar (Ridge Regression) terhadap kandidat TinyML (MLP Regressor 80-24-2).
- Seluruh penskalaan (`PenskalaStandar` untuk X, normalisasi target internal MLP untuk y)
  dipasang HANYA di dalam lipatan latih (nol kebocoran).
- Jeda >= lebar_jeda_s (120 s) dibuang di perbatasan kiri & kanan setiap lipatan validasi.
- Pemilihan model dan hiperparameter dilakukan HANYA pada lingkar CV pengembangan;
  himpunan uji beku dievaluasi sekali sebagai penilaian akhir.
- Deterministik penuh dengan seed tercatat (bukti T-VAL-04).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path
import numpy as np
from sklearn.linear_model import Ridge
from sklearn.neural_network import MLPRegressor

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.evaluasi import hitung_metrik_regresi
from src.muat import bangun_jendela_d3, muat_konfigurasi
from src.praproses import PenskalaStandar


def verifikasi_manifes() -> tuple[dict, str]:
    p_json = ROOT / "hasil" / "manifes_uji.json"
    p_sha = ROOT / "hasil" / "manifes_uji.json.sha256"
    if not p_json.exists() or not p_sha.exists():
        raise FileNotFoundError("Manifes uji belum dibekukan! Jalankan tools/bekukan_manifes.py dulu.")
    sha_aktual = hashlib.sha256(p_json.read_bytes()).hexdigest()
    sha_catat = p_sha.read_text(encoding="utf-8").strip().split()[0]
    if sha_aktual != sha_catat:
        raise ValueError(f"Hash manifes_uji.json berubah! catat={sha_catat} aktual={sha_aktual}")
    return json.loads(p_json.read_text(encoding="utf-8")), sha_aktual


def buat_lipatan_blok_berjeda(
    indeks_pool: np.ndarray,
    t_mulai: np.ndarray,
    t_akhir: np.ndarray,
    k_lipatan: int,
    jeda_s: float,
) -> list[dict]:
    """
    Membagi indeks berurutan waktu menjadi k blok kontigu.
    Untuk setiap blok validasi k, seluruh jendela di luar blok k yang berjarak
    < jeda_s dari batas kiri/kanan blok validasi dibuang agar bebas kebocoran.
    """
    blok_list = np.array_split(indeks_pool, k_lipatan)
    lipatan: list[dict] = []
    for f_idx, idx_val in enumerate(blok_list):
        t_val_awal = float(t_mulai[idx_val[0]])
        t_val_akhir = float(t_akhir[idx_val[-1]])

        t_akhir_pool = t_akhir[indeks_pool]
        t_mulai_pool = t_mulai[indeks_pool]
        mask_kiri = t_akhir_pool <= (t_val_awal - jeda_s)
        mask_kanan = t_mulai_pool >= (t_val_akhir + jeda_s)
        idx_trn = indeks_pool[mask_kiri | mask_kanan]

        n_dibuang = int(len(indeks_pool) - len(idx_val) - len(idx_trn))
        # Verifikasi keras anti-kebocoran
        assert len(set(idx_trn.tolist()) & set(idx_val.tolist())) == 0
        lipatan.append(
            {
                "lipatan": f_idx + 1,
                "idx_latih": idx_trn,
                "idx_val": idx_val,
                "n_latih": int(len(idx_trn)),
                "n_val": int(len(idx_val)),
                "n_dibuang_jeda": n_dibuang,
                "rentang_val_s": [round(t_val_awal, 2), round(t_val_akhir, 2)],
            }
        )
    return lipatan


def latih_ridge(X_tr: np.ndarray, y_tr: np.ndarray, alpha: float) -> dict:
    scaler = PenskalaStandar().fit(X_tr)
    Xs = scaler.transform(X_tr)
    model = Ridge(alpha=float(alpha), fit_intercept=True)
    model.fit(Xs.astype(np.float64), y_tr.astype(np.float64))
    # coef_ shape (2, 80), intercept_ shape (2,)
    W = np.asarray(model.coef_, dtype=np.float32)
    b = np.asarray(model.intercept_, dtype=np.float32)
    return {
        "tipe": "ridge",
        "alpha": float(alpha),
        "rerata": scaler.rerata_,
        "skala": scaler.skala_,
        "W": W,
        "b": b,
    }


def prediksi_ridge(art: dict, X: np.ndarray, z_clip: float = 10.0) -> np.ndarray:
    Xs = np.clip((np.asarray(X, dtype=np.float32) - art["rerata"]) / art["skala"], -z_clip, z_clip).astype(np.float32)
    return (Xs @ art["W"].T + art["b"]).astype(np.float32)


def latih_mlp(
    X_tr: np.ndarray,
    y_tr: np.ndarray,
    hidden: tuple[int, ...],
    alpha: float,
    lr: float,
    batch_size: int,
    max_iter: int,
    seed: int,
) -> dict:
    scaler = PenskalaStandar().fit(X_tr)
    Xs = scaler.transform(X_tr).astype(np.float64)

    # Normalisasi target HANYA dari data latih agar gradien Etilena & Metana seimbang,
    # lalu lipat kembali (y_std, y_mean) ke lapisan keluaran sehingga inferensi langsung menghasilkan ppm.
    y_mean = np.mean(y_tr.astype(np.float64), axis=0)
    y_std = np.std(y_tr.astype(np.float64), axis=0, ddof=0)
    y_std = np.where(y_std < 1e-8, 1.0, y_std)
    ys = (y_tr.astype(np.float64) - y_mean) / y_std

    mlp = MLPRegressor(
        hidden_layer_sizes=hidden,
        activation="relu",
        solver="adam",
        alpha=float(alpha),
        batch_size=min(int(batch_size), len(Xs)),
        learning_rate_init=float(lr),
        max_iter=int(max_iter),
        early_stopping=False,
        shuffle=True,
        random_state=int(seed),
    )
    mlp.fit(Xs, ys)

    # mlp.coefs_[0]: (80, H), intercepts_[0]: (H,)
    # mlp.coefs_[1]: (H, 2), intercepts_[1]: (2,)
    W1 = np.asarray(mlp.coefs_[0].T, dtype=np.float32)  # (H, 80)
    b1 = np.asarray(mlp.intercepts_[0], dtype=np.float32)  # (H,)
    W2_raw = np.asarray(mlp.coefs_[1], dtype=np.float64)  # (H, 2)
    b2_raw = np.asarray(mlp.intercepts_[1], dtype=np.float64)  # (2,)

    # Lipat de-normalisasi target ke lapisan keluaran (tepat linier!)
    W2_eff = (W2_raw * y_std[None, :]).T.astype(np.float32)  # (2, H)
    b2_eff = (b2_raw * y_std + y_mean).astype(np.float32)  # (2,)

    return {
        "tipe": "mlp_relu",
        "hidden": list(hidden),
        "alpha": float(alpha),
        "n_iter": int(mlp.n_iter_),
        "rerata": scaler.rerata_,
        "skala": scaler.skala_,
        "W1": W1,
        "b1": b1,
        "W2": W2_eff,
        "b2": b2_eff,
    }


def prediksi_mlp(art: dict, X: np.ndarray, z_clip: float = 10.0) -> np.ndarray:
    Xs = np.clip((np.asarray(X, dtype=np.float32) - art["rerata"]) / art["skala"], -z_clip, z_clip).astype(np.float32)
    h = np.maximum(0.0, Xs @ art["W1"].T + art["b1"]).astype(np.float32)
    out = (h @ art["W2"].T + art["b2"]).astype(np.float32)
    return out


def pilih_alpha_ridge_dalam(
    X: np.ndarray,
    y: np.ndarray,
    idx_trn_luar: np.ndarray,
    t_mulai: np.ndarray,
    t_akhir: np.ndarray,
    grid_alpha: list[float],
    k_dalam: int,
    jeda_s: float,
    nama_target: list[str],
) -> float:
    lipatan_dalam = buat_lipatan_blok_berjeda(idx_trn_luar, t_mulai, t_akhir, k_dalam, jeda_s)
    best_alpha = grid_alpha[0]
    best_skor = float("inf")
    for alpha in grid_alpha:
        skor_list = []
        for lp in lipatan_dalam:
            art = latih_ridge(X[lp["idx_latih"]], y[lp["idx_latih"]], alpha)
            yp = prediksi_ridge(art, X[lp["idx_val"]])
            m = hitung_metrik_regresi(y[lp["idx_val"]], yp, nama_target)
            skor_list.append(m["nrmse_gabungan"])
        rerata = float(np.mean(skor_list))
        if rerata < best_skor:
            best_skor = rerata
            best_alpha = alpha
    return float(best_alpha)


def pilih_alpha_mlp_dalam(
    X: np.ndarray,
    y: np.ndarray,
    idx_trn_luar: np.ndarray,
    t_mulai: np.ndarray,
    t_akhir: np.ndarray,
    hidden: tuple[int, ...],
    grid_alpha: list[float],
    lr: float,
    batch_size: int,
    max_iter: int,
    seed: int,
    k_dalam: int,
    jeda_s: float,
    nama_target: list[str],
) -> float:
    lipatan_dalam = buat_lipatan_blok_berjeda(idx_trn_luar, t_mulai, t_akhir, k_dalam, jeda_s)
    best_alpha = grid_alpha[0]
    best_skor = float("inf")
    for alpha in grid_alpha:
        skor_list = []
        for lp in lipatan_dalam:
            art = latih_mlp(
                X[lp["idx_latih"]],
                y[lp["idx_latih"]],
                hidden=hidden,
                alpha=alpha,
                lr=lr,
                batch_size=batch_size,
                max_iter=max_iter,
                seed=seed + lp["lipatan"],
            )
            yp = prediksi_mlp(art, X[lp["idx_val"]])
            m = hitung_metrik_regresi(y[lp["idx_val"]], yp, nama_target)
            skor_list.append(m["nrmse_gabungan"])
        rerata = float(np.mean(skor_list))
        if rerata < best_skor:
            best_skor = rerata
            best_alpha = alpha
    return float(best_alpha)


def ringkas_cv(hasil_lipatan: list[dict], kunci_model: str, nama_target: list[str]) -> dict:
    ring: dict[str, dict] = {}
    for gas in nama_target:
        for met in ["mae_ppm", "rmse_ppm", "bias_ppm", "r2"]:
            vals = [r[kunci_model]["per_gas"][gas][met] for r in hasil_lipatan]
            ring.setdefault(gas, {})[f"{met}_rerata"] = round(float(np.mean(vals)), 6)
            ring[gas][f"{met}_sd"] = round(float(np.std(vals, ddof=0)), 6)
    nrmse_vals = [r[kunci_model]["nrmse_gabungan"] for r in hasil_lipatan]
    return {
        "per_gas": ring,
        "nrmse_gabungan_rerata": round(float(np.mean(nrmse_vals)), 6),
        "nrmse_gabungan_sd": round(float(np.std(nrmse_vals, ddof=0)), 6),
    }


def tulis_berkas_grafik_dan_residu(
    hasil_lipatan: list[dict],
    idx_uji: np.ndarray,
    t_akhir: np.ndarray,
    y_uji: np.ndarray,
    yp_utama: np.ndarray,
) -> None:
    # 1. hasil/skor_per_lipatan.csv & dok/dat/skor_per_lipatan.dat
    p_csv = ROOT / "hasil" / "skor_per_lipatan.csv"
    with p_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "lipatan",
                "n_latih",
                "n_val",
                "n_dibuang_jeda",
                "ridge_alpha",
                "ridge_mae_etilena",
                "ridge_rmse_etilena",
                "ridge_r2_etilena",
                "ridge_mae_metana",
                "ridge_rmse_metana",
                "ridge_r2_metana",
                "ridge_nrmse",
                "mlp_alpha",
                "mlp_mae_etilena",
                "mlp_rmse_etilena",
                "mlp_r2_etilena",
                "mlp_mae_metana",
                "mlp_rmse_metana",
                "mlp_r2_metana",
                "mlp_nrmse",
            ]
        )
        for r in hasil_lipatan:
            rg = r["ridge"]["per_gas"]
            mg = r["mlp"]["per_gas"]
            w.writerow(
                [
                    r["lipatan"],
                    r["n_latih"],
                    r["n_val"],
                    r["n_dibuang_jeda"],
                    r["ridge_alpha"],
                    rg["etilena"]["mae_ppm"],
                    rg["etilena"]["rmse_ppm"],
                    rg["etilena"]["r2"],
                    rg["metana"]["mae_ppm"],
                    rg["metana"]["rmse_ppm"],
                    rg["metana"]["r2"],
                    r["ridge"]["nrmse_gabungan"],
                    r["mlp_alpha"],
                    mg["etilena"]["mae_ppm"],
                    mg["etilena"]["rmse_ppm"],
                    mg["etilena"]["r2"],
                    mg["metana"]["mae_ppm"],
                    mg["metana"]["rmse_ppm"],
                    mg["metana"]["r2"],
                    r["mlp"]["nrmse_gabungan"],
                ]
            )

    dat_dir = ROOT / "dok" / "dat"
    dat_dir.mkdir(parents=True, exist_ok=True)
    dat_lip = [
        "# lipatan ridge_mae_eth mlp_mae_eth ridge_mae_ch4 mlp_mae_ch4 ridge_nrmse mlp_nrmse"
    ]
    for r in hasil_lipatan:
        rg = r["ridge"]["per_gas"]
        mg = r["mlp"]["per_gas"]
        dat_lip.append(
            f"{r['lipatan']} {rg['etilena']['mae_ppm']:.6f} {mg['etilena']['mae_ppm']:.6f} "
            f"{rg['metana']['mae_ppm']:.6f} {mg['metana']['mae_ppm']:.6f} "
            f"{r['ridge']['nrmse_gabungan']:.6f} {r['mlp']['nrmse_gabungan']:.6f}"
        )
    (dat_dir / "skor_per_lipatan.dat").write_text("\n".join(dat_lip) + "\n", encoding="utf-8")

    # 2. hasil/residu_uji.csv (pengganti matriks_kerancuan.csv untuk P3 sesuai Bagian 5.3.4)
    p_res = ROOT / "hasil" / "residu_uji.csv"
    res_eth = yp_utama[:, 0] - y_uji[:, 0]
    res_ch4 = yp_utama[:, 1] - y_uji[:, 1]
    with p_res.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "idx_jendela",
                "t_akhir_s",
                "acuan_etilena_ppm",
                "pred_etilena_ppm",
                "residu_etilena_ppm",
                "acuan_metana_ppm",
                "pred_metana_ppm",
                "residu_metana_ppm",
            ]
        )
        for i in range(len(idx_uji)):
            w.writerow(
                [
                    int(idx_uji[i]),
                    f"{float(t_akhir[idx_uji[i]]):.2f}",
                    f"{float(y_uji[i, 0]):.6f}",
                    f"{float(yp_utama[i, 0]):.6f}",
                    f"{float(res_eth[i]):.6f}",
                    f"{float(y_uji[i, 1]):.6f}",
                    f"{float(yp_utama[i, 1]):.6f}",
                    f"{float(res_ch4[i]):.6f}",
                ]
            )

    # 3. dok/dat/sebar_prediksi.dat (diagram sebar acuan vs prediksi kedua gas untuk gnuplot)
    dat_sebar = ["# acuan_etilena_ppm pred_etilena_ppm residu_etilena_ppm acuan_metana_ppm pred_metana_ppm residu_metana_ppm"]
    for i in range(len(idx_uji)):
        dat_sebar.append(
            f"{y_uji[i, 0]:.4f} {yp_utama[i, 0]:.4f} {res_eth[i]:.4f} "
            f"{y_uji[i, 1]:.4f} {yp_utama[i, 1]:.4f} {res_ch4[i]:.4f}"
        )
    (dat_dir / "sebar_prediksi.dat").write_text("\n".join(dat_sebar) + "\n", encoding="utf-8")

    # 4. Histogram sebaran residu per gas (24 bin terhitung di Python agar terlacak)
    for nama, res_arr, batas in [
        ("etilena", res_eth, (-8.0, 8.0)),
        ("metana", res_ch4, (-120.0, 120.0)),
    ]:
        counts, edges = np.histogram(res_arr, bins=24, range=batas)
        centers = 0.5 * (edges[:-1] + edges[1:])
        baris_h = [f"# pusat_bin_ppm jumlah_jendela ({nama})"]
        for c, n in zip(centers, counts):
            baris_h.append(f"{c:.4f} {int(n)}")
        (dat_dir / f"residu_{nama}_hist.dat").write_text("\n".join(baris_h) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Pelatihan & Nested Blocked CV Tugas P3 (D3).")
    parser.add_argument(
        "--keluaran-metrik",
        default="hasil/metrik_P3.json",
        help="Path berkas metrik keluaran (dipakai juga untuk uji reproduktibilitas T-VAL-04).",
    )
    parser.add_argument(
        "--simpan-model",
        action="store_true",
        default=True,
        help="Simpan berkas model dan grafik.",
    )
    parser.add_argument(
        "--hanya-metrik",
        action="store_true",
        help="Hanya tulis berkas metrik (untuk jalan kedua verifikasi T-VAL-04).",
    )
    args = parser.parse_args()

    cfg = muat_konfigurasi()
    manifes, sha_manifes = verifikasi_manifes()
    paket = bangun_jendela_d3(cfg)
    X = paket["X"]
    y = paket["y"]
    t_mulai = paket["t_mulai"]
    t_akhir = paket["t_akhir"]

    i_dev0, i_dev1 = manifes["indeks_jendela_pengembangan"]
    i_uji0, i_uji1 = manifes["indeks_jendela_uji"]
    idx_dev = np.arange(i_dev0, i_dev1 + 1, dtype=np.int64)
    idx_uji = np.arange(i_uji0, i_uji1 + 1, dtype=np.int64)

    seed = int(cfg["seed"])
    jeda_s = float(cfg["pembagian"]["lebar_jeda_s"])
    k_luar = int(cfg["pembagian"]["jumlah_lipatan_luar"])
    k_dalam = int(cfg["pembagian"]["jumlah_lipatan_dalam"])
    nama_target = list(cfg["data"]["nama_target"])

    ridge_grid = [float(a) for a in cfg["pelatihan"]["ridge_grid_alpha"]]
    mlp_hidden = tuple(int(h) for h in cfg["pelatihan"]["mlp_hidden"])
    mlp_grid = [float(a) for a in cfg["pelatihan"]["mlp_grid_alpha"]]
    mlp_lr = float(cfg["pelatihan"]["mlp_lr"])
    mlp_bs = int(cfg["pelatihan"]["mlp_batch_size"])
    mlp_iter = int(cfg["pelatihan"]["mlp_max_iter"])

    lipatan_luar = buat_lipatan_blok_berjeda(idx_dev, t_mulai, t_akhir, k_luar, jeda_s)
    hasil_lipatan: list[dict] = []

    print(f"Menjalankan Nested Blocked Time-Series CV ({k_luar} luar x {k_dalam} dalam, jeda {jeda_s}s)...")
    for lp in lipatan_luar:
        f_no = lp["lipatan"]
        idx_tr = lp["idx_latih"]
        idx_va = lp["idx_val"]

        alpha_r = pilih_alpha_ridge_dalam(
            X, y, idx_tr, t_mulai, t_akhir, ridge_grid, k_dalam, jeda_s, nama_target
        )
        art_r = latih_ridge(X[idx_tr], y[idx_tr], alpha_r)
        yp_r = prediksi_ridge(art_r, X[idx_va])
        met_r = hitung_metrik_regresi(y[idx_va], yp_r, nama_target)

        alpha_m = pilih_alpha_mlp_dalam(
            X,
            y,
            idx_tr,
            t_mulai,
            t_akhir,
            mlp_hidden,
            mlp_grid,
            mlp_lr,
            mlp_bs,
            mlp_iter,
            seed + f_no * 100,
            k_dalam,
            jeda_s,
            nama_target,
        )
        art_m = latih_mlp(
            X[idx_tr],
            y[idx_tr],
            hidden=mlp_hidden,
            alpha=alpha_m,
            lr=mlp_lr,
            batch_size=mlp_bs,
            max_iter=mlp_iter,
            seed=seed + f_no * 100,
        )
        yp_m = prediksi_mlp(art_m, X[idx_va])
        met_m = hitung_metrik_regresi(y[idx_va], yp_m, nama_target)

        hasil_lipatan.append(
            {
                "lipatan": f_no,
                "n_latih": lp["n_latih"],
                "n_val": lp["n_val"],
                "n_dibuang_jeda": lp["n_dibuang_jeda"],
                "rentang_val_s": lp["rentang_val_s"],
                "ridge_alpha": alpha_r,
                "ridge": met_r,
                "mlp_alpha": alpha_m,
                "mlp": met_m,
            }
        )
        print(
            f"  Lipatan {f_no}: Ridge NRMSE={met_r['nrmse_gabungan']:.4f} "
            f"(Eth MAE={met_r['per_gas']['etilena']['mae_ppm']:.3f}, CH4 MAE={met_r['per_gas']['metana']['mae_ppm']:.2f}) | "
            f"MLP NRMSE={met_m['nrmse_gabungan']:.4f} "
            f"(Eth MAE={met_m['per_gas']['etilena']['mae_ppm']:.3f}, CH4 MAE={met_m['per_gas']['metana']['mae_ppm']:.2f})"
        )

    ring_ridge = ringkas_cv(hasil_lipatan, "ridge", nama_target)
    ring_mlp = ringkas_cv(hasil_lipatan, "mlp", nama_target)

    # Pilih model pemenang HANYA berdasarkan skor lingkar luar CV (tanpa melihat himpunan uji beku!)
    if ring_mlp["nrmse_gabungan_rerata"] < ring_ridge["nrmse_gabungan_rerata"]:
        model_terpilih = "mlp_relu"
    else:
        model_terpilih = "ridge"

    # Penyetelan final pada blok pengembangan (3-fold dalam) lalu latih ulang pada seluruh idx_dev
    alpha_r_final = pilih_alpha_ridge_dalam(
        X, y, idx_dev, t_mulai, t_akhir, ridge_grid, k_dalam, jeda_s, nama_target
    )
    art_r_final = latih_ridge(X[idx_dev], y[idx_dev], alpha_r_final)
    yp_r_uji = prediksi_ridge(art_r_final, X[idx_uji])
    met_r_uji = hitung_metrik_regresi(y[idx_uji], yp_r_uji, nama_target)

    alpha_m_final = pilih_alpha_mlp_dalam(
        X,
        y,
        idx_dev,
        t_mulai,
        t_akhir,
        mlp_hidden,
        mlp_grid,
        mlp_lr,
        mlp_bs,
        mlp_iter,
        seed + 900,
        k_dalam,
        jeda_s,
        nama_target,
    )
    art_m_final = latih_mlp(
        X[idx_dev],
        y[idx_dev],
        hidden=mlp_hidden,
        alpha=alpha_m_final,
        lr=mlp_lr,
        batch_size=mlp_bs,
        max_iter=mlp_iter,
        seed=seed + 900,
    )
    yp_m_uji = prediksi_mlp(art_m_final, X[idx_uji])
    met_m_uji = hitung_metrik_regresi(y[idx_uji], yp_m_uji, nama_target)

    art_utama = art_m_final if model_terpilih == "mlp_relu" else art_r_final
    yp_utama_uji = yp_m_uji if model_terpilih == "mlp_relu" else yp_r_uji

    metrik_out = {
        "schema_version": "1.0",
        "kelompok": "5A-Kel15 (Zakhwal Bintang & M Guntur R)",
        "tugas": cfg["tugas"],
        "dataset": cfg["dataset"],
        "kampanye": cfg["data"]["berkas_kampanye"],
        "seed": seed,
        "sha256_manifes_uji": sha_manifes,
        "protokol": cfg["pembagian"]["protokol"],
        "lebar_jeda_s": jeda_s,
        "panjang_jendela_s": float(cfg["praproses"]["panjang_jendela_s"]),
        "jumlah_fitur": int(X.shape[1]),
        "nama_target": nama_target,
        "cv_luar_per_lipatan": hasil_lipatan,
        "cv_luar_ringkasan": {
            "ridge": ring_ridge,
            "mlp": ring_mlp,
        },
        "model_terpilih": model_terpilih,
        "alasan_pemilihan": (
            f"Dipilih berdasarkan NRMSE gabungan lingkar luar CV tanpa melihat blok uji beku: "
            f"MLP={ring_mlp['nrmse_gabungan_rerata']:.4f} +/- {ring_mlp['nrmse_gabungan_sd']:.4f} vs "
            f"Ridge={ring_ridge['nrmse_gabungan_rerata']:.4f} +/- {ring_ridge['nrmse_gabungan_sd']:.4f}."
        ),
        "evaluasi_uji_beku": {
            "jumlah_jendela_uji": int(len(idx_uji)),
            "ridge_alpha_final": alpha_r_final,
            "ridge": met_r_uji,
            "mlp_alpha_final": alpha_m_final,
            "mlp": met_m_uji,
        },
    }

    p_metrik = ROOT / args.keluaran_metrik
    p_metrik.parent.mkdir(parents=True, exist_ok=True)
    p_metrik.write_text(json.dumps(metrik_out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[OK] Metrik disimpan ke {p_metrik}")

    if not args.hanya_metrik:
        # Simpan artefak model utama ke hasil/model_P3.json + .sha256
        model_json: dict = {
            "schema_version": "1.0",
            "model_id": "P3-v1",
            "kelompok": "5A-Kel15",
            "tugas": "P3",
            "dataset": "D3",
            "kampanye": cfg["data"]["berkas_kampanye"],
            "seed": seed,
            "sha256_manifes_uji": sha_manifes,
            "jumlah_fitur": int(X.shape[1]),
            "nama_target": nama_target,
            "tipe": art_utama["tipe"],
            "alpha": art_utama["alpha"],
            "z_clip": float(cfg["praproses"].get("z_clip", 10.0)),
            "rerata": [float(v) for v in art_utama["rerata"]],
            "skala": [float(v) for v in art_utama["skala"]],
        }
        if art_utama["tipe"] == "mlp_relu":
            model_json["hidden"] = art_utama["hidden"]
            model_json["W1"] = [[float(x) for x in row] for row in art_utama["W1"]]
            model_json["b1"] = [float(x) for x in art_utama["b1"]]
            model_json["W2"] = [[float(x) for x in row] for row in art_utama["W2"]]
            model_json["b2"] = [float(x) for x in art_utama["b2"]]
        else:
            model_json["W"] = [[float(x) for x in row] for row in art_utama["W"]]
            model_json["b"] = [float(x) for x in art_utama["b"]]

        p_model = ROOT / "hasil" / "model_P3.json"
        p_model.write_text(json.dumps(model_json, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        sha_m = hashlib.sha256(p_model.read_bytes()).hexdigest()
        (ROOT / "hasil" / "model_P3.json.sha256").write_text(
            f"{sha_m}  hasil/model_P3.json\n", encoding="utf-8"
        )
        print(f"[OK] Model utama ({model_terpilih}) disimpan ke {p_model} (SHA-256: {sha_m[:16]}...)")

        tulis_berkas_grafik_dan_residu(hasil_lipatan, idx_uji, t_akhir, y[idx_uji], yp_utama_uji)
        print("[OK] Berkas skor_per_lipatan.csv, residu_uji.csv, dan data gnuplot ditulis.")

    print("\n--- Ringkasan Evaluasi Uji Beku (823 jendela) ---")
    print("Ridge:", json.dumps(met_r_uji["per_gas"], indent=2))
    print("MLP  :", json.dumps(met_m_uji["per_gas"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
