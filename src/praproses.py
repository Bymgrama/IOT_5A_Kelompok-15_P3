#!/usr/bin/env python3
"""
Modul pra-pemrosesan anti-kebocoran untuk Tugas P3 (Dataset D3).
- Konversi pembacaan sensor ke resistansi kOhm: R = 40000 / Si (laman UCI D3).
- PenskalaStandar memakai skala robusta (median & IQR) + penjepitan z-score [-10, 10]
  yang WAJIB dipasang (fit) hanya pada lipatan latih, lalu diterapkan (transform) ke
  lipatan validasi/uji (Bagian 5.3.2 & 6.1, bukti T-VAL-03).
  Pemilihan skala robusta melindungi model dari lonjakan transien awal DAQ (9090,91 kOhm
  pada t = 1,61 s) tanpa mengubah manifes uji yang sudah dibekukan.
"""

from __future__ import annotations

import numpy as np


def konversi_resistansi_kohm(sinyal: np.ndarray, pembilang: float = 40000.0) -> np.ndarray:
    """Mengubah pembacaan mentah sensor Si (> 0) menjadi resistansi dalam kOhm."""
    arr = np.asarray(sinyal, dtype=np.float64)
    if np.any(arr <= 0.0):
        raise ValueError("Terdapat pembacaan sensor <= 0; saring terlebih dahulu sebelum konversi kOhm.")
    return pembilang / arr


class PenskalaStandar:
    """Penskalaan robusta (median & IQR) + penjepitan [-z_clip, +z_clip], identik dengan firmware Rust."""

    def __init__(self, eps: float = 1.0e-8, z_clip: float = 10.0) -> None:
        self.eps = float(eps)
        self.z_clip = float(z_clip)
        self.rerata_: np.ndarray | None = None
        self.skala_: np.ndarray | None = None

    def fit(self, X_latih: np.ndarray) -> "PenskalaStandar":
        X = np.asarray(X_latih, dtype=np.float64)
        if X.ndim != 2 or X.shape[0] == 0:
            raise ValueError("X_latih harus matriks 2D tidak kosong.")
        pusat = np.median(X, axis=0)
        q75 = np.percentile(X, 75, axis=0)
        q25 = np.percentile(X, 25, axis=0)
        iqr = q75 - q25
        skala = np.where(iqr < self.eps, 1.0, iqr)
        self.rerata_ = pusat.astype(np.float32)
        self.skala_ = skala.astype(np.float32)
        return self

    def transform(self, X: np.ndarray) -> np.ndarray:
        if self.rerata_ is None or self.skala_ is None:
            raise RuntimeError("PenskalaStandar belum di-fit pada data latih.")
        X32 = np.asarray(X, dtype=np.float32)
        z = (X32 - self.rerata_) / self.skala_
        return np.clip(z, -self.z_clip, self.z_clip).astype(np.float32)

    def fit_transform(self, X_latih: np.ndarray) -> np.ndarray:
        return self.fit(X_latih).transform(X_latih)
