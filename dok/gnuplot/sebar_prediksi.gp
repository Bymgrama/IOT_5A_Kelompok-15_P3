# sebar_prediksi.gp -- Diagram sebar prediksi vs acuan pada blok uji beku D3 (n=823 jendela).
# Masukan: dat/sebar_prediksi.dat
# Kolom: 1 acuan_eth | 2 pred_eth | 3 res_eth | 4 acuan_ch4 | 5 pred_ch4 | 6 res_ch4
load "gnuplot/umum.gp"
set terminal pdfcairo enhanced font "Arial,9" size 15cm,7cm
set output "gbr/sebar_prediksi.pdf"

set multiplot layout 1,2 margins 0.08,0.98,0.15,0.88 spacing 0.12

set xlabel "Konsentrasi acuan Etilena (ppm)"
set ylabel "Konsentrasi prediksi Etilena (ppm)"
set xrange [-1:22]
set yrange [-4:24]
set key top left reverse Left samplen 2 spacing 1.1
set title "(a) Etilena (blok uji beku)"
plot "dat/sebar_prediksi.dat" using 1:2 with points pt 7 ps 0.42 lc rgb "#265C91" title "Prediksi MLP", \
     x with lines ls 9 title "Garis identitas (y = x)"

set xlabel "Konsentrasi acuan Metana (ppm)"
set ylabel "Konsentrasi prediksi Metana (ppm)"
set xrange [-10:315]
set yrange [-60:340]
set key top left reverse Left samplen 2 spacing 1.1
set title "(b) Metana (blok uji beku)"
plot "dat/sebar_prediksi.dat" using 4:5 with points pt 5 ps 0.42 lc rgb "#185636" title "Prediksi MLP", \
     x with lines ls 9 title "Garis identitas (y = x)"

unset multiplot
