# NFL Big Data Bowl 2027 — Final Araştırma ve Modelleme Raporu

**Tarih:** 15 Aralık 2026 · **Kapsam:** Görev A, Gelecek Tahmini, A2, B1, C1 ve G1–G7 genişletmeleri  
**Veri Kaynağı:** Yalnızca NFL Big Data Bowl 2027 yarışma veri seti (dış veri kullanılmamıştır).

> **İzlenebilirlik ve yuvarlama kuralı:** Bu rapordaki tüm sayısal bulgular `nfl/ciktilar/` altındaki otomatik üretilmiş `RAPOR.md` ve CSV dosyalarından alınmış, kaynakları dipnotlarla belirtilmiştir. Tüm ROC-AUC ve R² değerleri 3 ondalık basamağa, p-değerleri 2 anlamlı basamağa yuvarlanmıştır. İstatistiksel olarak "anlamlı değil" ifadesi, "etkisi yoktur" anlamında değil, "önceden belirlenen ölçüt ve örneklem gücünde anlamlı fark saptanamadı" anlamında kullanılır.

---

## 1. Özet

Bu çalışma, **NFL Big Data Bowl 2027** veri setindeki 510 oyuncunun (2023–2025 draft sınıfları) draft öncesi Combine ölçümleri, 10 Hz Combine sensör kayıtları ve 22,6 milyon satırlık maç sensör kayıtlarından hangi bilgilerin oyuncu kariyer başarısını ve oyun içi performansı öngördüğünü sistematik, sızıntısız ve ön kayıtlı (`nfl/TASARIM.md`) bir protokolle incelemektedir.[^yapilanlar]

Temel bulgular dört başlıkta toplanır:

1. **Draft öncesi kariyer tahmini (Görev A, Gelecek Tahmini, A2):** Kalıcı starter tahmininde (`start_rate ≥ 0.5`) en güçlü sinyal draft sırasıdır (`Draft | LogReg` AUC = **0,916**, %95 GA `[0,881; 0,937]`, PR-AUC = 0,756).[^gorev_a] Combine ölçümleri tek başına orta düzeyde bilgi taşır (AUC = **0,745**), ancak draft sırasına eklendiğinde performansı anlamlı biçimde artırmaz (`Combine+Takip+Draft | CNN-Hibrit` fark = −0,012, Holm `p = 0,39`).[^gorev_a] Aynı örüntü 4 hedef tanımında, sınıf dışarıda bırakma doğrulamasında (`0,921 / 0,925 / 0,894`), 3 sezonluk gelecek tahmininde (`AUC = 0,921`)[^ileri] ve sezon başına snap regresyonunda (`Draft | Ridge` R² = **0,541**, Spearman = 0,753; H-A2 **desteklendi**)[^gorev_a2] tekrarlanır.
2. **Çaylak sezonundan sonraki sezona geçiş (B1):** Çaylak sezonu maç istatistiklerinin draft sırasına eklenmesi ROC-AUC'yi **0,883**'ten **0,911**'e yükseltmiştir (+0,028; OOF eşli bootstrap %95 GA `[0,007; 0,056]`), ancak düzeltilmiş t-testinde (`p = 0,076`, Holm `p = 1,0`) önceden belirlenen anlamlılık eşiğini (`Holm p < 0,05`) geçmemiştir (H-B1 **desteklenmedi**).[^gorev_b1] Yön pozitiftir; bu sonuç "çaylak verisinin etkisi yoktur" değil, mevcut iki sınıflı örneklemde (`n = 337`) önceden belirlenen ölçüte göre istatistiksel anlamlılığa ulaşılamadığı biçiminde yorumlanır.
3. **Oyun düzeyinde derin öğrenme (C1):** 52.930 oyuncu-oyun kaydında (`156` oyuncu, `11` rota sınıfı) ham hareket dizisini işleyen **1D-CNN**, gruplu 5-katlı doğrulamada makro-F1 = **0,735** (doğruluk 0,822) ile en iyi özellik tabanlı model olan MLP'yi (**0,697**, Holm `p = 0,0075`) anlamlı biçimde geçmiştir.[^gorev_c1] 2025 zaman testinde de 1D-CNN (**0,728**) MLP'den (**0,697**) anlamlı düzeyde üstündür (McNemar `χ² = 316,0`, `p = 1,1×10⁻⁷⁰`; H-C1 **desteklendi**).[^gorev_c1]
4. **Veri ölçeği ve derin öğrenme ilişkisi:** Derin öğrenme küçük oyuncu düzeyli örneklemde (`n = 510`, Görev A ham dizi CNN AUC = **0,564**) şans düzeyine yakın kalırken, yüksek hacimli oyun düzeyli takip verisinde (`n = 52.930`, C1 makro-F1 = **0,735**) açık ara en iyi sonucu vermiştir.[^gorev_a][^gorev_c1]

