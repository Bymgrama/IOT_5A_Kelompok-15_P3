# waktu_inferensi_cdf.gp -- Distribusi kumulatif empiris waktu inferensi MLP P3 (1000 pengulangan, ESP32-S3).
# Masukan: dat/waktu_inferensi_cdf.dat (dihitung oleh tools/tangkap_uji_m4.py)
load "gnuplot/umum.gp"
set output "gbr/waktu_inferensi_cdf.pdf"

set xlabel "Waktu inferensi di ESP32-S3 (mikrodetik)"
set ylabel "Proporsi kumulatif"
set yrange [0:1.02]
set xrange [170:220]
set key bottom right

# Garis vertikal p95 = 179 us (dari hasil/ringkasan_m4.json)
set arrow from 179,0 to 179,1 nohead ls 9
set label "p95 = 179 us" at 181,0.55 tc rgb "#842020"

plot "dat/waktu_inferensi_cdf.dat" using 1:2 ls 1 with lines title "CDF empiris (n=1000, 240 MHz, cache panas)"
