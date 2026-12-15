# Ön kayıt: A2, B1 ve C1 görevlerinin tasarımı

Bu dosya **sonuçlar görülmeden önce** yazıldı (27 Kasım 2026). Hipotezler, hedefler, ölçütler
ve model seçme kuralı burada sabitlenir; sonuçlar ayrı raporlarda bu dosyayla karşılaştırılır.
Sonradan yapılan her değişiklik bu dosyanın sonuna tarihiyle eklenir.

## Ortak kurallar

- Yalnızca NFL Big Data Bowl 2027 yarışma verisi kullanılır.
- Ön işleme (doldurma, ölçekleme) yalnızca eğitim verisinde öğrenilir.
- Model ayarları sabittir; ayar araması yapılmaz.
- Model karşılaştırması: Friedman testi (ikiden fazla model), Nadeau-Bengio düzeltilmiş t-testi +
  Holm düzeltmesi (referansa karşı), eşli bootstrap güven aralığı.

---

## A2: Sezon başına snap sayısı (sayı tahmini / regresyon)

- **Soru:** Draft öncesi bilgilerle oyuncunun NFL'de sezon başına kaç snap oynayacağı tahmin edilebilir mi?
- **Birim:** oyuncu (510).
- **Hedef:** `(career_offensive_snaps + career_defensive_snaps) / oynanabilir sezon`.
- **Girdiler:** Görev A ile aynı 4 bilgi seti (Draft, Combine, Combine+Takip, Combine+Takip+Draft).
- **Modeller:** Ortalama (referans taban), Ridge, kNN, SVR, Rastgele Orman, Gradient Boosting, MLP.
- **Doğrulama:** 5-katlı × 5 tekrar; tabaka = draft yılı × hedefin çeyreği.
- **Ana ölçüt:** R² (katman ortalaması). Ek: MAE, Spearman sıra korelasyonu.
- **Referans:** R²'si en yüksek Draft modeli.
- **Hipotez H-A2:** Görev A ile tutarlı olarak, Combine/Takip bilgisi Draft modelinin R²'sini anlamlı
  biçimde artırmaz (Holm p ≥ 0.05).

## B1: Çaylak sezonundan sonraki sezonu tahmin

- **Soru:** Oyuncunun çaylak sezonundaki maç verisi, draft sırasının ötesinde, bir sonraki sezonda
  ne kadar oynayacağını tahmin etmeye yardım eder mi?
- **Birim:** oyuncu; 2023 sınıfı (çaylak 2023 → hedef 2024) ve 2024 sınıfı (çaylak 2024 → hedef 2025).
  Çaylak sezonunda hiç oynamayan oyuncular da dahildir (özellikleri 0).
- **Hedef (ana):** sonraki normal sezonda, `player_play` kayıtlarındaki snap sayısının kendi draft
  sınıfı ve pozisyon grubu içinde **ilk %25**'te olması (ve > 0). Kariyer toplamları sezonlara
  bölünmediği için hedef oyun kayıtlarından hesaplanır. Not: `player_play` hücum snaplerinin kariyer
  toplamının yaklaşık %79'unu, savunmanın %100'ünü kapsar (kontrol edildi).
- **Hedef (ek):** sonraki sezonun snap sayısı (log ölçeğinde regresyon).
- **Girdiler:**
  - Draft: Görev A'nın draft özellikleri.
  - Çaylak sezonu: snap, maç, maç başına snap, hücum/savunma payı, hedeflenme, yakalama yardı,
    baskı yeme oranı, sack, tackle ve maç hareket kaydından oyun başına en yüksek hız/ivme ortalaması.
  - Birleşik: Draft + Çaylak sezonu (+ Combine).
- **Modeller:** LogReg, Rastgele Orman, Gradient Boosting, SVM, kNN, MLP.
- **Doğrulama:** (1) 5-katlı × 5 tekrar; (2) **zaman testi:** 2023 sınıfıyla eğit, 2024 sınıfında test et.
- **Ana ölçüt:** ROC-AUC.
- **Referans:** en iyi Draft modeli.
- **Hipotez H-B1:** Çaylak sezonu bilgisi Draft modeline göre AUC'yi anlamlı biçimde artırır (Holm p < 0.05).
- **Gelecek tahmini:** seçilen model 2025 sınıfına uygulanır (çaylak 2025 → 2026, henüz bilinmiyor).

## C1: Rota tanıma (oyun bazında, CNN)

- **Soru:** Bir oyuncunun maç hareket kaydından koştuğu rota tanınabilir mi; CNN, el ile çıkarılan
  özelliklerle çalışan modellerden daha mı iyi?
