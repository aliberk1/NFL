"""Player development tracking, strengths/weaknesses diagnosis, drill prescriptions, and What-If simulation."""
from __future__ import annotations

import csv
import io
import json
import math
from typing import Any

from app import player_view

DEVELOPMENT_PACKAGE = "nfl/ciktilar/gelisim"
DEVELOPMENT_DISCLAIMER = (
    "Yüzdelikler ve sezonluk gelişim eğrileri yalnızca veri setindeki gözlenen NFL kayıtlarına dayanır. "
    "Antrenman reçeteleri ve 'What-If' hazırlık skoru simülasyonu ise pozisyon grubu modelinin "
    "duyarlılık tahminidir; garanti edilen performans artışı değildir."
)

POSITION_GROUP_MAP = {
    "C": "OL", "G": "OL", "T": "OL",
    "DE": "DL", "DT": "DL", "NT": "DL",
    "OLB": "LB", "ILB": "LB", "MLB": "LB",
    "CB": "DB", "FS": "DB", "SS": "DB", "DB": "DB",
    "WR": "WR", "TE": "TE",
    "RB": "OTHER", "FB": "OTHER",
}

DIMENSIONS_BY_GROUP = {
    "OL": [
        "pressure_allowed_rate", "peak_pressure_prob_mean", "quick_pressure_rate",
        "time_to_pressure_allowed_mean", "sack_allowed_rate", "epa_per_play",
        "trk_peak_s", "ten_yd_split", "short_shuttle", "three_cone", "bench_reps",
    ],
    "DL": [
        "sacks_per_game", "player_get_off_mean", "time_to_pressure_mean",
        "tackles_per_game", "tfl_per_game", "trk_peak_s", "trk_peak_a",
        "ten_yd_split", "forty", "three_cone", "vertical", "broad_jump", "bench_reps",
    ],
    "LB": [
        "tackles_per_game", "tfl_per_game", "sacks_per_game",
        "player_get_off_mean", "time_to_pressure_mean", "trk_peak_s", "trk_peak_a",
        "ten_yd_split", "forty", "three_cone", "short_shuttle", "vertical", "broad_jump",
    ],
    "DB": [
        "tackles_per_game", "tfl_per_game", "assists_per_game",
        "forced_fumbles_per_game", "trk_peak_s", "trk_top_s",
        "forty", "ten_yd_split", "three_cone", "short_shuttle", "vertical", "broad_jump",
    ],
    "WR": [
        "separation_mean", "targets_per_route", "rec_yards_per_game",
        "yac_mean", "yac_over_expected_mean", "epa_per_play", "trk_peak_s",
        "forty", "ten_yd_split", "three_cone", "short_shuttle", "vertical", "broad_jump",
    ],
    "TE": [
        "separation_mean", "targets_per_route", "rec_yards_per_game",
        "yac_mean", "yac_over_expected_mean", "epa_per_play", "trk_peak_s",
        "forty", "ten_yd_split", "three_cone", "short_shuttle", "vertical", "bench_reps",
    ],
    "OTHER": [
        "rush_yards_per_game", "rec_yards_per_game", "yac_mean",
        "epa_per_play", "trk_peak_s", "forty", "ten_yd_split",
        "three_cone", "short_shuttle", "vertical", "broad_jump",
    ],
}

