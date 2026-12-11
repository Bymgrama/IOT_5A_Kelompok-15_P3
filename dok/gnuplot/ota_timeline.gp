# ota_timeline.gp -- Diagram urutan transisi keadaan uji OTA T-OTA-01 s.d. T-OTA-07 (Lampiran D.2.4).
# Masukan: dat/ota_timeline.dat
# Kolom: 1 indeks_skenario | 2 langkah_mulai | 3 langkah_selesai | 4 kode_keadaan
# kode_keadaan: 1 DOWNLOADING/OFFERED | 2 VERIFYING/READY/REBOOT | 3 SELF_TEST | 4 CONFIRMED | 5 FAILED | 6 ROLLED_BACK
load "gnuplot/umum.gp"
set output "gbr/ota_timeline.pdf"

set xlabel "Tahap transisi mesin keadaan OTA (urutan langkah)"
set ylabel "Skenario uji OTA"
set yrange [-0.6:6.6]
set xrange [0:8.5]
set ytics ("T-OTA-01" 0, "T-OTA-02" 1, "T-OTA-03" 2, "T-OTA-04" 3, "T-OTA-05" 4, "T-OTA-06" 5, "T-OTA-07" 6)
unset grid
set grid xtics lc rgb "#D6DBE1" lw 1 lt 1
set style fill solid 0.85 border lc rgb "#444444"

# Pemetaan warna per kode keadaan
set linetype 1 lc rgb "#265C91"
set linetype 2 lc rgb "#462D6E"
set linetype 3 lc rgb "#964B00"
set linetype 4 lc rgb "#185636"
set linetype 5 lc rgb "#842020"
set linetype 6 lc rgb "#C05621"

plot "dat/ota_timeline.dat" using (($2+$3)/2):1:(($3-$2)/2):(0.32):4 with boxxyerror lc variable notitle