---

## 2. Giriş ve Problem Tanımı

NFL kulüpleri her yıl Combine testlerinde hem klasik atletik ölçümler (40-yard dash, 3-cone, bench press vb.) hem de 10 Hz giyilebilir sensör izleri toplamaktadır. Bu projenin temel araştırma sorusu şudur:

> Bir NFL oyuncusunun verisinden ileride takımında kalıcı rol edinip edinmeyeceği ve saha içi hareket örüntüleri ne ölçüde tahmin edilebilir; hangi veri kaynağı (draft kararı, Combine ölçümleri, Combine sensör kayıtları, çaylak sezonu maç verisi, oyun içi takip dizileri) gerçekten ek bilgi sağlar?

Çalışma üç farklı makine öğrenmesi problem türünü kapsar:
- **İkili sınıflandırma:** Görev A (kalıcı starter), Gelecek Tahmini (ilk 3 sezon), B1 (sonraki sezon ilk %25 snap) ve G6/C2 (pas korumada baskı yeme).
- **Regresyon:** Görev A2 (sezon başına ortalama snap sayısı).
- **Çok sınıflı zaman serisi sınıflandırması:** Görev C1 ve G5 (snap sonrası hareket izinden rota tanıma).

---

## 3. Veri ve Bütünlük Denetimi

Tüm analizler yalnızca `data/nfl-big-data-bowl-2027/` altındaki 9 ham CSV dosyasıyla (yaklaşık 2,2 GB) yürütülmüştür.[^yapilanlar]

| Kontrol | Sonuç | Kaynak |
|---|---|---|
| Satır yapısı | 22,6 milyon takip satırında bozuk satır yok | `YAPILANLAR.md` |
| Birincil anahtar tekilliği | `players`, `combine_results`, `player_career_successes`: 510 tekil `nfl_id` | `YAPILANLAR.md` |
| Yabancı anahtar bütünlüğü | Tüm `nfl_id` → `players.csv`; tüm `game_id` → `games.csv` | `YAPILANLAR.md` |
| Sezon tutarlılığı | Her `game_tracking_<yıl>.csv` yalnız kendi sezonunun maçlarını içerir | `YAPILANLAR.md` |
| Oyuncu kapsama | 510 oyuncunun 497'sinde `player_play` kaydı var (13 oyuncu hiç oynamamış) | `YAPILANLAR.md` |

| Dosya | Satır | İçerik Özeti |
|---|---|---|
| `players.csv` | 510 | Draft yılı (2023: 160, 2024: 177, 2025: 173), pozisyon, draft sırası (127 draft edilmemiş) |
| `combine_results.csv` | 510 | 12 Combine ölçümü (`forty` %17, `three_cone` %65 eksik) |
| `combine_tracking.csv` | 463.189 | 10 Hz drill sensör kayıtları, 56 drill türü |
| `game_tracking_2023/24/25.csv` | 3,7 / 7,8 / 11,2 milyon | 10 Hz maç sensör kayıtları (**yalnız bu 510 oyuncu**) |
| `player_play.csv` | 314.197 | Oyuncu-oyun istatistikleri (rota, baskı, hedeflenme vb.) |
| `player_career_successes.csv` | 510 | 2025 sonuna kadar kariyer toplamları (sezonlara bölünmemiş) |

---

## 4. Yöntem

