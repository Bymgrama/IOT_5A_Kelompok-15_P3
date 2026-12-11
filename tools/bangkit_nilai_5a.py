#!/usr/bin/env python3
"""
Pembangkit `dok/nilai.tex`, `dok/tabel_per_lipatan.tex`, dan `dok/tabel_uji_per_gas.tex`
untuk laporan Tugas P3 Kelompok 15 (Zakhwal Bintang & M Guntur R).

Menjamin aturan integritas I1 & Bagian 12.4: seluruh angka kinerja pada `dok/laporan.tex`
berasal dari berkas keluaran pengujian di `hasil/` dan tidak ada angka yang diketik manual.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def fmt_id(val: float, dec: int = 3) -> str:
    return f"{val:.{dec}f}".replace(".", ",")


def fmt_int_id(val: int) -> str:
    return f"{val:,}".replace(",", ".")


def main() -> int:
    inspeksi = json.loads((ROOT / "hasil" / "ringkasan_inspeksi_data.json").read_text(encoding="utf-8"))
    manifes = json.loads((ROOT / "hasil" / "manifes_uji.json").read_text(encoding="utf-8"))
    metrik = json.loads((ROOT / "hasil" / "metrik_P3.json").read_text(encoding="utf-8"))
    kuant = json.loads((ROOT / "hasil" / "kuantisasi_simulasi.json").read_text(encoding="utf-8"))
    m4 = json.loads((ROOT / "hasil" / "ringkasan_m4.json").read_text(encoding="utf-8"))
    m56 = json.loads((ROOT / "hasil" / "ringkasan_m5_m6.json").read_text(encoding="utf-8"))

    sha_metrik = hashlib.sha256((ROOT / "hasil" / "metrik_P3.json").read_bytes()).hexdigest()
    sha_manifes = (ROOT / "hasil" / "manifes_uji.json.sha256").read_text(encoding="utf-8").strip().split()[0]

    d3_total_gab = int(inspeksi["D3"]["total_baris_kedua_berkas"])
    d3_ch4_rows = int(manifes["baris_mentah_dibaca"])
    d3_buang_nonpos = int(manifes["baris_dibuang_sensor_non_positif"])
    d3_sisa_ekor = int(manifes["baris_sisa_ekor_tak_penuh"])
    d3_n_win_tot = int(manifes["jumlah_jendela_total"])
    d3_n_dev = int(manifes["jumlah_jendela_pengembangan"])
    d3_n_jeda = int(manifes["jumlah_jendela_dibuang_jeda"])
    d3_n_uji = int(manifes["jumlah_jendela_uji"])

    cv_r = metrik["cv_luar_ringkasan"]["ridge"]
    cv_m = metrik["cv_luar_ringkasan"]["mlp"]
    uji_r = metrik["evaluasi_uji_beku"]["ridge"]["per_gas"]
    uji_m = metrik["evaluasi_uji_beku"]["mlp"]["per_gas"]

    sim8 = kuant["simulasi"]["int8"]
    sim16 = kuant["simulasi"]["i16"]

    uji_papan = m4["uji_vektor_acuan"]
    lat = m4["waktu_inferensi"]

    makro = [
        "% DIBANGKITKAN OTOMATIS OLEH tools/bangkit_nilai_5a.py -- JANGAN DIEDIT MANUAL.",
        f"% sumber utama : hasil/metrik_P3.json (SHA-256: {sha_metrik})",
        f"% manifes uji  : hasil/manifes_uji.json (SHA-256: {sha_manifes})",
        f"\\newcommand{{\\dTigaTotalGabungan}}{{{fmt_int_id(d3_total_gab)}}}",
        f"\\newcommand{{\\dTigaBarisMetana}}{{{fmt_int_id(d3_ch4_rows)}}}",
        f"\\newcommand{{\\dTigaBuangNonPos}}{{{fmt_int_id(d3_buang_nonpos)}}}",
        f"\\newcommand{{\\dTigaSisaEkor}}{{{fmt_int_id(d3_sisa_ekor)}}}",
        f"\\newcommand{{\\dTigaJendelaTotal}}{{{fmt_int_id(d3_n_win_tot)}}}",
        f"\\newcommand{{\\dTigaJendelaDev}}{{{fmt_int_id(d3_n_dev)}}}",
        f"\\newcommand{{\\dTigaJendelaJeda}}{{{fmt_int_id(d3_n_jeda)}}}",
        f"\\newcommand{{\\dTigaJendelaUji}}{{{fmt_int_id(d3_n_uji)}}}",
        f"\\newcommand{{\\jedaAktualDetik}}{{{fmt_id(float(manifes['jarak_waktu_aktual_jeda_s']), 2)}}}",
        f"\\newcommand{{\\shaManifesPendek}}{{{sha_manifes[:12]}}}",
        # Ringkasan CV luar (5 lipatan)
        f"\\newcommand{{\\cvRidgeNrmse}}{{{fmt_id(cv_r['nrmse_gabungan_rerata'], 4)}}}",
        f"\\newcommand{{\\cvRidgeNrmseSd}}{{{fmt_id(cv_r['nrmse_gabungan_sd'], 4)}}}",
        f"\\newcommand{{\\cvMlpNrmse}}{{{fmt_id(cv_m['nrmse_gabungan_rerata'], 4)}}}",
        f"\\newcommand{{\\cvMlpNrmseSd}}{{{fmt_id(cv_m['nrmse_gabungan_sd'], 4)}}}",
        f"\\newcommand{{\\cvRidgeEthMae}}{{{fmt_id(cv_r['per_gas']['etilena']['mae_ppm_rerata'], 2)}}}",
        f"\\newcommand{{\\cvRidgeEthMaeSd}}{{{fmt_id(cv_r['per_gas']['etilena']['mae_ppm_sd'], 2)}}}",
        f"\\newcommand{{\\cvMlpEthMae}}{{{fmt_id(cv_m['per_gas']['etilena']['mae_ppm_rerata'], 2)}}}",
        f"\\newcommand{{\\cvMlpEthMaeSd}}{{{fmt_id(cv_m['per_gas']['etilena']['mae_ppm_sd'], 2)}}}",
        f"\\newcommand{{\\cvRidgeChMae}}{{{fmt_id(cv_r['per_gas']['metana']['mae_ppm_rerata'], 2)}}}",
        f"\\newcommand{{\\cvRidgeChMaeSd}}{{{fmt_id(cv_r['per_gas']['metana']['mae_ppm_sd'], 2)}}}",
        f"\\newcommand{{\\cvMlpChMae}}{{{fmt_id(cv_m['per_gas']['metana']['mae_ppm_rerata'], 2)}}}",
        f"\\newcommand{{\\cvMlpChMaeSd}}{{{fmt_id(cv_m['per_gas']['metana']['mae_ppm_sd'], 2)}}}",
        # Evaluasi blok uji beku (823 jendela)
        f"\\newcommand{{\\ujiMlpEthMae}}{{{fmt_id(uji_m['etilena']['mae_ppm'], 2)}}}",
        f"\\newcommand{{\\ujiMlpEthRmse}}{{{fmt_id(uji_m['etilena']['rmse_ppm'], 2)}}}",
        f"\\newcommand{{\\ujiMlpEthBias}}{{{fmt_id(uji_m['etilena']['bias_ppm'], 2)}}}",
        f"\\newcommand{{\\ujiMlpEthRdua}}{{{fmt_id(uji_m['etilena']['r2'], 3)}}}",
        f"\\newcommand{{\\ujiMlpChMae}}{{{fmt_id(uji_m['metana']['mae_ppm'], 2)}}}",
        f"\\newcommand{{\\ujiMlpChRmse}}{{{fmt_id(uji_m['metana']['rmse_ppm'], 2)}}}",
        f"\\newcommand{{\\ujiMlpChBias}}{{{fmt_id(uji_m['metana']['bias_ppm'], 2)}}}",
        f"\\newcommand{{\\ujiMlpChRdua}}{{{fmt_id(uji_m['metana']['r2'], 3)}}}",
        f"\\newcommand{{\\ujiRidgeEthMae}}{{{fmt_id(uji_r['etilena']['mae_ppm'], 2)}}}",
        f"\\newcommand{{\\ujiRidgeChMae}}{{{fmt_id(uji_r['metana']['mae_ppm'], 2)}}}",
        # Kuantisasi G3 & memori
        f"\\newcommand{{\\qDelapanEthMaks}}{{{fmt_id(sim8['selisih_maks_etilena_ppm'], 4)}}}",
        f"\\newcommand{{\\qDelapanChMaks}}{{{fmt_id(sim8['selisih_maks_metana_ppm'], 4)}}}",
        f"\\newcommand{{\\qEnambelasEthMaks}}{{{fmt_id(sim16['selisih_maks_etilena_ppm'], 6)}}}",
        f"\\newcommand{{\\qEnambelasChMaks}}{{{fmt_id(sim16['selisih_maks_metana_ppm'], 6)}}}",
        f"\\newcommand{{\\simEnambelasEthMae}}{{{fmt_id(sim16['metrik_uji']['per_gas']['etilena']['mae_ppm'], 2)}}}",
        f"\\newcommand{{\\simEnambelasChMae}}{{{fmt_id(sim16['metrik_uji']['per_gas']['metana']['mae_ppm'], 2)}}}",
        f"\\newcommand{{\\ukuranBobotByte}}{{{fmt_int_id(int(sim16['bobot_total_byte']))}}}",
        f"\\newcommand{{\\penyanggaKerjaByte}}{{{fmt_int_id(int(sim16['penyangga_kerja_byte']))}}}",
        # Uji M4 papan ESP32-S3 (COM6, 8MB Flash)
        f"\\newcommand{{\\papanEthSelMaks}}{{{fmt_id(uji_papan['selisih_maks_etilena_ppm'], 6)}}}",
        f"\\newcommand{{\\papanChSelMaks}}{{{fmt_id(uji_papan['selisih_maks_metana_ppm'], 6)}}}",
        f"\\newcommand{{\\papanEthMaeSeratus}}{{{fmt_id(uji_papan['mae_papan_100_etilena_ppm'], 2)}}}",
        f"\\newcommand{{\\papanChMaeSeratus}}{{{fmt_id(uji_papan['mae_papan_100_metana_ppm'], 2)}}}",
        f"\\newcommand{{\\latensiMedianUs}}{{{fmt_id(lat['median_us'], 1)}}}",
        f"\\newcommand{{\\latensiPsembilanlimaUs}}{{{fmt_id(lat['p95_us'], 1)}}}",
        f"\\newcommand{{\\latensiMaksUs}}{{{fmt_id(lat['maks_us'], 1)}}}",
        f"\\newcommand{{\\latensiPsembilanlimaMs}}{{{fmt_id(lat['p95_ms'], 4)}}}",
        # Uji M5 & M6
        f"\\newcommand{{\\replayJumlahBaris}}{{{int(m56['replay_jumlah_baris'])}}}",
        f"\\newcommand{{\\replayPayloadMaksB}}{{{int(m56['replay_payload_bytes_maks'])}}}",
    ]
    (ROOT / "dok" / "nilai.tex").write_text("\n".join(makro) + "\n", encoding="utf-8")

    # Tabel 1: Skor per lipatan validasi silang luar (5 lipatan)
    baris_t1 = [
        "\\begin{table}[htbp]",
        "\\centering",
        "\\footnotesize",
        "\\caption[Metrik per lipatan validasi silang luar]{Sebaran MAE (ppm) dan NRMSE gabungan per lipatan validasi silang luar blok waktu berjeda (120~s). Sumber: \\texttt{hasil/skor\\_per\\_lipatan.csv}.}",
        "\\label{tbl:perlipatan}",
        "\\begin{tabular}{@{}cccccccc@{}}",
        "\\toprule",
        "\\textbf{Lip.} & \\textbf{$n_{\\text{val}}$} & \\textbf{Jeda} & \\textbf{Ridge Eth} & \\textbf{MLP Eth} & \\textbf{Ridge CH$_4$} & \\textbf{MLP CH$_4$} & \\textbf{MLP NRMSE} \\\\",
        "\\midrule",
    ]
    for r in metrik["cv_luar_per_lipatan"]:
        rg = r["ridge"]["per_gas"]
        mg = r["mlp"]["per_gas"]
        baris_t1.append(
            f"{r['lipatan']} & {r['n_val']} & {r['n_dibuang_jeda']} & "
            f"{fmt_id(rg['etilena']['mae_ppm'], 2)} & {fmt_id(mg['etilena']['mae_ppm'], 2)} & "
            f"{fmt_id(rg['metana']['mae_ppm'], 2)} & {fmt_id(mg['metana']['mae_ppm'], 2)} & "
            f"{fmt_id(r['mlp']['nrmse_gabungan'], 4)} \\\\"
        )
    baris_t1.extend(
        [
            "\\midrule",
            f"Rerata $\\pm$ SD & --- & --- & "
            f"{fmt_id(cv_r['per_gas']['etilena']['mae_ppm_rerata'], 2)} $\\pm$ {fmt_id(cv_r['per_gas']['etilena']['mae_ppm_sd'], 2)} & "
            f"{fmt_id(cv_m['per_gas']['etilena']['mae_ppm_rerata'], 2)} $\\pm$ {fmt_id(cv_m['per_gas']['etilena']['mae_ppm_sd'], 2)} & "
            f"{fmt_id(cv_r['per_gas']['metana']['mae_ppm_rerata'], 2)} $\\pm$ {fmt_id(cv_r['per_gas']['metana']['mae_ppm_sd'], 2)} & "
            f"{fmt_id(cv_m['per_gas']['metana']['mae_ppm_rerata'], 2)} $\\pm$ {fmt_id(cv_m['per_gas']['metana']['mae_ppm_sd'], 2)} & "
            f"{fmt_id(cv_m['nrmse_gabungan_rerata'], 4)} $\\pm$ {fmt_id(cv_m['nrmse_gabungan_sd'], 4)} \\\\",
            "\\bottomrule",
            "\\end{tabular}",
            "\\end{table}",
        ]
    )
    (ROOT / "dok" / "tabel_per_lipatan.tex").write_text("\n".join(baris_t1) + "\n", encoding="utf-8")

    # Tabel 2: Evaluasi metrik wajib per gas pada blok uji beku (823 jendela)
    baris_t2 = [
        "\\begin{table}[htbp]",
        "\\centering",
        "\\small",
        "\\caption[Metrik evaluasi per gas pada blok uji beku]{Metrik wajib regresi (MAE, RMSE, bias, $R^2$, dan persentil residu) pada blok uji beku ($n=823$ jendela). Sumber: \\texttt{hasil/metrik\\_P3.json} dan \\texttt{hasil/residu\\_uji.csv}.}",
        "\\label{tbl:ujipergas}",
        "\\begin{tabular}{@{}llcccccc@{}}",
        "\\toprule",
        "\\textbf{Model} & \\textbf{Gas} & \\textbf{MAE (ppm)} & \\textbf{RMSE (ppm)} & \\textbf{Bias (ppm)} & \\textbf{$R^2$} & \\textbf{p05 / Med / p95 (ppm)} \\\\",
        "\\midrule",
    ]
    for label_m, d_m in [("Ridge (dasar)", uji_r), ("MLP 80-24-2", uji_m)]:
        for g_key, g_lbl in [("etilena", "Etilena"), ("metana", "Metana")]:
            g = d_m[g_key]
            baris_t2.append(
                f"{label_m} & {g_lbl} & {fmt_id(g['mae_ppm'], 2)} & {fmt_id(g['rmse_ppm'], 2)} & "
                f"{fmt_id(g['bias_ppm'], 2)} & {fmt_id(g['r2'], 3)} & "
                f"{fmt_id(g['residu_p05_ppm'], 2)} / {fmt_id(g['residu_median_ppm'], 2)} / {fmt_id(g['residu_p95_ppm'], 2)} \\\\"
            )
    baris_t2.extend(
        [
            "\\bottomrule",
            "\\end{tabular}",
            "\\end{table}",
        ]
    )
    (ROOT / "dok" / "tabel_uji_per_gas.tex").write_text("\n".join(baris_t2) + "\n", encoding="utf-8")

    print("[OK] dok/nilai.tex, dok/tabel_per_lipatan.tex, dan dok/tabel_uji_per_gas.tex dibangkitkan.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