DRILL_CATALOG: dict[str, dict[str, Any]] = {
    "pressure_allowed_rate": {
        "label": "Baskı Verme Oranı",
        "unit": "%",
        "scale": 100.0,
        "category": "Saha İçi",
        "higher_is_better": False,
        "focus_area": "Pas Koruma Baskı Direnci",
        "why_it_matters": "Pas koruma snaplerinde verilen baskı oranının düşmesi doğrudan oyun kurucu güvenliğini ve ilk 11 kalıcılığını belirler.",
        "drills": [
            "Pass-Pro Mirror Yanal Faz Drili (çıkış sprinti değil ilk 1,5 sn yanal ayna takibi ve yön değişimi)",
            "Kick-Slide & Post-Foot Denge Drili (iç/dış koridor kapanışında ağırlık merkezini koruma)",
            "Punch-Timing ve Bağımsız El Kullanımı (Independent Hands) Drili",
        ],
    },
    "peak_pressure_prob_mean": {
        "label": "Zirve Baskı Olasılığı",
        "unit": "%",
        "scale": 100.0,
        "category": "Saha İçi",
        "higher_is_better": False,
        "focus_area": "Erken Baskı ve Cep Çökme Kontrolü",
        "why_it_matters": "Sürekli NGS baskı olasılığı bire bir ikili baskıya göre daha yüksek maç tutarlılığı taşır ve pas seti kalitesini yansıtır.",
        "drills": [
            "İlk 1,2 sn Snap-to-Set Hızlı Kurulum Drili (pas seti derinliğini erken yakalama)",
            "Bull-Rush Çapa (Anchor & Core) İzometrik Direnç Çalışması",
            "Stunt / Blitz Geçiş İletişim ve Devir Drili",
        ],
    },
    "quick_pressure_rate": {
        "label": "Hızlı Baskı Verme Oranı",
        "unit": "%",
        "scale": 100.0,
        "category": "Saha İçi",
        "higher_is_better": False,
        "focus_area": "Erken Baskı Önleme",
        "why_it_matters": "Snap sonrası ilk saniyelerde gelen hızlı baskı oyun kurucunun okuma süresini tamamen öldürür.",
        "drills": [
            "İlk 1,2 sn Snap-to-Set Patlayıcı Pas Seti Drili",
            "İç Koridor (A/B Gap) Kısa Adım Yanal Kapanma Tekrarları",
            "El Yerleştirme ve Göğüs Hizası Kilitleme (Strike-to-Lock) Drili",
        ],
    },
    "time_to_pressure_allowed_mean": {
        "label": "Baskıya Kadar Dayanma Süresi",
        "unit": "sn",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Pas Koruma Dayanma Süresi",
        "why_it_matters": "Savunmacıyı yarım saniye daha uzun tutmak uzun rotaların açılmasını sağlar.",
        "drills": [
            "İkinci Temas (Re-Fit & Reset Hands) Pas Seti Drili",
            "Derin Cep Köşesi (Corner Ride & Depth) Toparlanma Koşusu",
            "Core & Kalça Çapa Dayanıklılık Setleri",
        ],
    },
    "sack_allowed_rate": {
        "label": "Sack Verme Oranı",
        "unit": "%",
        "scale": 100.0,
        "category": "Saha İçi",
        "higher_is_better": False,
        "focus_area": "Cep Koruma Bitiriciliği",
        "why_it_matters": "Sack ile sonuçlanan pozisyonlar seriyi bozar ve teknik ekibin güvenini hızla düşürür.",
        "drills": [
            "Kenar İtiş Yönlendirme (Wash-Past-the-Pocket) Drili",
            "Hızlı Karşı-Hamle Kurtarma (Counter-Recovery) Çalışması",
            "1v1 Kısıtlı Koridor Pas Koruma Tekrarları",
        ],
    },
    "player_get_off_mean": {
        "label": "İlk Adım Çıkışı (Get-Off)",
        "unit": "sn",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": False,
        "focus_area": "İlk Adım Patlayıcılığı (Snap Get-Off)",
        "why_it_matters": "Snap anında hücum hattından önce momentum kazanmak pass-rush kazanım oranının temelidir.",
        "drills": [
            "Görsel Top-Hareketi Reaksiyon Çıkışları (Ball-Snap Reaction Starts)",
            "5–10 Yard Dirençli Kızak / Bant Patlayıcı Çıkışları",
            "Alt Vücut Pliometrik Broad-Jump → İlk 3 Adım Sprint Geçişi",
        ],
    },
    "time_to_pressure_mean": {
        "label": "Baskı Üretme Süresi",
        "unit": "sn",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": False,
        "focus_area": "Pass-Rush Hızı ve Bitiricilik",
        "why_it_matters": "Baskıyı ne kadar çabuk üretirsen oyun kurucunun pas kararını o kadar erken bozarsın.",
        "drills": [
            "Çember Bükülme (Hoop Edge-Bend & Ankle Flexion) Drili",
            "İki Hamleli El Kombinasyonları (Cross-Chop / Rip-to-Counter)",
            "1v1 Koridor Kısıtlı Pass-Rush Tekrarları",
        ],
    },
    "sacks_per_game": {
        "label": "Maç Başına Sack",
        "unit": "sack/maç",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Pass-Rush Bitiriciliği",
        "why_it_matters": "Baskıyı sack ile bitirmek savunmada yüksek etkili oyun üretiminin ana göstergesidir.",
        "drills": [
            "Çember Bükülme (Hoop Edge-Bend) + Oyun Kurucu Kapanış Drili",
            "El Teması Kırma (Swipe / Long-Arm) Kombinasyonları",
            "Denge Kaybetmeden Dar Açı Dönüş (Tight-Corner Finish) Çalışması",
        ],
    },
    "tackles_per_game": {
        "label": "Maç Başına Tackle",
        "unit": "tackle/maç",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Koşu Savunması ve Tackle Etkinliği",
        "why_it_matters": "Güvenilir tackle üretimi savunma oyuncularının üç hak boyunca sahada kalmasını sağlar.",
        "drills": [
            "Bloktan Kurtulma (Block-Shedding & Shock-and-Shed) Drili",
            "Yakın Alan Kusursuz Form-Tackle & Leverage Drili",
            "Takip Açısı (Pursuit Angle) Reaksiyon Koşuları",
        ],
    },
    "tfl_per_game": {
        "label": "Maç Başına Geride Durdurma (TFL)",
        "unit": "TFL/maç",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Çizgi Arkası Bozmaya Yönelik Savunma",
        "why_it_matters": "Oyun kurgusu bozulmadan çizgi gerisinde durdurma yapmak yüksek savunma agresifliğini gösterir.",
        "drills": [
            "Gap Penetrasyon (Shoot-the-Gap) ve Alçak Pad Seviyesi Drili",
            "Hücum Blokçusunu Okuyup Tek Hamlede Geçiş (Read-and-React) Drili",
            "Kısa Mesafe Patlayıcı Yön Değiştirme & Bitiriş",
        ],
    },
    "assists_per_game": {
        "label": "Maç Başına Asist Tackle",
        "unit": "asist/maç",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Takip ve Yardımlaşma Savunması",
        "why_it_matters": "Topa toplu halde yaklaşma (gang tackling) koşu oyunlarında ekstra yardları keser.",
        "drills": [
            "Arka Alan Takip Açısı (Backside Pursuit) Drili",
            "İkinci Dalga Destek & İçten Dışa (Inside-Out) Kapanış",
            "Yüksek Tempolu Pozisyon Okuma Reaksiyon Setleri",
        ],
    },
    "forced_fumbles_per_game": {
        "label": "Maç Başına Zorlanan Fumble",
        "unit": "FF/maç",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Top Çalma ve Etki Yaratma",
        "why_it_matters": "Top kaybı üreten savunmacılar maç sonucuna doğrudan etki eder.",
        "drills": [
            "Tackle Sırasında Topa Vuruş (Peanut-Punch) Tekniği",
            "Güvenli Tutuş + İkinci Adam Strip (Strip-and-Wrap) Drili",
            "Oyun Kurucu Koluna Hedefli Pass-Rush Bitiriş Drili",
        ],
    },
    "separation_mean": {
        "label": "Pas Anında Ayrılma (Separation)",
        "unit": "yard",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Rota Kırılma Ayrılması",
        "why_it_matters": "Pas atıldığı anda savunmacıdan açık kalabilmek hedeflenme oranını ve yakalama şansını artırır.",
        "drills": [
            "Kırılma Noktası Deselerasyon (Top-of-Route Sink-and-Break) Drili",
            "Press-Coverage El Kurtarma ve Çizgi Çıkışı (Release Package)",
            "İlk 2,0 sn Gövde/Baş Aldatması (Stem-Leverage & Head-Fake) Çalışması",
        ],
    },
    "targets_per_route": {
        "label": "Rota Başına Hedeflenme",
        "unit": "%",
        "scale": 100.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Rota İçi Güvenilirlik ve Boş Alan Bulma",
        "why_it_matters": "Yüksek hedeflenme oranı oyun kurucunun o oyuncuya ne kadar güvendiğini ve ayrışma ürettiğini gösterir.",
        "drills": [
            "Boşluk Okuma (Zone-Void Sit-and-Find) Rota Çalışması",
            "Temas Altında Yakalama (Contested-Catch & Late-Hands) Drili",
            "Oyun Kurucu Zamanlama (Timing-Tree) Tekrarları",
        ],
    },
    "rec_yards_per_game": {
        "label": "Maç Başına Pas Yakalama Yardı",
        "unit": "yard/maç",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Pas Hücumu Üretimi",
        "why_it_matters": "İstikrarlı yard üretimi hücumdaki rol payının büyümesini sağlar.",
        "drills": [
            "Derin ve Orta Rota Çeşitliliği (Route-Tree Stacking) Drili",
            "Yan Çizgi Farkındalığı ve Ayak Kontrolü Çalışması",
            "Oyun Kurucu ile Bakışsız Zamanlama Tekrarları",
        ],
    },
    "yac_mean": {
        "label": "Yakalama Sonrası Yard (YAC)",
        "unit": "yard",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Yakalama Sonrası Patlayıcılık",
        "why_it_matters": "Kısa pasları büyük kazanca çevirebilmek rol genişletmenin en hızlı yoludur.",
        "drills": [
            "Yakalama-Anı Hız Koruma (Catch-to-Tuck No-Stride-Loss) Drili",
            "Açık Alan Tek-Kesme (One-Cut Open-Field Vision) Drili",
            "Temas Dengesi (Contact-Balance Gauntlet)",
        ],
    },
    "yac_over_expected_mean": {
        "label": "Beklenenin Üzerinde YAC",
        "unit": "yard",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Açık Alan Yaratıcılığı (YAC+)",
        "why_it_matters": "Savunma yerleşimine göre beklenenin üzerinde yard üretmek bireysel elçabukluğu ve hızı yansıtır.",
        "drills": [
            "İlk Savunmacıyı Geçme (Make-First-Defender-Miss) 1v1 Drili",
            "Yakalama Sonrası Dikey Hızlanma (North-South Transition)",
            "Dar Alan İvme ve Temas Kırma Çalışması",
        ],
    },
    "rush_yards_per_game": {
        "label": "Maç Başına Koşu Yardı",
        "unit": "yard/maç",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Koşu Vizyonu ve Patlayıcı Koridor Geçişi",
        "why_it_matters": "Koşu verimliliği hücumun ilk hak üretimini ve topa sahip olma süresini taşır.",
        "drills": [
            "Sabırlı Blok Okuma → Patlayıcı Kesme (Press-the-Hole & Cut) Drili",
            "Ayak Sıklığı (Bag-Agility Foot-Fire) Çalışması",
            "İkinci Seviye Hızlanma Sprintleri",
        ],
    },
    "epa_per_play": {
        "label": "Oyun Başına Beklenen Puan (EPA)",
        "unit": "EPA",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Takım Verimliliği Katkısı",
        "why_it_matters": "Oyuncunun yer aldığı oyunların skora beklenen katkısını özetler.",
        "drills": [
            "Duruma Göre Karar (3. Hak / Red-Zone Situational) Tekrarları",
            "Hata Azaltma ve Disiplinli Pozisyon Sorumluluğu Drili",
            "Yüksek Baskı Altında Oyun Sonu İcrası",
        ],
    },
    "snaps_per_game": {
        "label": "Maç Başına Snap",
        "unit": "snap/maç",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Saha Süresi ve Dayanıklılık",
        "why_it_matters": "Kondisyon ve çok yönlülük arttıkça oyuncunun rotasyondan kalıcı ilk 11'e geçişi hızlanır.",
        "drills": [
            "Pozisyon Özelinde Yüksek Tempolu Tekrar Kondisyonu",
            "Özel Takım + Ana Pozisyon Çift Rol Dayanıklılık Setleri",
            "Hızlı Toparlanma ve Maç İçi Yorgunluk Yönetimi",
        ],
    },
    "trk_peak_s": {
        "label": "Maç İçi Zirve Hız",
        "unit": "yd/sn",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Maç İçi Oyun Hızı Aktarımı",
        "why_it_matters": "Antrenmandaki hızın tam ekipmanla maç temposuna taşınması kritik fark yaratır.",
        "drills": [
            "Tam Ekipmanlı Oyun-Tempolu (Pad-Speed) Tekrarlı Sprint Drilleri",
            "Reaktif Karar + Tam Hız Geçiş Çalışması",
            "Yorgunluk Altında Hız Koruma İntervalleri",
        ],
    },
    "trk_peak_a": {
        "label": "Maç İçi Zirve İvme",
        "unit": "yd/sn²",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Maç İçi Patlayıcı İvmelenme",
        "why_it_matters": "İlk 3 adımda hızlanma, kısa alan mücadelelerinin çoğunu belirler.",
        "drills": [
            "Kısa Mesafe Patlayıcı Çıkış (0–5 Yard Burst) Drilleri",
            "Ağır Kızak İtişi → Serbest Sprint Kontrast Çalışması",
            "Yanal Başlangıçtan Dikey Hıza Geçiş Tekrarları",
        ],
    },
    "trk_top_s": {
        "label": "Maç İçi 90. Yüzdelik Hız",
        "unit": "yd/sn",
        "scale": 1.0,
        "category": "Saha İçi",
        "higher_is_better": True,
        "focus_area": "Tutarlı Yüksek Oyun Hızı",
        "why_it_matters": "Tek bir pozisyonluk değil, tüm maç boyunca sürdürülen hız seviyesi arka alan oyuncuları için kritiktir.",
        "drills": [
            "Tekrarlı Yüksek Hız (Repeated Sprint Ability) Koşuları",
            "Geçiş Oyunu ve Uzun Takip Kondisyon Setleri",
            "Maksimum Hız Koruma Mekaniği (Front-Side Mechanics)",
        ],
    },
    "ten_yd_split": {
        "label": "10-Yard Çıkış Süresi",
        "unit": "sn",
        "scale": 1.0,
        "category": "Atletik & Combine",
        "higher_is_better": False,
        "focus_area": "Doğrusal İlk Adım İvmelenmesi",
        "why_it_matters": "Kısa mesafe çıkış hızı hem hat oyuncuları hem de alıcı/savunmacılar için başlangıç avantajı sağlar.",
        "drills": [
            "10-Yard Mekanik İvmelenme (45° Gövde Açısı Drive-Phase) Sprintleri",
            "Dirençli Kızak (10–15% Vücut Ağırlığı) Patlayıcı Çıkışlar",
            "Kalça Ekstansiyonu ve Yatay Kuvvet Üretimi Çalışması",
        ],
    },
    "forty": {
        "label": "40-Yard Koşusu",
        "unit": "sn",
        "scale": 1.0,
        "category": "Atletik & Combine",
        "higher_is_better": False,
        "focus_area": "Maksimum Hız ve Uzun Mesafe Sprint",
        "why_it_matters": "Açık saha takip ve ayrılma tavanını doğrudan belirler.",
        "drills": [
            "Fly-20 Maksimum Hız Koruma Koşuları",
            "Wicket Adım Frekansı ve Dikey Kuvvet Drilleri",
            "Eksantrik Hamstring Kuvvet ve Sprint Mekanik Çalışması",
        ],
    },
    "three_cone": {
        "label": "3-Cone Çeviklik Süresi",
        "unit": "sn",
        "scale": 1.0,
        "category": "Atletik & Combine",
        "higher_is_better": False,
        "focus_area": "Yön Değiştirme (COD) ve Bükülme",
        "why_it_matters": "Dar açılı dönüşlerde hız kaybetmeden bükülebilme yeteneğini ölçer.",
        "drills": [
            "3-Cone (L-Drill) Alçak Ağırlık Merkezi Dönüş Teknikleri",
            "Ayak Bileği Esnekliği ve Eğimli Çember Koşusu",
            "Frenleme → Yeniden İvmelenme (Decel-to-Reaccel) Tekrarları",
        ],
    },
    "short_shuttle": {
        "label": "Kısa Mekik (5-10-5)",
        "unit": "sn",
        "scale": 1.0,
        "category": "Atletik & Combine",
        "higher_is_better": False,
        "focus_area": "Yanal Frenleme ve Çabukluk",
        "why_it_matters": "Kısa alanda yön değiştirip rakip hamlesine tepki verme hızını yansıtır.",
        "drills": [
            "5-10-5 Pro-Agility Frenleme ve Kalça Döndürme Drili",
            "Yanal Kayma → Dikey Çıkış (Lateral-to-Linear) Geçişleri",
            "Tek Bacak Eksantrik Frenleme Kuvvet Çalışması",
        ],
    },
    "vertical": {
        "label": "Dikey Sıçrama",
        "unit": "inç",
        "scale": 1.0,
        "category": "Atletik & Combine",
        "higher_is_better": True,
        "focus_area": "Alt Vücut Patlayıcı Güç",
        "why_it_matters": "Dikey patlayıcılık hem hava toplarında hem de ilk temas anındaki güç üretiminde etkilidir.",
        "drills": [
            "Derinlik Sıçraması (Depth-Jump) ve Reaktif Pliometri",
            "Hız Odaklı Trap-Bar Deadlift / Power Clean Çalışması",
            "Kutu Sıçraması (Box-Jump) Maksimum Kalça Açılımı",
        ],
    },
    "broad_jump": {
        "label": "Durarak Uzun Atlama",
        "unit": "inç",
        "scale": 1.0,
        "category": "Atletik & Combine",
        "higher_is_better": True,
        "focus_area": "Yatay Patlayıcı Kuvvet",
        "why_it_matters": "Öne doğru patlayıcı itiş gücünü yansıtır.",
        "drills": [
            "Tek Bacak Yatay İtiş (Single-Leg Bounding) Drilleri",
            "Geniş Açılı Pliometrik Broad-Jump Serileri",
            "Patlayıcı Kalça İtişi (Hip-Thrust Velocity) Çalışması",
        ],
    },
    "bench_reps": {
        "label": "Bench Press Tekrarı",
        "unit": "tekrar",
        "scale": 1.0,
        "category": "Atletik & Combine",
        "higher_is_better": True,
        "focus_area": "Üst Gövde İtiş Kuvveti ve Temas Dayanıklılığı",
        "why_it_matters": "Hat içi mücadelelerde el vuruşu ve rakibi kontrol etme gücünü destekler.",
        "drills": [
            "Patlayıcı Bench / Med-Ball Göğüs İtişleri",
            "Skapular Stabilite ve Ağır Torba İtiş (Heavy Bag Punch) Kuvveti",
            "Yüksek Tekrarlı Kuvvet-Dayanıklılık Setleri",
        ],
    },
}

