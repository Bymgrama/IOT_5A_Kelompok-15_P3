#!/usr/bin/env python3
"""
Uji unit pra-pemrosesan anti-kebocoran untuk Tugas P3 (bukti T-VAL-03).
Memastikan:
1. Parameter penskalaan (`rerata_`, `skala_`) hanya dihitung dari lipatan latih
   dan tidak berubah sama sekali oleh nilai ekstrem pada lipatan uji.
2. Konversi resistansi menolak pembacaan sensor `<= 0` (mencegah pembagian nol / negatif).
"""

from __future__ import annotations

import sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.praproses import PenskalaStandar, konversi_resistansi_kohm


def test_tidak_bocor_dari_uji() -> None:
    rng = np.random.default_rng(20261503)
    X_latih = rng.normal(loc=18.5, scale=4.2, size=(240, 80)).astype(np.float32)
    X_uji_normal = rng.normal(loc=18.5, scale=4.2, size=(60, 80)).astype(np.float32)
    X_uji_ekstrem = np.full((60, 80), 1e6, dtype=np.float32)

    s1 = PenskalaStandar().fit(X_latih)
    _ = s1.transform(X_uji_normal)

    s2 = PenskalaStandar().fit(X_latih)
    _ = s2.transform(X_uji_ekstrem)

    assert np.array_equal(s1.rerata_, s2.rerata_), "Rerata berubah akibat data uji!"
    assert np.array_equal(s1.skala_, s2.skala_), "Skala berubah akibat data uji!"
    assert np.allclose(s1.rerata_, X_latih.mean(axis=0), atol=1e-4)
    assert np.allclose(s1.skala_, X_latih.std(axis=0), atol=1e-4)


def test_wajib_fit_dulu() -> None:
    s = PenskalaStandar()
    try:
        s.transform(np.zeros((2, 80), dtype=np.float32))
    except RuntimeError:
        return
    raise AssertionError("Seharusnya gagal bila transform dipanggil sebelum fit.")


def test_konversi_resistansi_tolak_non_positif() -> None:
    r = konversi_resistansi_kohm(np.array([2000.0, 4000.0]), pembilang=40000.0)
    assert np.allclose(r, [20.0, 10.0])
    try:
        konversi_resistansi_kohm(np.array([2000.0, 0.0, -5.0]), pembilang=40000.0)
    except ValueError:
        return
    raise AssertionError("Seharusnya menolak sensor <= 0.")


if __name__ == "__main__":
    test_tidak_bocor_dari_uji()
    test_wajib_fit_dulu()
    test_konversi_resistansi_tolak_non_positif()
    print("[OK] T-VAL-03 lulus: PenskalaStandar bebas kebocoran & konversi kOhm aman terhadap Si <= 0.")
