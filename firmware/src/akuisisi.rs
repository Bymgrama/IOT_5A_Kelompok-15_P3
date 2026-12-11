//! Modul akuisisi mode `replay` (Bagian 8.2, bukti T-RPL-01).
//! Memasukkan cuplikan jendela fitur Dataset D3 (`ethylene_methane.txt`, blok uji beku)
//! yang ditanam di flash ke rantai pra-pemrosesan dan inferensi regresi yang sama,
//! tanpa sensor gas maupun ADC fisik.

#![allow(dead_code)]

use crate::model::{JUMLAH_FITUR, JUMLAH_TARGET};
use crate::vektor_acuan::{ID_JENDELA, JUMLAH_VEKTOR_UJI, TARGET_ASLI, VEKTOR_UJI};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ModeOperasi {
    Replay,
    Live,
}

pub struct SumberReplay {
    indeks: usize,
}

impl SumberReplay {
    pub const fn baru() -> Self {
        Self { indeks: 0 }
    }

    pub const fn jumlah_cuplikan(&self) -> usize {
        JUMLAH_VEKTOR_UJI
    }

    pub fn berikutnya(&mut self) -> Option<(usize, u32, [f32; JUMLAH_TARGET], &'static [f32; JUMLAH_FITUR])> {
        if self.indeks >= JUMLAH_VEKTOR_UJI {
            return None;
        }
        let i = self.indeks;
        self.indeks += 1;
        Some((i, ID_JENDELA[i], TARGET_ASLI[i], &VEKTOR_UJI[i]))
    }

    pub fn ulang(&mut self) {
        self.indeks = 0;
    }
}