### 4.1 Özellik Setleri ve Veri Sızıntısı Önleme
- **Draft:** `log(draft sırası)`, draft edilmeme bayrağı (`pick_filled = 262`), tur (`round_filled`).
- **Combine + Bağlam:** 12 Combine ölçümü, BMI, speed score, NGS atletizm skoru, draft yaşı, pozisyon ve sınıf kukla değişkenleri.
- **Combine Takip Özeti:** Deneme bazında tepe hız/ivme, ortalama hız, süre ve dönüş hızı (drill içinde denetimsiz z-skoru; oyuncu başına en iyi deneme).
- **Ön işleme disiplini:** `SimpleImputer(median, add_indicator=True)` ve `StandardScaler` her zaman bir `Pipeline` içinde **yalnızca eğitim katmanında** öğrenilir; test katmanı hiçbir zaman doldurma, ölçekleme veya model seçiminde kullanılmaz.

### 4.2 Modeller
Tüm modeller ortak `fit(ctx, idx)` / `predict(ctx, idx)` arayüzünü uygular (`nfl/modeller.py`):
- **Klasik modeller:** Dummy (taban), Lojistik Regresyon / Ridge, kNN, SVM / SVR (RBF), Rastgele Orman, Histogram Gradient Boosting, MLP.
- **Derin öğrenme (PyTorch):** Combine deneme kümeleri için set-of-sequences 1D-CNN ve CNN-Hibrit (`modeller.py`); rota tanıma için 1D-CNN (`gorev_c1.py`) ile G5'te eklenen GRU, LSTM, TCN-ResNet ve Transformer (`gorev_c1_genisletme.py`); pas koruma için `PressureCNN` (`gorev_c2.py`).

### 4.3 Doğrulama ve İstatistiksel Testler
- **Görev A, A2, B1:** Tekrarlı tabakalı 5-katlı × 5 tekrar CV (25 test katmanı, `seed=42`); Gelecek Tahmini'nde 5 × 10 tekrar.
- **Görev C1, G5, G6:** Oyuncuya göre gruplu 5-katlı CV (`GroupKFold`, aynı oyuncu hem eğitimde hem testte yer almaz) + 2025 zaman testi (`2023–2024 → 2025`).
- **İstatistiksel testler:** Çoklu model karşılaştırmasında Friedman testi (Demšar, 2006), referans modele karşı Nadeau–Bengio (2003) düzeltilmiş t-testi + Holm (1979) düzeltmesi, OOF tahminleri üzerinde 2.000 tekrarlı eşli bootstrap %95 güven aralığı (Efron & Tibshirani, 1993) ve C1/G5 zaman testinde McNemar (1947) testi.

---

## 5. Görev A: Draft Öncesi Veriden Kalıcı Starter Tahmini

- **Ana hedef:** `start_rate = career_games_started / (17 × oynanabilir sezon) ≥ 0.5` → 103 / 510 pozitif (%20,2).[^gorev_a]
- **Friedman testi (Dummy hariç 23 model):** `χ² = 474,0`, `p = 1,9×10⁻⁸⁶`.[^gorev_a]

| Özellik Seti | En İyi Model | ROC-AUC (5×5 CV) | %95 GA (OOF) | PR-AUC | Brier | Draft'a Fark (Holm p) |
|---|---|---:|---|---:|---:|---|
| **Draft** | LogReg | **0,916** | `[0,881; 0,937]` | 0,756 | 0,092 | Referans |
| Combine+Takip+Draft | CNN-Hibrit | 0,903 | `[0,875; 0,935]` | 0,736 | 0,097 | −0,012 (`p = 0,39`) |
| Combine+Takip+Draft | LogReg | 0,896 | `[0,862; 0,926]` | 0,723 | 0,099 | −0,020 (`p = 0,32`) |
| Combine | LogReg | 0,745 | `[0,689; 0,801]` | 0,489 | 0,139 | −0,171 (`p < 1,0×10⁻⁴`) |
| Combine+Takip | LogReg | 0,733 | `[0,675; 0,792]` | 0,473 | 0,142 | −0,182 (`p < 1,0×10⁻⁴`) |
| Takip dizisi | 1D-CNN | 0,564 | `[0,513; 0,642]` | 0,280 | 0,161 | −0,351 (`p < 1,0×10⁻⁴`) |
| Draft | Dummy | 0,500 | `[0,426; 0,552]` | 0,202 | 0,161 | −0,416 (`p < 1,0×10⁻⁴`) |

