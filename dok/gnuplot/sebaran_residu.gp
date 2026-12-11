# sebaran_residu.gp -- Histogram sebaran residu (prediksi - acuan) pada blok uji beku D3 (n=823).
# Masukan: dat/residu_etilena_hist.dat dan dat/residu_metana_hist.dat
load "gnuplot/umum.gp"
set terminal pdfcairo enhanced font "Arial,9" size 15cm,6.8cm
set output "gbr/sebaran_residu.pdf"

set style fill solid 0.78 border lc rgb "#333333"
set multiplot layout 1,2 margins 0.08,0.98,0.16,0.88 spacing 0.12

set xlabel "Residu Etilena: pred - acuan (ppm)"
set ylabel "Jumlah jendela"
set xrange [-8.5:8.5]
set yrange [0:*]
set boxwidth 0.55
set arrow 1 from 0, graph 0 to 0, graph 1 nohead ls 9
set key top right reverse Left samplen 2
set title "(a) Sebaran Residu Etilena"
plot "dat/residu_etilena_hist.dat" using 1:2 with boxes lc rgb "#265C91" title "Residu MLP"

set xlabel "Residu Metana: pred - acuan (ppm)"
set ylabel "Jumlah jendela"
set xrange [-125:125]
set yrange [0:*]
set boxwidth 8.2
set arrow 1 from 0, graph 0 to 0, graph 1 nohead ls 9
set key top right reverse Left samplen 2
set title "(b) Sebaran Residu Metana"
plot "dat/residu_metana_hist.dat" using 1:2 with boxes lc rgb "#185636" title "Residu MLP"

unset multiplot
