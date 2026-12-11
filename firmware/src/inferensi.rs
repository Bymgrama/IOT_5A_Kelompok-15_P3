//! Modul inferensi regresi murni (`no_std`, tanpa ketergantungan jaringan — Gambar 7.1).
//! Menjalankan pra-pemrosesan robusta (median/IQR + penjepitan [-Z_CLIP, +Z_CLIP])
//! diikuti jaringan saraf tiruan MLP ReLU (80 -> 24 -> 2) terkuantisasi `i16` fixed-point
//! untuk memperkirakan konsentrasi simultan Etilena (ppm) dan Metana (ppm).

#![allow(dead_code)]

use crate::model::{
    B1, B2, FITUR_RERATA, FITUR_SKALA, JUMLAH_FITUR, JUMLAH_TARGET, JUMLAH_TERSEMBUNYI, MODEL_ID,
    NAMA_TARGET, W1_Q, W1_SKALA, W2_Q, W2_SKALA, Z_CLIP,
};

#[derive(Debug, Clone, Copy)]
pub struct HasilInferensi {
    pub etilena_ppm: f32,
    pub metana_ppm: f32,
}

impl HasilInferensi {
    pub const fn sebagai_array(&self) -> [f32; JUMLAH_TARGET] {
        [self.etilena_ppm, self.metana_ppm]
    }
}

pub fn info_model() -> &'static str {
    MODEL_ID
}

pub fn nama_target(idx: usize) -> &'static str {
    if idx < JUMLAH_TARGET {
        NAMA_TARGET[idx]
    } else {
        "tidak_dikenal"
    }
}

/// Menjalankan pra-pemrosesan identik dengan Python (`src/praproses.py`)
/// diikuti inferensi MLP ReLU `i16` fixed-point (80 -> 24 -> 2).
pub fn jalankan_inferensi(masukan: &[f32; JUMLAH_FITUR]) -> HasilInferensi {
    let mut z = [0.0_f32; JUMLAH_FITUR];
    for j in 0..JUMLAH_FITUR {
        let mut v = (masukan[j] - FITUR_RERATA[j]) / FITUR_SKALA[j];
        if v > Z_CLIP {
            v = Z_CLIP;
        } else if v < -Z_CLIP {
            v = -Z_CLIP;
        }
        z[j] = v;
    }

    // Lapisan tersembunyi 1: 80 -> 24 dengan aktivasi ReLU
    let mut h = [0.0_f32; JUMLAH_TERSEMBUNYI];
    for i in 0..JUMLAH_TERSEMBUNYI {
        let mut dot = 0.0_f32;
        let baris = &W1_Q[i];
        for j in 0..JUMLAH_FITUR {
            dot += z[j] * (baris[j] as f32);
        }
        let val = B1[i] + W1_SKALA[i] * dot;
        h[i] = if val > 0.0_f32 { val } else { 0.0_f32 };
    }

    // Lapisan keluaran 2: 24 -> 2 (langsung dalam satuan ppm)
    let mut out = [0.0_f32; JUMLAH_TARGET];
    for k in 0..JUMLAH_TARGET {
        let mut dot = 0.0_f32;
        let baris = &W2_Q[k];
        for i in 0..JUMLAH_TERSEMBUNYI {
            dot += h[i] * (baris[i] as f32);
        }
        out[k] = B2[k] + W2_SKALA[k] * dot;
    }

    HasilInferensi {
        etilena_ppm: out[0],
        metana_ppm: out[1],
    }
}