- **Sınıf dışarıda bırakma (`Draft | LogReg`):** 2023 = **0,921**, 2024 = **0,925**, 2025 = **0,894**.[^gorev_a]
- **Hedef dayanıklılığı (`Draft` en iyi sklearn):** eşik ≥0,5 = **0,916**, ≥0,4 = **0,882**, ≥0,6 = **0,913**, pozisyon içi ilk %20 snap = **0,881**.[^gorev_a]
- **Pozisyon bazında (`Draft` OOF AUC):** OL **0,970** (`n = 121`), WR **0,904** (`n = 106`), TE **0,902** (`n = 42`), LB **0,893** (`n = 33`), DB **0,891** (`n = 118`), DL **0,879** (`n = 88`).[^gorev_a]
- **Ödüllü oyuncu kontrolü (12 All-Pro / Pro Bowl):** `Draft | LogReg` ortalama tahmin yüzdeliği **0,859** (AUC = 0,867); `Combine | LogReg` ortalama yüzdeliği **0,684** (AUC = 0,687).[^gorev_a]
- **Permütasyon önemi:** Draft yokken (`Combine+Takip | LogReg`) en etkili değişken **draft yaşı** (AUC kaybı 0,129); Draft eklendiğinde (`Combine+Takip+Draft | LogReg`) **tur** (`round_filled`, 0,091) ve **log draft sırası** (`log_pick`, 0,078) baskındır.[^gorev_a]

---

## 6. Gelecek Tahmini: İlk 3 Sezonda Kalıcı Starter

- **Eğitim:** 3 sezonu tamamen gözlenen 2023 sınıfı (`n = 160`, 36 pozitif, %22,5); 5-katlı × 10 tekrar CV.[^ileri]
- **Seçilen model:** `Draft | LogReg` (AUC = **0,921**, %95 GA `[0,860; 0,958]`, PR-AUC = 0,804, Brier = 0,093).[^ileri]
- **Zaman kontrolü (2023 → 2024, 2 sezonluk yaklaşık hedef):** `Draft | LogReg` AUC = **0,925**; `Combine+Takip+Draft | RandomForest` AUC = **0,929**; `Combine | GradBoost` AUC = **0,712**.[^ileri]
- **Gelecek tahminleri:** 2024 ve 2025 sınıflarındaki **350 oyuncu** için 3 sezonluk olasılık tahminleri `nfl/ciktilar/ileri_tahmin/gelecek_tahminleri.csv` dosyasında üretilmiştir; kesin doğrulama 2026 ve 2027 sezonları sonunda yapılacaktır.[^ileri]

---

## 7. Görev A2: Sezon Başına Snap Sayısı (Regresyon)

- **Hedef:** `(career_offensive_snaps + career_defensive_snaps) / oynanabilir sezon` (`n = 510`, ortalama 280, medyan 152, sıfır olan 105 oyuncu).[^gorev_a2]
- **Friedman testi:** `χ² = 406,7`, `p = 1,8×10⁻⁷⁴`.[^gorev_a2]

| Özellik Seti | En İyi Model | R² (5×5 CV) | %95 GA (OOF) | MAE (snap) | Spearman | Draft'a Fark (Holm p) |
|---|---|---:|---|---:|---:|---|
| **Draft** | Ridge | **0,541** | `[0,479; 0,597]` | 156,7 | 0,753 | Referans |
| Combine+Takip+Draft | RandomForest | 0,533 | `[0,482; 0,587]` | 164,7 | 0,743 | −0,008 (`p = 1,0`) |
| Combine+Takip+Draft | GradBoost | 0,532 | `[0,487; 0,615]` | 156,0 | 0,710 | −0,009 (`p = 1,0`) |
| Combine | RandomForest | 0,204 | `[0,157; 0,272]` | 222,8 | 0,440 | −0,337 (`p < 1,0×10⁻⁴`) |
| Combine+Takip | RandomForest | 0,197 | `[0,150; 0,258]` | 225,5 | 0,434 | −0,344 (`p < 1,0×10⁻⁴`) |
| Draft | Ortalama (Dummy) | −0,003 | `[−0,011; 0,000]` | 259,6 | — | −0,543 (`p < 1,0×10⁻⁴`) |

