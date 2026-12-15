# Oyuncu Gelişim, Kırılma Penceresi ve Antrenman Etki Modeli

- Toplam oyuncu: 510; normal sezon oyuncu-sezon kaydı: 722.
- Modeller yalnızca değiştirilebilir saha içi ve atletik özellikleri kullanır (draft sırası hariç); ön işleme yalnızca eğitim katmanında öğrenilir.

## 1. Pozisyon Rol Modelleri (5×5 CV)

| rol    |   oyuncu |   pozitif |   cv_auc |   cv_std |   brier |   ozellik_sayisi |
|:-------|---------:|----------:|---------:|---------:|--------:|-----------------:|
| OL     |      121 |        38 |   0.6923 |   0.1163 |  0.2002 |               10 |
| DL     |       88 |        19 |   0.6576 |   0.2011 |  0.168  |               13 |
| LB     |       33 |         9 |   0.662  |   0.3159 |  0.178  |               13 |
| DB     |      118 |        29 |   0.8567 |   0.0976 |  0.1135 |               12 |
| WR     |      106 |        24 |   0.7526 |   0.1343 |  0.1603 |               14 |
| TE     |       42 |        11 |   0.9459 |   0.0945 |  0.077  |               13 |
| GLOBAL |      510 |       130 |   0.9127 |   0.0299 |  0.0967 |               12 |

## 2. Pozisyona Göre Gelişim / Kırılma Zaman Çizelgesi

| pozisyon   |   oyuncu |   y1_ilk25_oran |   y2_ilk25_oran |   y2_sicrama_oran |   y3_starter_2023 |   y1_med_snap |   y2_med_snap |   y3_med_snap |
|:-----------|---------:|----------------:|----------------:|------------------:|------------------:|--------------:|--------------:|--------------:|
| DB         |      118 |           0.254 |           0.256 |             0.115 |             0.229 |          20.5 |          20.9 |           6.5 |
| DL         |       88 |           0.261 |           0.268 |             0.122 |             0.115 |          15.7 |          16.2 |          17.5 |
| LB         |       33 |           0.303 |           0.3   |             0.143 |             0.364 |          13.9 |          19.9 |          16.5 |
| OL         |      121 |           0.264 |           0.265 |             0.098 |             0.297 |          26.3 |          18.3 |          26.1 |
| OTHER      |        2 |           1     |           1     |           nan     |           nan     |           2.9 |           1   |         nan   |
| TE         |       42 |           0.286 |           0.308 |             0.167 |             0.231 |           5.5 |           7   |           6.6 |
| WR         |      106 |           0.264 |           0.261 |             0.157 |             0.184 |           9   |          11.1 |           7.2 |

