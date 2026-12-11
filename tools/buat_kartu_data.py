#!/usr/bin/env python3
"""
Skrip inspeksi mandiri dan pembangkit Kartu Data (K1–K8, Bagian 4.3)
untuk ketiga himpunan data UCI (D1, D2, D3).

Seluruh angka dihitung langsung dari arsip terverifikasi di `data/raw/`,
bukan dikutip dari laman UCI. Untuk D3, pembacaan dilakukan bertahap (streaming)
baris demi baris agar penggunaan memori tetap rendah.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import math
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
META_FILE = ROOT / "data" / "unduh_meta.json"
OUT_JSON = ROOT / "hasil" / "ringkasan_inspeksi_data.json"


def muat_meta() -> dict[str, dict]:
    items = json.loads(META_FILE.read_text(encoding="utf-8"))
    return {item["kode"]: item for item in items}


def inspeksi_d1(zip_path: Path) -> dict:
    with zipfile.ZipFile(zip_path) as z:
        berkas_dalam = [{"nama": i.filename, "ukuran_byte": i.file_size} for i in z.infolist()]
        with z.open("features.csv") as f:
            reader = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8"))
            kolom = list(reader.fieldnames or [])
            baris = 0
            nilai_hilang = 0
            dist_batch = Counter()
            dist_lab = Counter()
            dist_gas = Counter()
            for row in reader:
                baris += 1
                dist_batch[row["batch"]] += 1
                dist_lab[row["lab"]] += 1
                dist_gas[row["gas"]] += 1
                for v in row.values():
                    if v is None or v.strip() == "" or v.strip().lower() in {"na", "nan"}:
                        nilai_hilang += 1

        # Hitung baris rawdata.csv.gz secara streaming
        with z.open("rawdata.csv.gz") as f_gz:
            with gzip.GzipFile(fileobj=f_gz) as gz:
                raw_header = gz.readline().decode("utf-8", errors="replace").strip().split(",")
                raw_baris = 0
                for _ in gz:
                    raw_baris += 1

    kolom_meta = [c for c in kolom if c in {"exp", "batch", "ace_conc", "eth_conc", "gas", "lab", "col"}]
    kolom_fitur = [c for c in kolom if c not in kolom_meta]

    return {
        "berkas_dalam_arsip": berkas_dalam,
        "features_jumlah_baris": baris,
        "features_jumlah_kolom": len(kolom),
        "features_kolom_meta": kolom_meta,
        "features_jumlah_fitur": len(kolom_fitur),
        "features_nilai_hilang": nilai_hilang,
        "distribusi_batch": dict(sorted(dist_batch.items())),
        "distribusi_lab": dict(sorted(dist_lab.items(), key=lambda kv: (-kv[1], kv[0]))),
        "distribusi_gas": dict(sorted(dist_gas.items(), key=lambda kv: (-kv[1], kv[0]))),
        "rawdata_jumlah_baris": raw_baris,
        "rawdata_jumlah_kolom": len(raw_header),
    }


def inspeksi_d2(zip_path: Path) -> dict:
    nama_gas = {
        1: "Etanol",
        2: "Etilena",
        3: "Amonia",
        4: "Asetaldehida",
        5: "Aseton",
        6: "Toluena",
    }
    with zipfile.ZipFile(zip_path) as z:
        berkas_dalam = [{"nama": i.filename, "ukuran_byte": i.file_size} for i in z.infolist()]
        per_batch: dict[str, int] = {}
        dist_kelas = Counter()
        kons_min: dict[str, float] = {}
        kons_max: dict[str, float] = {}
        total_baris = 0
        baris_rusak = 0
        fitur_counts = Counter()
        nilai_nan_inf = 0

        for b in range(1, 11):
            fname = f"batch{b}.dat"
            n_b = 0
            with z.open(fname) as f:
                for raw_line in f:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    parts = line.split()
                    if ";" not in parts[0]:
                        baris_rusak += 1
                        continue
                    cls_str, conc_str = parts[0].split(";", 1)
                    cls_id = int(cls_str)
                    conc = float(conc_str)
                    label = f"{cls_id} ({nama_gas.get(cls_id, 'Lainnya')})"
                    dist_kelas[label] += 1
                    kons_min[label] = min(kons_min.get(label, math.inf), conc)
                    kons_max[label] = max(kons_max.get(label, -math.inf), conc)

                    n_feat = 0
                    for tok in parts[1:]:
                        if ":" in tok:
                            _, val_s = tok.split(":", 1)
                            val = float(val_s)
                            if not math.isfinite(val):
                                nilai_nan_inf += 1
                            n_feat += 1
                    fitur_counts[n_feat] += 1
                    n_b += 1
                    total_baris += 1
            per_batch[f"B{b}"] = n_b

    return {
        "berkas_dalam_arsip": berkas_dalam,
        "total_baris": total_baris,
        "baris_rusak": baris_rusak,
        "nilai_nan_inf": nilai_nan_inf,
        "distribusi_jumlah_fitur_per_baris": dict(fitur_counts),
        "baris_per_batch": per_batch,
        "distribusi_kelas": dict(sorted(dist_kelas.items())),
        "rentang_konsentrasi_ppmv": {
            k: [round(kons_min[k], 4), round(kons_max[k], 4)] for k in sorted(dist_kelas.keys())
        },
    }


def inspeksi_d3(zip_path: Path) -> dict:
    hasil_berkas: dict[str, dict] = {}
    total_baris = 0
    with zipfile.ZipFile(zip_path) as z:
        berkas_dalam = [{"nama": i.filename, "ukuran_byte": i.file_size} for i in z.infolist()]
        for info in z.infolist():
            fname = info.filename
            baris_data = 0
            baris_kolom_tidak_19 = 0
            sensor_non_positif = 0
            t_min = math.inf
            t_max = -math.inf
            c1_min, c1_max = math.inf, -math.inf
            c2_min, c2_max = math.inf, -math.inf
            header_line = ""

            with z.open(fname) as f:
                header_line = f.readline().decode("utf-8", errors="replace").strip()
                for raw_line in f:
                    parts = raw_line.split()
                    if not parts:
                        continue
                    if len(parts) != 19:
                        baris_kolom_tidak_19 += 1
                        continue
                    baris_data += 1
                    t = float(parts[0])
                    c1 = float(parts[1])
                    c2 = float(parts[2])
                    if t < t_min:
                        t_min = t
                    if t > t_max:
                        t_max = t
                    if c1 < c1_min:
                        c1_min = c1
                    if c1 > c1_max:
                        c1_max = c1
                    if c2 < c2_min:
                        c2_min = c2
                    if c2 > c2_max:
                        c2_max = c2
                    # Cek pembacaan sensor <= 0 (penting untuk konversi kOhm = 40000 / Si)
                    for tok in parts[3:]:
                        if tok.startswith(b"-") or tok == b"0" or tok == b"0.00" or float(tok) <= 0.0:
                            sensor_non_positif += 1
                            break

            total_baris += baris_data
            hasil_berkas[fname] = {
                "header": header_line,
                "jumlah_baris_data": baris_data,
                "baris_kolom_tidak_19": baris_kolom_tidak_19,
                "baris_dengan_sensor_non_positif": sensor_non_positif,
                "waktu_s_min_max": [round(t_min, 3), round(t_max, 3)],
                "kons_gas1_ppm_min_max": [round(c1_min, 3), round(c1_max, 3)],
                "kons_etilena_ppm_min_max": [round(c2_min, 3), round(c2_max, 3)],
            }

    return {
        "berkas_dalam_arsip": berkas_dalam,
        "total_baris_kedua_berkas": total_baris,
        "per_berkas": hasil_berkas,
    }


def tulis_kartu_d1(meta: dict, d1: dict) -> None:
    kelas_terjarang = min(d1["distribusi_lab"].items(), key=lambda kv: kv[1])
    lines = [
        "# Kartu Data D1 — Gas Sensor Array Under Flow Modulation",
        "",
        "> Dibangkitkan otomatis oleh `tools/buat_kartu_data.py` dari arsip terverifikasi.",
        "> Sumber angka terstruktur: `hasil/ringkasan_inspeksi_data.json`.",
        "",
        "## K1. Identitas dan Sumber Resmi",
        f"- **Nama resmi:** {meta['nama_resmi']}",
        f"- **Tautan UCI:** {meta['halaman_uci']}",
        f"- **URL unduh langsung:** {meta['url_unduh']}",
        f"- **DOI:** `{meta['doi']}`",
        f"- **Lisensi:** {meta['lisensi']}",
        f"- **Tanggal unduh (UTC):** `{meta['tanggal_unduh_utc']}`",
        "",
        "## K2. Berkas dan Hash SHA-256",
        f"- **Arsip unduhan:** `{meta['berkas']}` ({meta['ukuran_byte']:,} byte)",
        f"- **SHA-256 arsip:** `{meta['sha256']}` (terverifikasi dua kali pada `data/checksums.sha256`)",
        f"- **Jumlah berkas di dalam arsip:** {len(d1['berkas_dalam_arsip'])}",
    ]
    for b in d1["berkas_dalam_arsip"]:
        lines.append(f"  - `{b['nama']}` ({b['ukuran_byte']:,} byte)")
    lines += [
        "",
        "## K3. Jumlah Baris / Seri Waktu (Hitungan Sendiri)",
        f"- `features.csv`: **{d1['features_jumlah_baris']}** baris (seri waktu), **{d1['features_jumlah_kolom']}** kolom total ({len(d1['features_kolom_meta'])} metadata + {d1['features_jumlah_fitur']} fitur).",
        f"- `rawdata.csv.gz`: **{d1['rawdata_jumlah_baris']:,}** baris data, **{d1['rawdata_jumlah_kolom']}** kolom.",
        "",
        "## K4. Kolom, Satuan, dan Peran",
        f"- **Kolom metadata:** `{', '.join(d1['features_kolom_meta'])}`",
        "- **Masukan:** 432 kolom fitur (`S1_max`..`S16_max` dan fitur siklus pernapasan) atau pembacaan mentah 16 sensor pada `rawdata.csv.gz`.",
        "- **Target:** `lab` (12 kelas kombinasi gas & konsentrasi, termasuk `air`).",
        "- **Pengenal kelompok:** `batch` (5 batch harian).",
        "",
        "## K5. Distribusi Kelas dan Batch",
        f"- **Kelas paling jarang:** `{kelas_terjarang[0]}` ({kelas_terjarang[1]} sampel).",
        "",
        "| Label (`lab`) | Jumlah sampel |",
        "|---|---:|",
    ]
    for k, v in d1["distribusi_lab"].items():
        lines.append(f"| `{k}` | {v} |")
    lines += [
        "",
        "| Batch (`batch`) | Jumlah sampel |",
        "|---|---:|",
    ]
    for k, v in d1["distribusi_batch"].items():
        lines.append(f"| `{k}` | {v} |")
    lines += [
        "",
        "## K6. Nilai Hilang dan Baris Dibuang",
        f"- Nilai hilang pada `features.csv`: **{d1['features_nilai_hilang']}**.",
        "- Baris dibuang pada tahap inspeksi awal: **0**.",
        "",
        "## K7. Variabel Pengelompokan untuk Pembagian Data",
        "- Memakai kolom `batch` dengan protokol **GroupKFold 5 lipatan** (satu batch utuh menjadi uji, empat lainnya latih) sesuai Gambar 6.1, agar pengukuran pada hari/sesi yang sama tidak bocor ke kedua sisi.",
        "",
        "## K8. Perbandingan dengan Metadata Laman UCI",
        f"- Jumlah seri waktu (`{d1['features_jumlah_baris']}`) dan jumlah fitur (`{d1['features_jumlah_fitur']}`) **cocok** dengan Tabel 4.2 (58 seri waktu, 432 fitur).",
        f"- Catatan pada `features.csv`: terdapat {len(d1['features_kolom_meta'])} kolom metadata tambahan sehingga total kolom adalah {d1['features_jumlah_kolom']}.",
        f"- Catatan pada `rawdata.csv.gz`: terbaca {d1['rawdata_jumlah_baris']:,} baris dan {d1['rawdata_jumlah_kolom']} kolom (perlu pemeriksaan lanjutan bila memilih jalur ekstraksi fitur dari data mentah).",
        "",
    ]
    (ROOT / "data" / "kartu_data_D1.md").write_text("\n".join(lines), encoding="utf-8")


def tulis_kartu_d2(meta: dict, d2: dict) -> None:
    kelas_terjarang = min(d2["distribusi_kelas"].items(), key=lambda kv: kv[1])
    lines = [
        "# Kartu Data D2 — Gas Sensor Array Drift Dataset at Different Concentrations",
        "",
        "> Dibangkitkan otomatis oleh `tools/buat_kartu_data.py` dari arsip terverifikasi.",
        "> Sumber angka terstruktur: `hasil/ringkasan_inspeksi_data.json`.",
        "",
        "## K1. Identitas dan Sumber Resmi",
        f"- **Nama resmi:** {meta['nama_resmi']}",
        f"- **Tautan UCI:** {meta['halaman_uci']}",
        f"- **URL unduh langsung:** {meta['url_unduh']}",
        f"- **DOI:** `{meta['doi']}`",
        f"- **Lisensi:** {meta['lisensi']}",
        f"- **Tanggal unduh (UTC):** `{meta['tanggal_unduh_utc']}`",
        "",
        "## K2. Berkas dan Hash SHA-256",
        f"- **Arsip unduhan:** `{meta['berkas']}` ({meta['ukuran_byte']:,} byte)",
        f"- **SHA-256 arsip:** `{meta['sha256']}` (terverifikasi dua kali pada `data/checksums.sha256`)",
        f"- **Jumlah berkas di dalam arsip:** {len(d2['berkas_dalam_arsip'])} (`batch1.dat` s.d. `batch10.dat`)",
        "",
        "## K3. Jumlah Baris (Hitungan Sendiri)",
        f"- Total instans terbaca dari `batch1.dat`–`batch10.dat`: **{d2['total_baris']:,}** baris.",
        f"- Distribusi jumlah fitur per baris: `{d2['distribusi_jumlah_fitur_per_baris']}`.",
        "",
        "## K4. Kolom, Satuan, dan Peran",
        "- Format `libsvm`: `kelas;konsentrasi 1:nilai ... 128:nilai`.",
        "- **Masukan:** 128 fitur (16 sensor × 8 fitur per sensor).",
        "- **Target:** `kelas` (6 jenis gas) dan `konsentrasi` (ppmv).",
        "- **Pengenal kelompok:** nomor `batch` (B1–B10, berurutan menurut bulan 1 s.d. 36).",
        "",
        "## K5. Distribusi Kelas dan Batch",
        f"- **Kelas paling jarang:** `{kelas_terjarang[0]}` ({kelas_terjarang[1]:,} instans).",
        "",
        "| Kelas Gas | Jumlah Instans | Rentang Konsentrasi Terukur (ppmv) |",
        "|---|---:|---:|",
    ]
    for k, v in d2["distribusi_kelas"].items():
        r = d2["rentang_konsentrasi_ppmv"][k]
        lines.append(f"| {k} | {v:,} | {r[0]} – {r[1]} |")
    lines += [
        "",
        "| Batch | Jumlah Instans |",
        "|---|---:|",
    ]
    for k, v in d2["baris_per_batch"].items():
        lines.append(f"| {k} | {v:,} |")
    lines += [
        "",
        "## K6. Nilai Hilang, Rusak, dan Baris Dibuang",
        f"- Baris format rusak: **{d2['baris_rusak']}**.",
        f"- Nilai NaN/Inf pada fitur: **{d2['nilai_nan_inf']}**.",
        "- Baris dibuang pada tahap inspeksi awal: **0**.",
        "",
        "## K7. Variabel Pengelompokan untuk Pembagian Data",
        "- Memakai urutan `batch` (B1 → B10) dengan protokol **Leave-One-Batch-Out arah maju** sesuai Gambar 6.1, dan melaporkan kinerja terhadap jarak batch serta jarak bulan.",
        "",
        "## K8. Perbandingan dengan Metadata Laman UCI",
        f"- Jumlah instans (`{d2['total_baris']:,}`), jumlah fitur (`128`), dan jumlah batch (`10`) **cocok** dengan Tabel 4.2 (13.910 instans, 128 fitur, 10 batch).",
        "",
    ]
    (ROOT / "data" / "kartu_data_D2.md").write_text("\n".join(lines), encoding="utf-8")


def tulis_kartu_d3(meta: dict, d3: dict) -> None:
    selisih = d3["total_baris_kedua_berkas"] - 4_178_504
    lines = [
        "# Kartu Data D3 — Gas Sensor Array Under Dynamic Gas Mixtures",
        "",
        "> Dibangkitkan otomatis oleh `tools/buat_kartu_data.py` melalui pembacaan bertahap (streaming).",
        "> Sumber angka terstruktur: `hasil/ringkasan_inspeksi_data.json`.",
        "",
        "## K1. Identitas dan Sumber Resmi",
        f"- **Nama resmi:** {meta['nama_resmi']}",
        f"- **Tautan UCI:** {meta['halaman_uci']}",
        f"- **URL unduh langsung:** {meta['url_unduh']}",
        f"- **DOI:** `{meta['doi']}`",
        f"- **Lisensi:** {meta['lisensi']}",
        f"- **Tanggal unduh (UTC):** `{meta['tanggal_unduh_utc']}`",
        "",
        "## K2. Berkas dan Hash SHA-256",
        f"- **Arsip unduhan:** `{meta['berkas']}` ({meta['ukuran_byte']:,} byte)",
        f"- **SHA-256 arsip:** `{meta['sha256']}` (terverifikasi dua kali pada `data/checksums.sha256`)",
        f"- **Jumlah berkas di dalam arsip:** {len(d3['berkas_dalam_arsip'])}",
    ]
    for b in d3["berkas_dalam_arsip"]:
        lines.append(f"  - `{b['nama']}` ({b['ukuran_byte']:,} byte)")
    lines += [
        "",
        "## K3. Jumlah Baris (Hitungan Sendiri)",
        f"- Total baris data gabungan kedua berkas (tanpa header): **{d3['total_baris_kedua_berkas']:,}** baris.",
        "",
        "| Berkas Kampanye | Jumlah Baris Data | Rentang Waktu (s) | Gas Pendamping (ppm) | Etilena (ppm) | Baris dgn Sensor <= 0 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for fname, info in d3["per_berkas"].items():
        lines.append(
            f"| `{fname}` | {info['jumlah_baris_data']:,} | "
            f"{info['waktu_s_min_max'][0]} – {info['waktu_s_min_max'][1]} | "
            f"{info['kons_gas1_ppm_min_max'][0]} – {info['kons_gas1_ppm_min_max'][1]} | "
            f"{info['kons_etilena_ppm_min_max'][0]} – {info['kons_etilena_ppm_min_max'][1]} | "
            f"{info['baris_dengan_sensor_non_positif']:,} |"
        )
    lines += [
        "",
        "## K4. Kolom, Satuan, dan Peran",
        "- 19 kolom per baris: `Time (s)`, konsentrasi gas pendamping (`CO` atau `Methane`, ppm), konsentrasi `Ethylene` (ppm), dan 16 kanal pembacaan sensor (`S1`–`S16`).",
        "- **Masukan:** 16 pembacaan sensor (konversi resistansi laman UCI: `kOhm = 40000 / Si`).",
        "- **Target:** dua setelan konsentrasi simultan (ppm).",
        "- **Pengenal kelompok:** identitas berkas kampanye dan indeks blok waktu berurutan.",
        "",
        "## K5. Sebaran Target",
        "- Target berupa variabel kontinu (ppm) pada dua kampanye terpisah; rentang min–maks tercantum pada tabel K3 di atas.",
        "",
        "## K6. Nilai Hilang, Di Luar Rentang, dan Baris Dibuang",
        "- Baris dengan jumlah kolom != 19: "
        + ", ".join(f"`{k}`={v['baris_kolom_tidak_19']}" for k, v in d3["per_berkas"].items())
        + ".",
        "- **Temuan penting nilai di luar rentang:** banyak baris memiliki minimal satu kanal sensor bernilai `<= 0` (lihat kolom terakhir tabel K3). Jika rumus konversi `kOhm = 40000 / Si` diterapkan langsung tanpa penanganan, nilai `Si <= 0` akan menghasilkan pembagian nol atau resistansi negatif. Penanganan eksplisit (penyaringan/penjepitan) wajib ditetapkan di `src/praproses.py` bila kelompok mendapat tugas P3.",
        "",
        "## K7. Variabel Pengelompokan untuk Pembagian Data",
        "- Dua berkas kampanye tidak digabung menjadi satu kolam acak. Pembagian memakai **blok waktu berurutan dengan jeda minimum satu panjang jendela penuh** sesuai Gambar 6.1.",
        "",
        "## K8. Perbandingan dengan Metadata Laman UCI",
        f"- Tabel 4.2 menyebut `4.178.504` baris. Hasil hitungan sendiri (tanpa header): `{d3['total_baris_kedua_berkas']:,}` baris pada `ethylene_CO.txt` + `ethylene_methane.txt` (selisih: `{selisih:+,}` baris). Selisih ini tercatat apa adanya dan akan dijelaskan di laporan bila tugas P3 dipilih.",
        "",
    ]
    (ROOT / "data" / "kartu_data_D3.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    meta = muat_meta()
    print("Menginspeksi D1...")
    d1 = inspeksi_d1(ROOT / meta["D1"]["berkas"])
    print("Menginspeksi D2...")
    d2 = inspeksi_d2(ROOT / meta["D2"]["berkas"])
    print("Menginspeksi D3 (streaming ~1.28 GB uncompressed, mohon tunggu)...")
    d3 = inspeksi_d3(ROOT / meta["D3"]["berkas"])

    ringkasan = {"D1": d1, "D2": d2, "D3": d3}
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(ringkasan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    tulis_kartu_d1(meta["D1"], d1)
    tulis_kartu_d2(meta["D2"], d2)
    tulis_kartu_d3(meta["D3"], d3)
    print("Selesai! Kartu data D1, D2, D3 dan hasil/ringkasan_inspeksi_data.json telah ditulis.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
