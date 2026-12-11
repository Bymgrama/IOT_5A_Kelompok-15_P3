#!/usr/bin/env python3
"""
Modul pra-pemrosesan anti-kebocoran untuk Tugas P3 (Dataset D3).
- Konversi pembacaan sensor ke resistansi kOhm: R = 40000 / Si (laman UCI D3).
- Penskalaan standar (PenskalaStandar) yang WAJIB dipasang (fit) hanya pada lipatan latih,
  lalu diterapkan (transform) ke lipatan validasi/uji (Bagian 5.3.2 & 6.1, bukti T-VAL-03).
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
    """Standardisasi z-score deterministik yang identik dengan implementasi firmware Rust."""

    def __init__(self, eps: float = 1.0e-8) -> None:
        self.eps = float(eps)
        self.rerata_: np.ndarray | None = None
        self.skala_: np.ndarray | None = None

    def fit(self, X_latih: np.ndarray) -> "PenskalaStandar":
        X = np.asarray(X_latih, dtype=np.float64)
        if X.ndim != 2 or X.shape[0] == 0:
            raise ValueError("X_latih harus matriks 2D tidak kosong.")
        rerata = np.mean(X, axis=0)
        std = np.std(X, axis=0, ddof=0)
        skala = np.where(std < self.eps, 1.0, std)
        self.rerata_ = rerata.astype(np.float32)
        self.skala_ = skala.astype(np.float32)
        return self

    def transform(self, X: np.ndarray) -> np.ndarray:
        if self.rerata_ is None or self.skala_ is None:
            raise RuntimeError("PenskalaStandar belum di-fit pada data latih.")
        X32 = np.asarray(X, dtype=np.float32)
        return ((X32 - self.rerata_) / self.skala_).astype(np.float32)

    def fit_transform(self, X_latih: np.ndarray) -> np.ndarray:
        return self.fit(X_latih).transform(X_latih)