- **Ön kayıtlı hipotez H-A2:** Combine/Takip bilgisinin Draft modelinin R²'sini anlamlı biçimde artırmayacağı öngörülmüştü → **DESTEKLENDİ**.[^gorev_a2]

---

## 8. Görev B1: Çaylak Sezonundan Sonraki Sezonu Tahmin

- **Hedef:** Sonraki normal sezonda `player_play` snap sayısının kendi draft sınıfı ve pozisyon grubu içinde ilk %25'te olması (`n = 337`, 2023+2024 sınıfları, 90 pozitif, %26,7; çaylak yılında hiç oynamayan 84 oyuncu).[^gorev_b1]
- **Friedman testi:** `χ² = 201,5`, `p = 1,7×10⁻³²`.[^gorev_b1]

| Özellik Seti | En İyi Model | ROC-AUC (5×5 CV) | %95 GA (OOF) | Zaman Testi (2023→2024) | Draft'a Fark (p / Holm p) |
|---|---|---:|---|---:|---|
| **Draft+Çaylak** | LogReg | **0,911** | `[0,873; 0,939]` | **0,909** | +0,028 (`p = 0,076` / Holm `p = 1,0`) |
| Draft+Çaylak+Combine | RandomForest | 0,895 | `[0,853; 0,926]` | 0,901 | +0,013 (`p = 0,42` / Holm `p = 1,0`) |
| Çaylak | LogReg | 0,884 | `[0,841; 0,918]` | 0,878 | +0,001 (`p = 0,95` / Holm `p = 1,0`) |
| Draft | LogReg | 0,883 | `[0,838; 0,918]` | 0,899 | Referans |

- **Ön kayıtlı hipotez H-B1:** Çaylak sezonu bilgisinin AUC'yi anlamlı biçimde artıracağı öngörülmüştü (`Holm p < 0,05`) → **DESTEKLENMEDİ**.[^gorev_b1]
- **Yorum disiplini:** OOF eşli bootstrap farkı `+0,030` (`%95 GA [0,007; 0,056]`, `p = 0,008`) ile pozitif yönlüdür; ancak tekrarlı CV katman bağımlılığını dikkate alan düzeltilmiş t-testi (`p = 0,076`) ve çoklu karşılaştırma Holm düzeltmesi (`p = 1,0`) önceden belirlenen anlamlılık eşiğini aşmamıştır. Dolayısıyla bulgu **"etkisi yoktur"** değil, **"yön pozitif olmakla birlikte bu örneklemde önceden belirlenen ölçüte göre istatistiksel olarak anlamlı değildir"** biçiminde raporlanır.
- **2026 tahmini:** Seçilen `Draft+Çaylak | LogReg` modeli 2025 sınıfına uygulanarak `nfl/ciktilar/gorev_b1/tahmin_2026.csv` üretilmiştir.[^gorev_b1]

---

## 9. Görev C1: Maç Hareket Kaydından Rota Tanıma (1D-CNN)