DEFAULT_DRILL_META = {
    "label": "Performans Özelliği",
    "unit": "",
    "scale": 1.0,
    "category": "Saha İçi",
    "higher_is_better": True,
    "focus_area": "Pozisyona Özgü Teknik Gelişim",
    "why_it_matters": "Pozisyon grubundaki kalıcı ilk 11 oyuncularının medyanına yaklaşmak forma rekabetini artırır.",
    "drills": [
        "Pozisyon Koçuyla Birebir Teknik Tekrarları",
        "Maç Temposunda Reaktif Karar Alma Drilleri",
        "Güç ve Kondisyon Dengeleme Programı",
    ],
}


def _meta_for(key: str) -> dict[str, Any]:
    return DRILL_CATALOG.get(key, {**DEFAULT_DRILL_META, "label": key})


def _format_metric(key: str, val: float | None) -> str:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return "Veri yok"
    meta = _meta_for(key)
    scaled = float(val) * meta["scale"]
    unit = meta["unit"]
    if unit == "%":
        return f"%{scaled:.1f}".replace(".", ",")
    if abs(scaled) >= 100:
        num = f"{scaled:.0f}"
    elif abs(scaled) >= 10:
        num = f"{scaled:.1f}"
    else:
        num = f"{scaled:.2f}"
    num = num.replace(".", ",")
    return f"{num} {unit}".strip()