- **Birim:** oyuncu-oyun; `route_ran` etiketi ve hareket kaydı olan kayıtlar (~53 bin).
- **Girdi:** topun oyuna girdiği an (`ball_snap`) ile sonraki 3,5 saniye (35 kare). Konum başlangıca
  göre kaydırılır; oyun yönü sağa çevrilir. Saha merkezine göre yan taraf aynalanır (sağ/sol yerine
  iç/dış). Not: hareket kayıtlarında top konumu olmadığı için iç/dış ayrımı saha merkezine göre
  **yaklaşık** yapılır.
- **Sınıflar:** en az 300 örneği olan rota türleri; diğerleri "DİĞER".
- **Modeller:** En sık sınıf (taban), LogReg, kNN, Rastgele Orman, Gradient Boosting, MLP
  (el ile çıkarılan özellikler), **1D-CNN** (ham dizi).
- **Doğrulama:** (1) oyuncuya göre gruplu 5-katlı (aynı oyuncu hem eğitimde hem testte olmaz);
  (2) **zaman testi:** 2023–2024 ile eğit, 2025'te test et.
- **Ana ölçüt:** makro-F1 (tüm sınıflara eşit ağırlık). Ek: doğruluk, sınıf bazında F1, karışıklık matrisi.
- **Hipotez H-C1:** 1D-CNN, en iyi özellik tabanlı modelden daha yüksek makro-F1 verir
  (zaman testinde McNemar testi p < 0.05).

---

## G7: B1 genişletme — pozisyon bazında ve ikinci sezon analizi — Ön kayıt (15 Aralık 2026)

- **Soru:** B1'de çaylak sezonunun tüm oyuncular üzerindeki katkısı küçük ve istatistiksel olarak
  anlamsız çıkmıştı (+0,028 AUC, p = 0,076). Bu katkı (a) belirli pozisyon gruplarında ve
  pozisyona özgü çaylak özellikleriyle, veya (b) ikinci sezondan üçüncü sezona geçişte
  (`2024 → 2025`, 2023 draft sınıfı) daha belirgin hâle geliyor mu?
- **Birim:**
  - Pozisyon bazında analiz: 2023 ve 2024 draft sınıfları (`OL`, `DB`, `WR`, `DL`; en az ~15
    pozitif örneğe sahip pozisyon grupları ayrı değerlendirilir).
  - İkinci sezon analizi: 2023 draft sınıfı (`2024 → 2025`), aynı sınıfın çaylak (`2023 → 2024`)
    sonucuyla karşılaştırılır.
- **Hedef:** B1 ile aynı — hedef normal sezonda `player_play` snap sayısının kendi draft sınıfı
  ve pozisyon grubu içinde ilk %25'te olması (ve > 0).
- **Pozisyona özgü ek çaylak özellikleri (`sezon.py` genişletmesi; mevcut B1 sütunları değişmez):**
  - `OL`: baskı yeme oranı (`pressure_rate`) ve `peak_pressure_probability_allowed` ortalaması (`peak_pressure_prob_mean`).
  - `WR` / `TE`: `separation_at_pass_forward` ortalaması (`separation_mean`) ve rota başına hedeflenme (`targets_per_route`).
  - `DL`: `player_get_off` ortalaması (`get_off_mean`) ve `time_to_pressure` ortalaması (`time_to_pressure_mean`).
- **Doğrulama ve metrikler:** Tekrarlı tabakalı 5-katlı × 5 tekrar CV; ana ölçüt ROC-AUC.
  Küçük pozisyon örneklemleri nedeniyle her pozisyon grubu için eşli bootstrap %95 güven aralığı
  raporlanır; çoklu karşılaştırma düzeltmesi pozisyonlar arasında Holm yöntemiyle yapılır.
- **Hipotez H-G7a (Pozisyon):** Pozisyon bazında ve pozisyona özgü özelliklerle `Draft+Çaylak`
  modeli, en az bir pozisyon grubunda (`OL`, `DB`, `WR`, `DL`) `Draft` modelini anlamlı biçimde
  geçer (pozisyonlar arası Holm p < 0,05).
- **Hipotez H-G7b (İkinci sezon):** 2023 sınıfında ikinci sezon verisiyle üçüncü sezonu tahmin
  etmek (`2024 → 2025`), çaylak verisiyle ikinci sezonu tahmin etmeye (`2023 → 2024`) kıyasla
  `Draft` üzerine daha büyük AUC artışı sağlar (bilgi zamanla artar).