- **Veri:** 52.930 oyuncu-oyun, 156 oyuncu, 11 sınıf (10 ana rota + 300'den az örnekli `WHEEL`/`ANGLE` için `DİĞER`), snap anından itibaren 35 kare (3,5 sn).[^gorev_c1]

| Model | Makro-F1 (Gruplu 5-Katlı) | Doğruluk (CV) | 2025 Zaman Testi Makro-F1 | 1D-CNN − Model (Holm p) |
|---|---:|---:|---:|---|
| **1D-CNN** | **0,735** | **0,822** | **0,728** | Referans |
| MLP | 0,697 | 0,781 | 0,697 | +0,039 (`p = 0,0075`) |
| GradBoost | 0,680 | 0,757 | — | +0,055 (`p = 0,0075`) |
| RandomForest | 0,672 | 0,751 | — | +0,063 (`p = 0,0014`) |
| LogReg | 0,636 | 0,728 | — | +0,099 (`p = 0,0003`) |
| kNN | 0,632 | 0,713 | — | +0,104 (`p = 0,0001`) |
| En sık sınıf | 0,028 | 0,183 | — | +0,707 (`p < 1,0×10⁻⁴`) |

- **2025 Zaman Testi McNemar (1D-CNN vs MLP):** Yalnız CNN doğru = **2.079**, yalnız MLP doğru = **1.079**, `χ² = 316,0`, `p = 1,1×10⁻⁷⁰`.[^gorev_c1]
- **2025 sınıf bazında F1 (1D-CNN):** `CROSS` 0,861, `OUT` 0,851, `HITCH` 0,843, `FLAT` 0,841, `GO` 0,837, `CORNER` 0,812, `IN` 0,801, `POST` 0,768, `SLANT` 0,717, `SCREEN` 0,680, `DİĞER` 0,000 (`n = 74`).[^gorev_c1]
- **Ön kayıtlı hipotez H-C1:** 1D-CNN'in en iyi özellik tabanlı modeli zaman testinde anlamlı biçimde geçeceği öngörülmüştü → **DESTEKLENDİ**.[^gorev_c1]

---

## 10. Genişletme Görevleri (G4–G7) Tasarım ve Durum Özeti

G4–G7 görevlerinin tamamı ön kayıtlı (`nfl/TASARIM.md`), modüler betikleri ve otomatik sentetik testleriyle uygulanmıştır. Ham yarışma CSV'leri (`data/nfl-big-data-bowl-2027/`) `.gitignore` kapsamında depoda bulunmadığından, bu 4 genişletme görevinin gerçek veri çalıştırması ham verinin bulunduğu makinede tek komutla üretilebilir:

| Görev | Betik ve Test | Ön Kayıtlı Hipotez | Gerçek Veri Durumu |
|---|---|---|---|
| **G4** (İç içe CV ayar araması) | `nfl/gorev_a_ayar.py` · `tests/nfl/test_gorev_a_ayar.py` | **H-G4:** Ayar araması sonrası da `Combine+Takip+Draft`, `Draft`'ı anlamlı geçmez (`Holm p ≥ 0,05`) | Kod, sızıntı testi ve duman testi doğrulandı; gerçek veri çalıştırması bekliyor |
| **G5** (C1 dizi modelleri & hata analizi) | `nfl/gorev_c1_genisletme.py` · `tests/nfl/test_gorev_c1_genisletme.py` | **H-G5a/b:** GRU/LSTM/TCN/Transformer veya yanal aynalamasız veri artırma 1D-CNN'i geçer; 1,0/2,0/3,5 sn pencere ve saha merkezi `IN/OUT` analizi | Kod, 5 mimari + veri artırma + hata analizi testleri doğrulandı; gerçek veri çalıştırması bekliyor |
| **G6** (C2 pas koruma baskı tahmini) | `nfl/gorev_c2.py` · `tests/nfl/test_gorev_c2.py` | **H-G6:** Erken pencere (`1,2 sn < baskı anı`) hareket modelleri PR-AUC'de tabanı (%8,2) ve bağlam LogReg'i geçer (`dropback_duration` hariç) | Kod, sızıntı filtresi ve duman testi doğrulandı; gerçek veri çalıştırması bekliyor |
| **G7** (B1 pozisyon & 2. sezon) | `nfl/gorev_b1_genisletme.py` · `tests/nfl/test_gorev_b1_genisletme.py` | **H-G7a/b:** OL/DB/WR/DL pozisyon bazında (bootstrap GA + Holm) ve 2023 sınıfı `2024 → 2025` geçişinde katkı artar; B1 sonuçları değişmez | `sezon.py` geriye dönük uyumlu genişletildi, B1 regresyon testi yazıldı; gerçek veri çalıştırması bekliyor |

---

## 11. Tartışma

1. **Draft sırası neden baskın?** Draft sırası, 32 NFL kulübünün kolej maç kayıtları, sağlık taramaları, röportajlar ve Combine verilerini birleştirerek oluşturduğu konsensüs bilgisini ve aynı zamanda kulübün oyuncuya vereceği forma şansını (yatırım etkisini) birlikte taşır. Bu nedenle ham Combine ölçümleri tek başına orta düzeyde öngörü sağlasa da (`AUC = 0,745`), draft sırasının ötesinde yeni sinyal eklemekte zorlanmaktadır.
2. **Örneklem büyüklüğü ve model karmaşıklığı:** 510 oyunculuk tablo probleminde (Görev A ve A2) düzenlileştirilmiş doğrusal modeller (`LogReg`, `Ridge`) daha karmaşık ağaç/sinir ağı modellerini yakalamış veya geçmiştir. Buna karşılık 52.930 oyunluk C1 rota tanıma görevinde 1D-CNN, el ile çıkarılmış özelliklerden anlamlı biçimde daha yüksek performans vermiştir (`+0,039` makro-F1, `p = 1,1×10⁻⁷⁰`).
3. **Bilimsel raporlama disiplini:** B1'de görülen `+0,028` AUC artışı (`p = 0,076`), anlamlı olmayan sonuçların "etki yok" şeklinde abartılmaması gerektiğini gösteren önemli bir örnektir; G7 bu soruyu pozisyon bazında ve ikinci sezon verisiyle derinleştirmek için tasarlanmıştır.

---

## 12. Sınırlar

- **Örneklem boyutu:** Oyuncu düzeyindeki görevlerde örneklem küçüktür (`n = 510`; ileri tahminde `n = 160` eğitim oyuncusu; B1'de `n = 337`). Güven aralıkları bu sınıra göre yorumlanmalıdır.
- **Zaman penceresi:** 2025 draft sınıfı için kariyer hedefi yalnızca çaylak sezonunu yansıtır; 2024 ve 2025 sınıflarına ait 3 sezonluk gelecek tahminleri ancak 2026 ve 2027 sezonları tamamlandığında doğrulanabilir.
- **Kariyer toplamları ve `player_play` kapsamı:** `player_career_successes.csv` sezonlara bölünmemiştir; B1 hedefinin hesaplandığı `player_play.csv` ise hücum snaplerinin yaklaşık %79'unu, savunma snaplerinin %100'ünü kapsar (`Pearson r = 0,96`).[^yapilanlar]
- **Tek oyunculu takip verisi:** Maç sensör verisinde yalnızca bu 510 oyuncu vardır; savunmacı (pass rusher / cornerback) ve top konumu bulunmaz. Bu nedenle C1'de iç/dış yönü saha merkezine göre yaklaşık belirlenmektedir ve C2'de rakip savunmacı görünmez.
- **Görev A ön kaydı:** Görev A keşifsel ilk aşama olarak yapılmış, ön kayıt disiplini A2, B1, C1 ve G4–G7 görevlerinde `nfl/TASARIM.md` ile sistematik hâle getirilmiştir.

---

## 13. Yazılım Mimarisi, Uygulama Entegrasyonu ve Testler

- **Otomatik test paketi (G1):** `tests/nfl/` altında sentetik veri fixture'ı (`conftest.py`) ile ham veri gerektirmeden çalışan, sızıntı kontrollerini doğrulayan ve `nfl/ciktilar/` klasörüne asla yazmayan testler CI'da (`.github/workflows/pull-request.yml`, Python 3.11, `ruff` + `pytest`) otomatik çalışır.
- **Tek komutla yeniden üretim (G2):** `python -m nfl.hepsi` (ve hızlı duman modu `--quick`) tüm analiz hattını sırayla çalıştırır ve süre/başarı özetini `calisma_ozeti.json` dosyasına kaydeder.
- **Streamlit "Tahmin" sekmesi (G3):** `app/analytics.py`, `app/ui.py`, `app/assistant.py` ve `nfl/manifest.py` ile önceden üretilmiş OOF, 3 sezonluk gelecek tahmini ve 2026 sezonu tahmin CSV'leri SHA-256 manifest doğrulamasıyla salt okunur biçimde uygulamada ve sohbet aracında sunulur; uygulama içinde model eğitilmez ve demo modunda kapalıdır.

---

## 14. Kaynakça

1. **Demšar, J. (2006).** Statistical comparisons of classifiers over multiple data sets. *Journal of Machine Learning Research*, 7, 1–30.
2. **Efron, B., & Tibshirani, R. J. (1993).** *An Introduction to the Bootstrap*. Chapman & Hall/CRC, New York.
3. **Holm, S. (1979).** A simple sequentially rejective multiple test procedure. *Scandinavian Journal of Statistics*, 6(2), 65–70.
4. **Kiranyaz, S., Avci, O., Abdeljaber, O., Ince, T., Gabbouj, M., & Inman, D. J. (2021).** 1D convolutional neural networks and applications: A survey. *Mechanical Systems and Signal Processing*, 151, 107398.
5. **McNemar, Q. (1947).** Note on the sampling error of the difference between correlated proportions or percentages. *Psychometrika*, 12(2), 153–157.
6. **Nadeau, C., & Bengio, Y. (2003).** Inference for the generalization error. *Machine Learning*, 52(3), 239–281.

---

## 15. Ekler: Ön Kayıt ve Hipotez–Sonuç Karşılaştırması (`nfl/TASARIM.md`)

| Hipotez | Ön Kayıtlı Öngörü | Ana Ölçüt ve Test | Gerçekleşen Sonuç | Karar |
|---|---|---|---|---|
| **H-A2** | Combine/Takip, Draft'ın R²'sini anlamlı artırmaz (`Holm p ≥ 0,05`) | 5×5 CV R², düzeltilmiş t + Holm | Draft Ridge `0,541` vs en yakın birleşik RF `0,533` (`Holm p = 1,0`)[^gorev_a2] | **Desteklendi** |
| **H-B1** | Çaylak sezonu Draft'a göre AUC'yi anlamlı artırır (`Holm p < 0,05`) | 5×5 CV AUC, düzeltilmiş t + Holm | `0,883 → 0,911` (`+0,028`, `p = 0,076`, `Holm p = 1,0`)[^gorev_b1] | **Desteklenmedi** (yön pozitif, anlamsız) |
| **H-C1** | 1D-CNN en iyi özellik tabanlı modeli geçer (`McNemar p < 0,05`) | 2025 zaman testi makro-F1, McNemar | 1D-CNN `0,728` vs MLP `0,697` (`p = 1,1×10⁻⁷⁰`)[^gorev_c1] | **Desteklendi** |
| **H-G4** | İç içe CV ayar araması sonrası da `Combine+Takip+Draft`, `Draft`'ı anlamlı geçmez | 5×5 dış / 3-katlı iç CV AUC, Holm | `gorev_a_ayar.py` uygulandı; gerçek veri çalıştırması bekliyor | Beklemede |
| **H-G5a/b** | Alternatif dizi mimarisi veya veri artırma 1D-CNN'i geçer | 2025 makro-F1, McNemar | `gorev_c1_genisletme.py` uygulandı; gerçek veri çalıştırması bekliyor | Beklemede |
| **H-G6** | Erken pencere (`< baskı anı`) hareket modelleri PR-AUC'de bağlamı geçer | Gruplu CV + 2025 PR-AUC, Holm + bootstrap | `gorev_c2.py` uygulandı; gerçek veri çalıştırması bekliyor | Beklemede |
| **H-G7a/b** | Pozisyon bazında ve `2024 → 2025` geçişinde sezon katkısı belirginleşir | 5×5 CV AUC, bootstrap GA + Holm | `gorev_b1_genisletme.py` uygulandı; gerçek veri çalıştırması bekliyor | Beklemede |

---

### Kaynak Dipnotları

[^yapilanlar]: `nfl/YAPILANLAR.md` (veri bütünlük denetimi, yazılım mimarisi ve ortam dökümü).
[^gorev_a]: `nfl/ciktilar/gorev_a/RAPOR.md` ve `nfl/ciktilar/gorev_a/y_starter/{ozet,test_draft_referans,sinif_disarida,permutasyon_onemi}.csv`.
[^ileri]: `nfl/ciktilar/ileri_tahmin/RAPOR.md` ve `nfl/ciktilar/ileri_tahmin/gelecek_tahminleri.csv`.
[^gorev_a2]: `nfl/ciktilar/gorev_a2/RAPOR.md` ve `nfl/ciktilar/gorev_a2/{ozet,test_draft_referans}.csv`.
[^gorev_b1]: `nfl/ciktilar/gorev_b1/RAPOR.md` ve `nfl/ciktilar/gorev_b1/{ozet,test_draft_referans,zaman_testi,tahmin_2026}.csv`.
[^gorev_c1]: `nfl/ciktilar/gorev_c1/RAPOR.md` ve `nfl/ciktilar/gorev_c1/{ozet,test_cnn_karsilastirma,zaman_testi,sinif_bazinda_f1}.csv`.