def _empirical_percentile(sorted_vals: list[float], val: float | None, higher_is_better: bool) -> float | None:
    if val is None or (isinstance(val, float) and math.isnan(val)) or not sorted_vals:
        return None
    if higher_is_better:
        pct = 100.0 * sum(1 for v in sorted_vals if v <= val) / len(sorted_vals)
    else:
        pct = 100.0 * sum(1 for v in sorted_vals if v >= val) / len(sorted_vals)
    return round(min(99.5, max(0.5, pct)), 1)


def _score_row(row_vals: dict[str, Any], model_spec: dict[str, Any], overrides: dict[str, float] | None = None) -> float:
    overrides = overrides or {}
    z_sum = float(model_spec["intercept"])
    for f, med, mu, sd, w in zip(
        model_spec["features"],
        model_spec["medians"],
        model_spec["means"],
        model_spec["scales"],
        model_spec["coef"],
    ):
        raw = overrides.get(f, row_vals.get(f))
        if raw is None or (isinstance(raw, float) and math.isnan(raw)):
            raw = med
        denom = float(sd) if float(sd) > 1e-9 else 1.0
        z_sum += float(w) * ((float(raw) - float(mu)) / denom)
    prob = 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, z_sum))))
    return round(prob * 100.0, 1)


def _load_bundle_from_artifacts(analytics_mod) -> tuple[dict[str, Any], dict[str, str]]:
    raw_model, d_model = analytics_mod._read_verified_research_artifact(
        DEVELOPMENT_PACKAGE, f"{DEVELOPMENT_PACKAGE}/gelisim_modeli.json"
    )
    raw_season, d_season = analytics_mod._read_verified_research_artifact(
        DEVELOPMENT_PACKAGE, f"{DEVELOPMENT_PACKAGE}/oyuncu_sezon_metrikleri.csv"
    )
    raw_comb, d_comb = analytics_mod._read_verified_research_artifact(
        DEVELOPMENT_PACKAGE, f"{DEVELOPMENT_PACKAGE}/oyuncu_combine_takip.csv"
    )
    model_bundle = json.loads(raw_model.decode("utf-8"))
    season_rows = list(csv.DictReader(io.StringIO(raw_season.decode("utf-8-sig"))))
    combine_rows = list(csv.DictReader(io.StringIO(raw_comb.decode("utf-8-sig"))))
    return {
        "model": model_bundle,
        "season_rows": season_rows,
        "combine_rows": combine_rows,
    }, {
        "gelisim_modeli": d_model,
        "oyuncu_sezon_metrikleri": d_season,
        "oyuncu_combine_takip": d_comb,
    }


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        f = float(val)
        return None if math.isnan(f) else f
    except (TypeError, ValueError):
        return None


