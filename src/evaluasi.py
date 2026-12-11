#!/usr/bin/env python3
"""
Modul evaluasi regresi multi-output Tugas P3 (Tabel 5.2).
Menghitung metrik wajib per gas (Etilena dan Metana, dalam satuan ppm):
- Metrik utama: MAE dan RMSE
- Metrik pendamping: Bias (rata-rata galat bertanda: mean(y_pred - y_true)) dan R^2
"""

from __future__ import annotations

import numpy as np


def hitung_metrik_satu_gas(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    yt = np.asarray(y_true, dtype=np.float64)
    yp = np.asarray(y_pred, dtype=np.float64)
    residu = yp - yt  # galat bertanda: positif = over-prediksi, negatif = under-prediksi
    mae = float(np.mean(np.abs(residu)))
    rmse = float(np.sqrt(np.mean(residu ** 2)))
    bias = float(np.mean(residu))

    ss_res = float(np.sum((yt - yp) ** 2))
    ss_tot = float(np.sum((yt - np.mean(yt)) ** 2))
    r2 = float(1.0 - ss_res / ss_tot) if ss_tot > 1e-12 else 0.0

    return {
        "mae_ppm": round(mae, 6),
        "rmse_ppm": round(rmse, 6),
        "bias_ppm": round(bias, 6),
        "r2": round(r2, 6),
        "residu_p05_ppm": round(float(np.percentile(residu, 5)), 6),
        "residu_median_ppm": round(float(np.median(residu)), 6),
        "residu_p95_ppm": round(float(np.percentile(residu, 95)), 6),
    }


def hitung_metrik_regresi(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    nama_target: list[str],
) -> dict:
    """
    y_true, y_pred: shape (N, 2) dengan urutan [etilena, metana].
    Menghasilkan metrik per gas + skor gabungan ternormalisasi (rata-rata NRMSE terhadap
    rentang acuan [20.0, 296.67] ppm) agar pemilihan model menyeimbangkan kedua gas.
    """
    yt = np.asarray(y_true, dtype=np.float64)
    yp = np.asarray(y_pred, dtype=np.float64)
    assert yt.shape == yp.shape and yt.ndim == 2 and yt.shape[1] == len(nama_target)

    per_gas: dict[str, dict] = {}
    for i, nama in enumerate(nama_target):
        per_gas[nama] = hitung_metrik_satu_gas(yt[:, i], yp[:, i])

    # NRMSE gabungan (skala tetap terhadap rentang nominal kampanye: Etilena 20 ppm, Metana 296.67 ppm)
    skala_nominal = [20.0, 296.67]
    nrmse_per_gas = [per_gas[nama]["rmse_ppm"] / skala_nominal[i] for i, nama in enumerate(nama_target)]
    nrmse_rerata = float(np.mean(nrmse_per_gas))

    return {
        "n_sampel": int(yt.shape[0]),
        "per_gas": per_gas,
        "nrmse_gabungan": round(nrmse_rerata, 6),
    }
