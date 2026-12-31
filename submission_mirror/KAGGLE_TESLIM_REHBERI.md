# NFL Big Data Bowl 2027 — Kaggle Teslim Rehberi (`submission_mirror`)

**Son Teslim Tarihi:** 6 Ocak 2027, 23:59 UTC *(Türkiye saatiyle **7 Ocak 2027, 02:59**)*  
**Yarışma Sayfası:** https://www.kaggle.com/competitions/nfl-big-data-bowl-2027

---

## 1. Kategori (Track) Seçimi

- **Undergraduate / Graduate Track:** Takımdaki **herkes** aktif üniversite (lisans veya yüksek lisans) öğrencisiyse bunu seçin *(finalist olunursa öğrenci belgesi istenir)*.
- **Open Track:** Takımda öğrenci olmayan kişi varsa bunu seçin.
- Takım en fazla **5 kişi** olabilir; teslimden önce Kaggle'da ekip arkadaşlarınızı **Team** sekmesinden ekleyin.

---

## 2. Adım 1 — Public Kaggle Notebook Oluşturma (Zorunlu)

1. Kaggle'da yarışma sayfasına girip **Code → New Notebook** açın.
2. Üst menüden **File → Import Notebook** diyerek `submission_mirror/mirror_phase_validation.ipynb` dosyasını yükleyin.
3. Sağ paneldeki **Input** bölümünden **Add Input → Competitions → NFL Big Data Bowl 2027** veri setini bağlayın *(ekstra harici veri gerekmez, internet kapalı kalabilir, CPU yeterlidir)*.
4. Sağ üstten **Save Version → Save & Run All (Commit)** tıklayın *(yaklaşık 2–3 dakika sürer; 0 hata ile tamamlanmalı)*.
5. Çalışma bittiğinde Notebook ayarlarından görünürlüğü **Public** yapın ve Notebook bağlantısını kopyalayın.

---

## 3. Adım 2 — Kaggle Writeup Oluşturma ve Görsel Yükleme

1. Yarışma sayfasında **Submit / Writeups → New Writeup** açın.
2. Aşağıdaki başlık ve alt başlığı kullanın:
   - **Title:** `The Fastest Part Is the Exit`
   - **Subtitle:** `Phase-Aware Validation of Offensive Line Combine Tracking Across Drills, Movements, and Rookie Pass Protection`
3. `submission_mirror/writeup_en.md` dosyasının içeriğini Writeup editörüne yapıştırın.
4. Markdown içindeki `figures/...` yerel görsel yollarını Kaggle'ın görsel yükleme / **Media Gallery** aracıyla şu sırayla değiştirin (**5 görsel + 2 tablo = 7/9**, limit `< 10`):
   - **Figure 1 (Hareketli GIF):** `submission_mirror/figures/mirror_phase_animation_en.gif`
   - **Figure 2:** `submission_mirror/figures/mirror_phase_story.png`
   - **Figure 3:** `submission_mirror/figures/mirror_ranking_shift.png`
   - **Figure 4:** `submission_mirror/figures/mirror_model_comparison.png`
   - **Figure 5:** `submission_mirror/figures/movement_bridge_results.png`
5. **Attach Notebook** bölümünden 2. adımda **Public** yaptığınız Kaggle Notebook'u bağlayın.
6. *(İsteğe bağlı)* Etkileşimli oyuncu inceleyicisi `submission_mirror/mirror_explorer.html` dosyasını ek dosya / bağlantı olarak ekleyebilirsiniz.

---

## 4. Göndermeden Önce Son Kontrol Listesi

- [ ] Track doğru seçildi mi? (**Undergraduate/Graduate** veya **Open**)
- [ ] Takım arkadaşları Kaggle **Team** sekmesinde eklendi mi?
- [ ] Kaggle Notebook **Save & Run All** ile **0 hata** vererek tamamlandı ve **Public** yapıldı mı?
- [ ] Writeup kelime sayısı **2.000'in altında** mı? *(Mevcut `writeup_en.md` her sayaçta güvenli sınırın altındadır.)*
- [ ] Görsel + tablo sayısı **10'dan az** mı? *(4 PNG + 2 tablo = 6; GIF eklenirse 7.)*
- [ ] Writeup'taki 4 görselin tamamı Kaggle önizlemesinde net ve kırık link olmadan görünüyor mu?
- [ ] **Submit** butonuna basıldı ve teslim onayı alındı mı?