def _build_bundle_from_db(analytics_mod, nfl_id: int) -> dict[str, Any]:
    """Fallback builder for minimal test DBs without precomputed gelisim artifacts."""
    players = analytics_mod.query("""
        SELECT p.nfl_id, p.display_name, p.nfl_position, p.draft_year,
               p.draft_round, p.draft_overall_pick,
               c.ten_yd_split, c.forty, c.vertical, c.broad_jump,
               c.three_cone, c.short_shuttle, c.bench_reps,
               s.career_games_active, s.career_games_started
        FROM players p
        LEFT JOIN combine_results c USING (nfl_id)
        LEFT JOIN player_career_successes s USING (nfl_id)
    """)
    pp_cols = {r["column_name"] for r in analytics_mod.query("DESCRIBE player_play")}
    pp_rows = []
    if {"game_id", "play_id", "nfl_id"}.issubset(pp_cols):
        sel_parts = [
            "pp.nfl_id", "g.season",
            "count(*) AS snaps",
            "count(DISTINCT pp.game_id) AS games",
            "count(*) * 1.0 / nullif(count(DISTINCT pp.game_id), 0) AS snaps_per_game",
            ("avg(CAST(pp.pressure_allowed AS DOUBLE)) AS pressure_allowed_rate"
             if "pressure_allowed" in pp_cols else "NULL AS pressure_allowed_rate"),
            ("avg(pp.player_get_off) AS player_get_off_mean"
             if "player_get_off" in pp_cols else "NULL AS player_get_off_mean"),
            ("sum(pp.tackle) * 1.0 / nullif(count(DISTINCT pp.game_id), 0) AS tackles_per_game"
             if "tackle" in pp_cols else "NULL AS tackles_per_game"),
            ("sum(pp.sack) * 1.0 / nullif(count(DISTINCT pp.game_id), 0) AS sacks_per_game"
             if "sack" in pp_cols else "NULL AS sacks_per_game"),
            ("sum(pp.rec_yards) * 1.0 / nullif(count(DISTINCT pp.game_id), 0) AS rec_yards_per_game"
             if "rec_yards" in pp_cols else "NULL AS rec_yards_per_game"),
            ("sum(pp.rush_yards) * 1.0 / nullif(count(DISTINCT pp.game_id), 0) AS rush_yards_per_game"
             if "rush_yards" in pp_cols else "NULL AS rush_yards_per_game"),
            ("avg(pp.separation_at_pass_forward) AS separation_mean"
             if "separation_at_pass_forward" in pp_cols else "NULL AS separation_mean"),
        ]
        pp_rows = analytics_mod.query(f"""
            SELECT {', '.join(sel_parts)}
            FROM player_play pp
            JOIN games g USING (game_id)
            WHERE g.season_type = 'REG'
            GROUP BY pp.nfl_id, g.season
            ORDER BY pp.nfl_id, g.season
        """)

    latest_by_id: dict[int, dict[str, Any]] = {}
    for row in pp_rows:
        latest_by_id[int(row["nfl_id"])] = row

    target_row = next((r for r in players if int(r["nfl_id"]) == int(nfl_id)), None)
    pg = POSITION_GROUP_MAP.get(target_row["nfl_position"], "OTHER") if target_row else "OTHER"

    # Build group benchmarks dynamically
    benchmarks: dict[str, dict[str, Any]] = {pg: {}}
    group_players = [
        r for r in players
        if POSITION_GROUP_MAP.get(r.get("nfl_position"), "OTHER") == pg
    ]
    if not group_players:
        group_players = players

    merged_group = []
    for r in group_players:
        pid = int(r["nfl_id"])
        combined = {**r, **latest_by_id.get(pid, {})}
        dy = r.get("draft_year") or 2025
        avail = max(1, 2025 - int(dy) + 1)
        started = _to_float(r.get("career_games_started")) or 0.0
        combined["_starter"] = (started / (17.0 * avail)) >= 0.5
        merged_group.append(combined)

    for key in DIMENSIONS_BY_GROUP.get(pg, DIMENSIONS_BY_GROUP["OTHER"]):
        vals = sorted(v for r in merged_group if (v := _to_float(r.get(key))) is not None)
        if not vals:
            continue
        meta = _meta_for(key)
        higher = meta["higher_is_better"]
        st_vals = sorted(
            v for r in merged_group if r["_starter"] and (v := _to_float(r.get(key))) is not None
        )
        mid_idx = len(vals) // 2
        q75_idx = min(len(vals) - 1, int(0.75 * len(vals)))
        q25_idx = int(0.25 * len(vals))
        st_med = (
            st_vals[len(st_vals) // 2] if st_vals else (vals[q75_idx] if higher else vals[q25_idx])
        )
        benchmarks[pg][key] = {
            "higher_is_better": higher,
            "n": len(vals),
            "starter_n": len(st_vals),
            "p50": round(vals[mid_idx], 4),
            "starter_median": round(st_med, 4),
            "sorted_values": [round(v, 4) for v in vals],
        }

    # Build lightweight monotonic linear fallback scorer from available dimensions
    usable = [k for k in DIMENSIONS_BY_GROUP.get(pg, []) if k in benchmarks[pg]]
    medians, means, scales, coef = [], [], [], []
    for k in usable:
        vals = benchmarks[pg][k]["sorted_values"]
        mu = sum(vals) / len(vals)
        var = sum((v - mu) ** 2 for v in vals) / max(len(vals), 1)
        sd = math.sqrt(var) if var > 1e-9 else 1.0
        medians.append(benchmarks[pg][k]["p50"])
        means.append(mu)
        scales.append(sd)
        coef.append(0.35 if benchmarks[pg][k]["higher_is_better"] else -0.35)

    role_model = {
        "features": usable,
        "medians": medians,
        "means": means,
        "scales": scales,
        "coef": coef,
        "intercept": 0.0,
        "cv_auc_mean": None,
        "n_players": len(merged_group),
    }

    combine_rows = [{
        "nfl_id": r["nfl_id"],
        "display_name": r.get("display_name"),
        "nfl_position": r.get("nfl_position"),
        "position_group": POSITION_GROUP_MAP.get(r.get("nfl_position"), "OTHER"),
        "draft_year": r.get("draft_year"),
        "draft_round": r.get("draft_round"),
        "draft_overall_pick": r.get("draft_overall_pick"),
        "career_games_active": r.get("career_games_active"),
        "career_games_started": r.get("career_games_started"),
        **{k: r.get(k) for k in ("ten_yd_split", "forty", "vertical", "broad_jump",
                                  "three_cone", "short_shuttle", "bench_reps")},
    } for r in players]

    return {
        "model": {
            "benchmarks": benchmarks,
            "role_models": {pg: role_model, "GLOBAL": role_model},
            "starter_target_scores": {pg: 65.0},
            "breakout_curves": {},
        },
        "season_rows": [r for r in pp_rows if int(r["nfl_id"]) == int(nfl_id)],
        "combine_rows": combine_rows,
    }


def _draft_tier(pick: float | None, draft_round: float | None) -> str:
    if pick is None or pick > 261:
        return "Tur 5-7 / UDFA"
    if draft_round is not None:
        if draft_round <= 2:
            return "Tur 1-2"
        if draft_round <= 4:
            return "Tur 3-4"
        return "Tur 5-7 / UDFA"
    return "Tur 1-2" if pick <= 64 else ("Tur 3-4" if pick <= 140 else "Tur 5-7 / UDFA")


def _build_timeline(
    pg: str,
    draft_year: int | None,
    draft_tier: str,
    is_starter: bool,
    readiness: float,
    starter_target: float,
    season_rows: list[dict[str, Any]],
    breakout_curves: dict[str, Any],
) -> dict[str, Any]:
    obs_seasons = len(season_rows)
    years_in_league = (2025 - draft_year + 1) if draft_year else obs_seasons

    # Stage classification
    if is_starter:
        stage = "Kalıcı İlk 11 Seviyesinde"
    elif readiness >= starter_target - 5.0:
        stage = "Yükselişte — Kırılma Eşiğinde"
    elif years_in_league <= 1:
        stage = "Çaylak Gelişim Evresi"
    elif years_in_league == 2:
        stage = "2. Yıl Gelişim Penceresinde"
    else:
        stage = "Rotasyon / Gelişim Adayı"

    # Cohort empirical breakout stats
    pg_curve = breakout_curves.get(pg, {})
    tier_stats = (pg_curve.get("by_draft_tier") or {}).get(draft_tier) or pg_curve.get("overall") or {}
    overall_stats = pg_curve.get("overall") or {}

    y1_med = tier_stats.get("y1_median_snaps_per_game") or overall_stats.get("y1_median_snaps_per_game")
    y2_med = tier_stats.get("y2_median_snaps_per_game") or overall_stats.get("y2_median_snaps_per_game")
    y3_med = tier_stats.get("y3_median_snaps_per_game") or overall_stats.get("y3_median_snaps_per_game")
    jump_rate = tier_stats.get("y2_breakout_from_non_y1_rate") or overall_stats.get("y2_breakout_from_non_y1_rate")

    # YoY progression text from observed seasons
    yoy_parts = []
    if len(season_rows) >= 2:
        for prev, cur in zip(season_rows, season_rows[1:]):
            s1, s2 = _to_float(prev.get("snaps_per_game")), _to_float(cur.get("snaps_per_game"))
            if s1 is not None and s2 is not None:
                diff = s2 - s1
                yoy_parts.append(
                    f"{int(prev['season'])} → {int(cur['season'])}: maç başına snap "
                    f"{s1:.1f} → {s2:.1f} ({diff:+.1f})"
                )
    elif len(season_rows) == 1:
        s1 = _to_float(season_rows[0].get("snaps_per_game"))
        if s1 is not None:
            yoy_parts.append(f"Gözlenen tek normal sezon ({int(season_rows[0]['season'])}): maç başına {s1:.1f} snap.")
    else:
        yoy_parts.append("Normal sezon maç kaydı henüz bulunmuyor.")

    if is_starter:
        when_develops = (
            f"Oyuncu halihazırda kalıcı ilk 11 eşiğine ulaşmış durumda "
            f"(hazırlık skoru {readiness:.1f} / starter medyanı {starter_target:.1f}). "
            "Odak, güçlü yönleri koruyup zayıf teknik alanları üst çeyreğe taşımaktır."
        )
    elif draft_year == 2025:
        jump_txt = f" ({draft_tier} içinde ilk yıl dışı oyuncularda 2. yıl sıçrama oranı %{100 * jump_rate:.0f})" if jump_rate is not None else ""
        snap_txt = (
            f" Medyan maç başı snap: 1. yıl {y1_med:.1f} → 2. yıl {y2_med:.1f}."
            if y1_med is not None and y2_med is not None else ""
        )
        when_develops = (
            f"2025 draft sınıfında 1. sezonunu tamamladı; bir sonraki kırılma penceresi 2. sezonu olan "
            f"**2026 normal sezonudur**{jump_txt}.{snap_txt} 3 sezonluk kesin değerlendirme 2027 sonunda tamamlanır."
        )
    elif draft_year == 2024:
        snap_txt = (
            f" ({pg} medyan snap/maç: 2. yıl {y2_med:.1f} → 3. yıl {y3_med:.1f})"
            if y2_med is not None and y3_med is not None else ""
        )
        when_develops = (
            f"2024 draft sınıfında 2. sezonunu tamamladı; ilk 11 kalıcılığı açısından kritik eşik olan "
            f"3. sezonu (**2026**) belirleyici olacaktır{snap_txt}."
        )
    else:
        when_develops = (
            f"3 sezonluk veri penceresini tamamladı; mevcut rolünden kalıcı ilk 11 seviyesine "
            f"({starter_target:.1f} puan) sıçrama için doğrudan aşağıdaki eksik saha içi becerilerin "
            "iyileştirilmesi gerekir."
        )

    return {
        "stage": stage,
        "when_develops": when_develops,
        "yoy_summary": " · ".join(yoy_parts),
        "cohort_breakout_stats": {
            "position_group": pg,
            "draft_tier": draft_tier,
            **tier_stats,
        },
    }


def compute_player_development(
    analytics_mod,
    nfl_id: int,
    adjustments: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Build complete player development, diagnosis, drill prescription & What-If payload."""
    if analytics_mod.is_demo():
        return analytics_mod.result({
            "status": "demo_unavailable",
            "message": "Kurgusal demo verisinde oyuncu gelişim takibi ve antrenman reçetesi gösterilmez.",
        }, ["players"])

    manifest_path = analytics_mod.ROOT / DEVELOPMENT_PACKAGE / "manifest.json"
    if manifest_path.is_file():
        bundle, digests = _load_bundle_from_artifacts(analytics_mod)
    else:
        bundle = _build_bundle_from_db(analytics_mod, nfl_id)
        digests = {}

    model_bundle = bundle["model"]
    combine_by_id = {int(r["nfl_id"]): r for r in bundle["combine_rows"]}
    p_row = combine_by_id.get(int(nfl_id))

    # Enrich with live DuckDB player bio & career snapshot when available
    db_player, db_career = None, None
    if analytics_mod.DB.exists():
        p_res = analytics_mod.query("SELECT * FROM players WHERE nfl_id = ?", [int(nfl_id)])
        c_res = analytics_mod.query("SELECT * FROM player_career_successes WHERE nfl_id = ?", [int(nfl_id)])
        db_player = p_res[0] if p_res else None
        db_career = c_res[0] if c_res else None

    if p_row is None and db_player is None:
        return analytics_mod.result({"status": "player_not_found", "nfl_id": int(nfl_id)}, ["players"])

    src_p = {**(p_row or {}), **(db_player or {})}
    pos_code = src_p.get("nfl_position") or "—"
    pg = POSITION_GROUP_MAP.get(pos_code, "OTHER")
    draft_year = int(src_p["draft_year"]) if _to_float(src_p.get("draft_year")) is not None else None
    draft_pick = _to_float(src_p.get("draft_overall_pick"))
    draft_round = _to_float(src_p.get("draft_round"))
    draft_tier = _draft_tier(draft_pick, draft_round)

    # Player season rows sorted chronologically
    p_seasons = sorted(
        [r for r in bundle["season_rows"] if int(r["nfl_id"]) == int(nfl_id)],
        key=lambda r: int(r["season"]),
    )
    latest_season = p_seasons[-1] if p_seasons else {}

    # Merge Combine/tracking + latest season into feature lookup
    combined_vals: dict[str, float | None] = {}
    for k, v in {**src_p, **latest_season}.items():
        combined_vals[k] = _to_float(v)

    benchmarks = (model_bundle.get("benchmarks") or {}).get(pg) or (model_bundle.get("benchmarks") or {}).get("OTHER") or {}
    role_models = model_bundle.get("role_models") or {}
    role_model = role_models.get(pg) or role_models.get("GLOBAL")

    # Mask noisy low-sample rates on latest season when sample counts exist
    dim_keys = DIMENSIONS_BY_GROUP.get(pg, DIMENSIONS_BY_GROUP["OTHER"])
    dimensions = []
    for key in dim_keys:
        meta = _meta_for(key)
        bench = benchmarks.get(key)
        val = combined_vals.get(key)
        higher = bench["higher_is_better"] if bench else meta["higher_is_better"]
        pct = _empirical_percentile(bench["sorted_values"], val, higher) if bench else None
        st_med = bench.get("starter_median") if bench else None

        if val is None or pct is None:
            status = "Veri Yok"
        elif pct >= 65.0:
            status = "Güçlü"
        elif pct < 45.0 or (st_med is not None and ((higher and val < st_med) or (not higher and val > st_med))):
            status = "Gelişime Açık"
        else:
            status = "Dengeli"

        gap = None
        if val is not None and st_med is not None:
            gap = round(val - st_med, 4)

        dimensions.append({
            "key": key,
            "label": meta["label"],
            "unit": meta["unit"],
            "display_value": _format_metric(key, val),
            "value": round(val, 4) if val is not None else None,
            "display_starter_median": _format_metric(key, st_med),
            "starter_median": round(st_med, 4) if st_med is not None else None,
            "category": meta["category"],
            "higher_is_better": higher,
            "position_percentile": pct,
            "gap_to_starter": gap,
            "status": status,
        })

    # Strengths & Weaknesses
    measured = [d for d in dimensions if d["position_percentile"] is not None]
    measured_desc = sorted(measured, key=lambda d: d["position_percentile"], reverse=True)
    strengths = [d for d in measured_desc if d["position_percentile"] >= 60.0][:4]
    if not strengths and measured_desc:
        strengths = [d for d in measured_desc[:2] if d["position_percentile"] >= 50.0]

    measured_asc = sorted(measured, key=lambda d: d["position_percentile"])
    weaknesses = [
        d for d in measured_asc
        if d["status"] == "Gelişime Açık" or d["position_percentile"] < 45.0
    ][:4]

    # Readiness scoring & What-If simulation
    if role_model:
        baseline_score = _score_row(combined_vals, role_model)
    else:
        baseline_score = round(sum(d["position_percentile"] for d in measured) / len(measured), 1) if measured else 50.0

    starter_target = float((model_bundle.get("starter_target_scores") or {}).get(pg, 65.0))

    # Training plan for top 3 weaknesses (with real feature-level sensitivity impact)
    training_plan = []
    weak_to_starter_overrides: dict[str, float] = {}
    for w_dim in weaknesses[:3]:
        key = w_dim["key"]
        meta = _meta_for(key)
        target_val = w_dim["starter_median"]
        cur_val = w_dim["value"]
        gain_pp = 0.0
        if role_model and key in role_model["features"] and target_val is not None and cur_val is not None:
            improves = (
                (w_dim["higher_is_better"] and target_val > cur_val)
                or (not w_dim["higher_is_better"] and target_val < cur_val)
            )
            if improves:
                weak_to_starter_overrides[key] = target_val
                sim_score = _score_row(combined_vals, role_model, {key: target_val})
                gain_pp = round(max(0.0, sim_score - baseline_score), 1)

        training_plan.append({
            "metric_key": key,
            "metric_label": w_dim["label"],
            "focus_area": meta["focus_area"],
            "current_value": cur_val,
            "current_display": w_dim["display_value"],
            "current_percentile": w_dim["position_percentile"],
            "target_starter_value": target_val,
            "target_display": w_dim["display_starter_median"],
            "estimated_gain_pp": gain_pp,
            "why_it_matters": meta["why_it_matters"],
            "drills": meta["drills"],
        })

    # All-weaknesses-improved projection + custom user slider simulation
    all_weak_score = (
        _score_row(combined_vals, role_model, weak_to_starter_overrides)
        if role_model and weak_to_starter_overrides else baseline_score
    )
    clean_adj = {k: float(v) for k, v in (adjustments or {}).items() if _to_float(v) is not None}
    custom_score = _score_row(combined_vals, role_model, clean_adj) if (role_model and clean_adj) else baseline_score

    # Pull forecast probabilities if manifest exists
    pre_prob, next_prob = None, None
    try:
        fc = analytics_mod.player_forecast(int(nfl_id))["data"]
        if fc.get("pre_draft_forecast"):
            models = fc["pre_draft_forecast"].get("models") or []
            if models:
                pre_prob = models[0].get("probability")
        if fc.get("next_season_2026_forecast"):
            b1_models = fc["next_season_2026_forecast"].get("models") or []
            if b1_models:
                next_prob = b1_models[0].get("probability")
    except Exception:
        pass

    games_started = _to_float((db_career or {}).get("career_games_started"))
    games_active = _to_float((db_career or {}).get("career_games_active"))
    seasons_avail = max(1, 2025 - draft_year + 1) if draft_year else max(1, len(p_seasons))
    start_rate = _to_float(src_p.get("start_rate"))
    if start_rate is None and games_started is not None:
        start_rate = min(1.0, games_started / (17.0 * seasons_avail))
    is_starter = bool(
        (src_p.get("y_starter") and int(float(src_p["y_starter"])) == 1)
        or (start_rate is not None and start_rate >= 0.5)
    )

    timeline = _build_timeline(
        pg, draft_year, draft_tier, is_starter, baseline_score, starter_target,
        p_seasons, model_bundle.get("breakout_curves") or {},
    )

    # Season progression table
    season_prog = []
    for r in p_seasons:
        item = {
            "season": int(r["season"]),
            "games": int(_to_float(r.get("games")) or 0),
            "snaps": int(_to_float(r.get("snaps")) or 0),
            "snaps_per_game": round(_to_float(r.get("snaps_per_game")) or 0.0, 1),
        }
        for key in dim_keys[:6]:
            if _meta_for(key)["category"] == "Saha İçi":
                v = _to_float(r.get(key))
                item[key] = round(v, 4) if v is not None else None
        season_prog.append(item)

    data = {
        "status": "ok",
        "player": {
            "nfl_id": int(nfl_id),
            "display_name": src_p.get("display_name") or f"Oyuncu #{nfl_id}",
            "nfl_position": pos_code,
            "position_label": player_view.position_label(pos_code),
            "position_group": pg,
            "role_label": player_view.role_for_position(pos_code),
            "draft_year": draft_year,
            "draft_round": int(draft_round) if draft_round is not None else None,
            "draft_overall_pick": int(draft_pick) if draft_pick is not None else None,
            "draft_tier": draft_tier,
            "observed_seasons": len(p_seasons),
            "career_games_active": int(games_active) if games_active is not None else None,
            "career_games_started": int(games_started) if games_started is not None else None,
            "start_rate": round(start_rate, 4) if start_rate is not None else None,
            "is_established_starter": is_starter,
        },
        "readiness": {
            "current_score": baseline_score,
            "starter_target_score": starter_target,
            "model_cv_auc": role_model.get("cv_auc_mean") if role_model else None,
            "pre_draft_starter_probability": pre_prob,
            "next_season_2026_probability": next_prob,
        },
        "development_timeline": timeline,
        "dimensions": dimensions,
        "strengths": strengths,
        "weaknesses": weaknesses,
        "season_progression": season_prog,
        "training_plan": training_plan,
        "what_if": {
            "baseline_score": baseline_score,
            "all_weaknesses_to_starter_score": all_weak_score,
            "all_weaknesses_gain_pp": round(max(0.0, all_weak_score - baseline_score), 1),
            "custom_simulated_score": custom_score,
            "custom_gain_pp": round(custom_score - baseline_score, 1),
            "applied_adjustments": clean_adj,
        },
        "disclaimer": DEVELOPMENT_DISCLAIMER,
        "digests": digests,
    }
    payload = analytics_mod.result(
        data,
        ["players", "combine_results", "player_career_successes", "player_play", "games"],
    )
    payload["kind"] = "player_development"
    payload["model_version"] = next(iter(digests.values()))[:12] if digests else None
    return payload
