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

## G5: C1 genişletme — dizi modelleri karşılaştırması ve hata analizi — Ön kayıt (4 Aralık 2026)

- **Soru:** Rota tanımada (C1) 1D-CNN dışında farklı dizi derin öğrenme mimarileri (`GRU`, `LSTM`,
  `TCN-ResNet`, `Transformer`) ve eğitim içi veri artırma (gürültü + ±%10 zaman ölçekleme)
  makro-F1'i anlamlı biçimde artırır mı; rota sahada kaç saniyede tanınabilir ve hatalar hangi
  durumlarda yoğunlaşır?
- **Birim:** oyuncu-oyun (`gorev_c1.build_sequences` çıktısı, snap'ten itibaren 3,5 sn / 35 kare).
- **DİĞER sınıfı kararı (ön kayıt):** C1'de 300'den az örneği olan nadir rotalar `DİĞER` altında
  toplanmıştı (2025'te 74 örnek, F1 = 0,00). Bu genişletmede `DİĞER` sınıfı ana karşılaştırmadan
  **çıkarılır** (yalnızca en az 300 örneği olan tanımlı rotalar kullanılır); çünkü heterojen bir
  nadir sınıf makro-F1'i yapay olarak düşürmekte ve gerçek rota ayrımlarını maskelemektedir.
- **Karşılaştırılacak modeller** (`RouteCNN` ile aynı eğitim döngüsü, `AdamW`, erken durdurma):
  1. `1D-CNN` (C1 referans modeli),
  2. `GRU` (2 katmanlı, 64 gizli birim, maskeli son geçerli zaman adımı),
  3. `LSTM` (2 katmanlı, 64 gizli birim, maskeli son geçerli zaman adımı),
  4. `TCN-ResNet` (genişletilmiş artık 1D evrişim blokları, `dilation ∈ {1, 2, 4}`),
  5. `Transformer` (2 katmanlı, 4 başlıklı, sinüzoidal konum kodlamalı encoder),
  6. `1D-CNN + Artırma` (yalnız eğitimde Gauss gürültüsü `σ = 0.03` + `±%10` zaman ölçekleme;
     yanal aynalama **kesinlikle yapılmaz**, çünkü iç/dış yön anlamını bozar).
- **Doğrulama:** (1) oyuncuya göre gruplu 5-katlı (`GroupKFold`, tüm modeller aynı bölmelerde);
  (2) **2025 zaman testi** (2023–2024 eğitim → 2025 test). Kanal ölçeklemesi yalnız eğitim
  verisinde öğrenilir.
- **Ana ölçüt:** makro-F1. Ek: doğruluk, sınıf bazında F1.
- **İstatistiksel testler:** gruplu CV'de `1D-CNN` referansına karşı Nadeau-Bengio düzeltilmiş
  t-testi + Holm; 2025 zaman testinde en iyi model ile `1D-CNN` arasında **McNemar testi**.
- **Hipotez H-G5a:** Alternatif dizi mimarilerinden (`GRU`, `LSTM`, `TCN-ResNet`, `Transformer`)
  en az biri 2025 zaman testinde `1D-CNN`'den anlamlı biçimde daha yüksek makro-F1 verir
  (McNemar p < 0,05).
- **Hipotez H-G5b:** Yanal aynalama olmadan uygulanan veri artırma (gürültü + ±%10 zaman ölçekleme),
  `1D-CNN`'in 2025 zaman testi makro-F1'ini artırır.
- **Girdi uzunluğu analizi:** 1,0 sn (10 kare), 2,0 sn (20 kare) ve 3,5 sn (35 kare) pencereleriyle
  `1D-CNN` 2025 zaman testi makro-F1'i.
- **Hata analizi:** 2025 zaman testinde en iyi model için (a) en çok karışan 3 sınıf çiftinin yanlış
  sınıflanan yol grafikleri, (b) `lined_up_position` (`WR` / `SLOT_WR` / `TE`) bazında F1,
  (c) oyuncunun başlangıç `y`'sinin saha merkezine (`26,65 yd`) yakınlığına göre (`≤ 5 yd` vs
  `> 5 yd`) genel F1 ve `IN`/`OUT` karışma oranı.
