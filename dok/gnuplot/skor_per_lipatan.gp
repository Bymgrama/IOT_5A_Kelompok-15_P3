# skor_per_lipatan.gp -- MAE per lipatan validasi silang luar (Blok Waktu Berjeda, 5 lipatan).
# Masukan: dat/skor_per_lipatan.dat
# Kolom: 1 lipatan | 2 ridge_mae_eth | 3 mlp_mae_eth | 4 ridge_mae_ch4 | 5 mlp_mae_ch4 | 6 ridge_nrmse | 7 mlp_nrmse
load "gnuplot/umum.gp"
set terminal pdfcairo enhanced font "Arial,9" size 15cm,6.8cm
set output "gbr/skor_per_lipatan.pdf"

set multiplot layout 1,2 margins 0.08,0.98,0.16,0.88 spacing 0.11

set xlabel "Lipatan CV luar (blok waktu)"
set ylabel "MAE Etilena (ppm)"
set xrange [0.8:5.2]
set yrange [0:3.5]
set xtics 1
set key top right reverse Left samplen 2 spacing 1.1
set title "(a) Etilena"
plot "dat/skor_per_lipatan.dat" using 1:3 ls 1 with linespoints title "MLP 80-24-2", \
     "" using 1:2 ls 9 with linespoints title "Ridge (garis dasar)"

set xlabel "Lipatan CV luar (blok waktu)"
set ylabel "MAE Metana (ppm)"
set xrange [0.8:5.2]
set yrange [0:50]
set xtics 1
set key top right reverse Left samplen 2 spacing 1.1
set title "(b) Metana"
plot "dat/skor_per_lipatan.dat" using 1:5 ls 1 with linespoints title "MLP 80-24-2", \
     "" using 1:4 ls 9 with linespoints title "Ridge (garis dasar)"

unset multiplot
