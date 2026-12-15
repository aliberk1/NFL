import io
import logging
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from app import analytics
from app.assistant import answer, configured_providers, provider_configured
from app.config import DB
from app.limits import LimitExceeded, provider_status_summary
from app.observability import configure_logging
from app.player_view import (
    CAREER_FIELDS, COMBINE_FIELDS, PLAYER_FIELDS, ROLE_METRICS,
    comparison_groups, formatted_fields, position_label, team_label,
)

configure_logging()
logger = logging.getLogger("nfl.ui")

LABELS = {
    "display_name": "Oyuncu", "nfl_position": "Pozisyon", "season": "Sezon",
    "season_type": "Sezon türü", "team_abbr": "Takım",
    "games": "Kayıtlı maç", "player_play_rows": "Kayıtlı oyun",
    "sacks": "Sack", "sacks_per_observed_game": "Maç başına sack",
    "tackles": "Tackle", "tackle_labeled_plays": "Tackle etiketi bulunan oyun",
    "pressure_allowed_rate": "Baskı verme oranı (0–1)",
    "pressure_labeled_plays": "Baskı etiketi bulunan oyun",
    "receiving_labeled_plays": "Pas yardı etiketi bulunan oyun",
    "rushing_labeled_plays": "Koşu yardı etiketi bulunan oyun",
    "sack_labeled_plays": "Sack etiketi bulunan oyun",
    "receiving_yards": "Pas yakalamayla kazanılan yard",
    "rushing_yards": "Koşuyla kazanılan yard",
}
SEASON_TYPES = {"REG": "Normal sezon", "POST": "Play-off", "PRE": "Sezon öncesi"}


OL_LIMITATION_LABELS = {
    "One mirror attempt per player; boundary robustness is not repeatability.": "Oyuncu başına tek mirror denemesi vardır; sınır duyarlılığı, tekrar ölçüm güvenilirliği değildir.",
    "Small cohorts and multiple research questions across the project.": "Örneklemler küçüktür ve projede birden fazla araştırma sorusu incelenmiştir.",
    "Pressure labels and dropback duration are supplied game outcomes; context adjustment is not causal.": "Baskı etiketleri ve dropback süresi maç verisinden gelir; bağlam düzeltmesi nedensellik göstermez.",
    "Conditional bootstrap excludes training uncertainty.": "Koşullu bootstrap eğitim belirsizliğini kapsamaz.",
    "Mirror phase includes the transition into exit until the geometric threshold is crossed.": "Geometrik eşik geçilene kadarki çıkışa geçiş, mirror fazına dahildir.",
    "The drill is coach-directed; faster movement can reflect different instructions.": "Dril koç yönlendirmelidir; daha hızlı hareket farklı talimatları yansıtabilir.",
}
WR_LIMITATION_LABELS = {
    "Route speed is not overall football success or receiver separation.": "Rota hızı genel futbol başarısı veya receiver separation ölçüsü değildir.",
    "All analyses exploratory; earlier outcomes from these years were inspected.": "Analizler keşifseldir; bu yılların sonuçları daha önce incelenmiştir.",
    "Bootstrap is conditional on fitted folds and ignores training uncertainty.": "Bootstrap eğitilmiş fold'lara koşulludur ve eğitim belirsizliğini kapsamaz.",
    "Only participating Combine players and observed rookie pass routes are included.": "Yalnız Combine'a katılan oyuncular ve gözlenen çaylak pas rotaları dahildir.",
    "Pre-throw window restriction selects longer-developing pass plays.": "Pas öncesi pencere kısıtı, daha uzun gelişen pas oyunlarını seçer.",
    "Additive context model does not remove all team, route depth, or tactical effects.": "Toplamsal bağlam modeli takım, rota derinliği ve taktik etkilerin tümünü gidermez.",
    "Official speed units are not yet verified.": "Resmî hız birimleri henüz doğrulanmamıştır.",
}


def show_performance(payload, rows=None):
    rows = payload.get("data", []) if rows is None else rows
    if not rows:
        st.info("Bu seçim için kayıt bulunamadı.")
        return
    frame = pd.DataFrame(rows).drop(columns=["nfl_id"], errors="ignore")
    frame["season_type"] = frame["season_type"].replace(SEASON_TYPES)
    frame["team_abbr"] = frame["team_abbr"].map(team_label)
    display = frame.rename(columns=LABELS).round(2).fillna("Bilgi yok").astype(str)
    st.dataframe(display, hide_index=True, width="stretch")
    st.caption("Kayıtlı maç: oyuncunun yer aldığı benzersiz maç. Kayıtlı oyun: maçların içindeki oyuncu–oyun kayıtları. Boş alan, sıfır değil eksik bilgidir.")


SIMILAR_MESSAGES = {
    "unsupported_position": "Bu pozisyon için benzerlik ölçütü tanımlı değil.",
    "small_pool": "Karşılaştırma havuzu güvenilir bir liste için çok küçük.",
    "insufficient_measurements": "Yeterli ortak Combine ölçümü yok; eksik değerler tahminle doldurulmaz.",
    "player_not_found": "Oyuncu kaydı bulunamadı.",
}


def show_similar(player_id):
    payload = analytics.similar_players(player_id)
    data = payload["data"]
    if data["status"] != "ok":
        st.info(SIMILAR_MESSAGES[data["status"]])
        return
    total = len(data["features"])
    labels = {key: label for key, label, _ in COMBINE_FIELDS}
    st.caption(f"Grup: {data['group']} · Karşılaştırma havuzu: {data['pool_size']} oyuncu · "
               f"Ölçütler: {', '.join(labels[name] for name in data['features'])}")
    st.table(pd.DataFrame([{
        "Oyuncu": row["display_name"], "Pozisyon": row["nfl_position"], "Draft yılı": str(row["draft_year"]),
        "Mesafe (küçük = yakın)": f"{row['distance']:.2f}",
        "Mesafe aralığı": f"{row['distance_low']:.2f}–{row['distance_high']:.2f}",
        "Ortak ölçüm": f"{row['shared_features']}/{total}",
        "Listede kalma": f"{row['stability']:.0%}",
    } for row in data["neighbors"]]))
    for note in payload["interpretation_rules"]:
        st.caption(note)
    st.caption("Listede kalma: ölçümler tek tek çıkarıldığında oyuncunun ilk beşte kaldığı denemelerin oranı.")


def show_profile(player_id, directory_entry, expanded=False):
    profile = analytics.player_profile(player_id)
    player = next(iter(profile["data"]["player"]), None)
    if not player:
        st.info("Bu oyuncu için profil kaydı bulunamadı.")
        return
    teams = [team_label(team.strip()) for team in directory_entry["teams"].split(",")
             if team.strip() and team.strip() != "Takım kaydı yok"]
    with st.expander(f"{player['display_name']} · {position_label(player['nfl_position'])}",
                     expanded=expanded):
        st.caption("Kayıtlı takımlar: " + (", ".join(teams) if teams else "Bilgi yok") +
                   " · Bu liste güncel kadroyu göstermez.")
        profile_tab, combine_tab, similar_tab, career_tab, technical_tab = st.tabs(
            ["Profil", "Combine", "Benzer profiller", "Kariyer", "Teknik"])
        with profile_tab:
            st.table(pd.DataFrame(formatted_fields(player, PLAYER_FIELDS)))
        with combine_tab:
            combine = profile["data"]["combine"]
            if combine:
                for record in combine:
                    st.caption(f"Draft yılı: {record.get('draft_year') or 'Bilgi yok'}")
                    st.table(pd.DataFrame(formatted_fields(record, COMBINE_FIELDS)))
            else:
                st.info("Bu oyuncu için Combine kaydı yok.")
        with similar_tab:
            show_similar(player_id)
        with career_tab:
            career = profile["data"]["career_snapshot"]
            if career:
                st.caption("Kariyer toplamları zaman damgası olmayan anlık görüntüdür.")
                st.table(pd.DataFrame(formatted_fields(career[0], CAREER_FIELDS)))
            else:
                st.info("Bu oyuncu için kariyer özeti yok.")
        with technical_tab:
            st.json(profile)


def show_comparisons(rows):
    groups = comparison_groups(rows)
    for role, players in groups.items():
        metric, title, unit = ROLE_METRICS[role]
        st.subheader(role)
        st.caption(f"{title} ({unit}) · Aynı sezon, maç türü ve takım filtresi içinde")
        if metric == "pressure_allowed_rate":
            st.caption("Daha düşük oran daha az baskı izni anlamına gelir.")
        measured = [p for p in players if p["Değer"] is not None]
        if measured:
            chart = pd.DataFrame({"Oyuncu": [p["Oyuncu"] for p in measured],
                                  title: [p["Değer"] for p in measured]}).set_index("Oyuncu")
            st.bar_chart(chart, horizontal=True, x_label="Oyuncu",
                         y_label=f"{title} ({unit})",
                         height=min(560, max(240, 72 * len(measured) + 80)))
        else:
            st.info("Bu pozisyon grubu için seçilen bağlamda ölçülebilir metrik yok.")
        table = pd.DataFrame([{
            "Oyuncu": p["Oyuncu"], "Pozisyon": p["Pozisyon"],
            title: f"{p['Değer']:.2f} {unit}" if p["Değer"] is not None else "Bilgi yok",
            "Gözlenen maç": p["Gözlenen maç"],
            "Ölçüm kapsamı": (
                "Bilgi yok" if p["Etiketli kayıt"] is None
                else f"{p['Etiketli kayıt']} gözlenen maç" if metric == "games"
                else f"{p['Etiketli kayıt']} etiketli oyun"
            ),
            "Veri uyarısı": "Az gözlem" if p["Az veri"] else "",
        } for p in players])
        st.dataframe(table, hide_index=True, width="stretch")
        if any(p["Az veri"] for p in players):
            st.warning("Ölçüm kapsamı bilinmiyorsa veya gözlem azsa oranlar ve toplamlar güçlü performans kanıtı sayılmamalı.")


def show_evidence(evidence):
    if not evidence:
        return
    with st.expander("Cevabın dayandığı veriler"):
        for item in evidence:
            if item.get("tool") == "player_performance":
                show_performance(item["result"])
        st.caption("Aşağıdaki araç çıktıları hesaplanan verilerdir; sohbet metni modelin yorumudur.")
        st.json(evidence)



def show_limitations(items, translations):
    with st.expander("Kapsam ve araştırma sınırları", expanded=True):
        for item in items:
            st.markdown(f"- {translations.get(item, item)}")


def show_research_source(digests):
    labels = " · ".join(f"{name}: {digest[:12]}" for name, digest in digests.items())
    st.caption(f"Kaynak: manifest ile doğrulanmış yerel araştırma çıktıları · SHA-256 {labels}")


def show_ol_research(study):
    summary = study["summary"]
    measurements = study["measurements"]
    mirror_drill = next(
        drill for drill in measurements["ol_drill_suite"]
        if drill["drill"] == "Pass-Pro Mirror Drill"
    )
    st.subheader("Hücum hattı · Pass-Pro Mirror faz ayrıştırması")
    st.markdown(
        "Mirror drilindeki yanal ayna hareketi ile sondaki düz çıkış sprinti "
        "ayrı ölçülür. İnceleyici oyuncuya göre saha izini ve zaman içindeki "
        "toplam/yanal hızı gösterir; turuncu alan çıkış fazını belirtir."
    )
    metric_columns = st.columns(3)
    metric_columns[0].metric("Kabul edilen mirror oyuncusu", f'{mirror_drill["accepted_players"]}')
    metric_columns[1].metric("Zirve hız çıkış fazında", f'{mirror_drill["peak_in_exit_fraction"]:.0%}')
    metric_columns[2].metric(
        "Yanal / tüm hız sıralaması",
        f'ρ = {mirror_drill["phase_vs_whole_spearman"]:+.3f}',
    )
    st.caption(
        "Bu örneklemde zirve hız çıkış sprintinde oluştu; yanal faz ölçümü "
        "tüm dril hız sıralamasını temsil etmiyor. Bu, oyuncu yeteneği sıralaması değildir."
    )

    primary_scores = [
        score for score in summary["scores"]
        if score["variant"] == "primary_with_duration" and score["test_year"] == 2025
    ]
    classic = next(score for score in primary_scores if score["model"] == "classic")
    phase = next(score for score in primary_scores if score["model"] == "mirror_phase")
    score_columns = st.columns(2)
    score_columns[0].metric("2025 klasik ölçümler MAE", f'{classic["mae_pp"]:.3f} pp')
    score_columns[1].metric("2025 mirror fazı MAE", f'{phase["mae_pp"]:.3f} pp')
    st.caption(
        f"Faz modelinin klasik modele göre hata azalması {phase['improvement_over_classic_pp']:+.3f} pp; "
        f"koşullu %95 aralık [{phase['ci_low']:+.3f}, {phase['ci_high']:+.3f}] pp. "
        "Aralık sıfırı kapsadığı için ek tahmin üstünlüğü kanıtlanmış değildir."
    )
    st.image(study["model_chart"], caption="İleri yıl pas koruma model karşılaştırması", use_container_width=True)
    show_research_source(study["digests"])

    st.markdown("#### Aynı pozisyon ve draft sınıfında oyuncu karşılaştırması")
    cohort = pd.DataFrame(study["cohort"])
    cohort["draft_year"] = pd.to_numeric(cohort["draft_year"])
    position_col, year_col = st.columns(2)
    positions = sorted(cohort["nfl_position"].dropna().unique())
    draft_years = sorted(cohort["draft_year"].dropna().astype(int).unique())
    with position_col:
        selected_position = st.selectbox("OL pozisyonu", positions, key="research_ol_position")
    with year_col:
        selected_year = st.selectbox("Draft sınıfı", draft_years, key="research_ol_draft_year")
    cohort = cohort[
        (cohort["nfl_position"] == selected_position)
        & (cohort["draft_year"] == selected_year)
    ]
    st.caption(f"{len(cohort)} oyuncu · aynı pozisyon ve draft sınıfı")
    st.dataframe(
        cohort[[
            "display_name", "nfl_position", "draft_year", "lateral_speed_p75",
            "whole_drill_speed", "lateral_speed_p75_percentile",
            "whole_drill_speed_percentile", "rank_difference_pp",
        ]].rename(columns={
            "display_name": "Oyuncu",
            "nfl_position": "Pozisyon",
            "draft_year": "Draft yılı",
            "lateral_speed_p75": "Yanal hız p75 (yd/s)",
            "whole_drill_speed": "Tüm dril hızı (yd/s)",
            "lateral_speed_p75_percentile": "Yanal hız yüzdeliği",
            "whole_drill_speed_percentile": "Tüm dril yüzdeliği",
            "rank_difference_pp": "Yüzdelik farkı (puan)",
        }).round(2),
        hide_index=True,
        width="stretch",
    )
    with st.expander("Etkileşimli faz ve zaman-hız inceleyicisi", expanded=False):
        components.html(study["explorer_html"], height=1300, scrolling=True)
    show_limitations(summary["limitations"], OL_LIMITATION_LABELS)


def show_wr_research(study):
    summary = study["summary"]
    st.subheader("Wide receiver · Combine hızının maç rotalarına aktarımı")
    st.markdown(
        "Bu çalışma Combine hız ölçümleri ile çaylak sezonundaki rota hızını "
        "karşılaştırır. Rota hızı genel oyuncu başarısı veya receiver separation değildir."
    )
    metric_columns = st.columns(3)
    metric_columns[0].metric("WR oyuncusu", f'{summary["primary_players"]}')
    metric_columns[1].metric("Gözlenen rota oyunu", f'{summary["primary_plays"]:,}')
    metric_columns[2].metric("Combine / maç hızı korelasyonu", f'{summary["raw_peak_game_correlation"]:+.3f}')
    st.caption(
        "Korelasyon betimseldir. Tracking hızlarının resmî birimi doğrulanmadığı için "
        "bu değerler birim adı olmadan karşılaştırılır."
    )

    rows = []
    for score in summary["scores"]:
        rows.append({
            "Test draft sınıfı": score["test_year"],
            "Eğitim / test oyuncusu": f'{score["train_players"]} / {score["test_players"]}',
            "Klasik MAE": score["traditional_mae"],
            "Klasik + hareket MAE": score["with_tracking_mae"],
            "MAE azalması": score["movement_mae_improvement"],
            "%95 aralık alt": score["ci_low"],
            "%95 aralık üst": score["ci_high"],
        })
    st.markdown("#### İleri draft sınıfında model karşılaştırması")
    st.dataframe(pd.DataFrame(rows).round(4), hide_index=True, width="stretch")
    st.caption(
        "2024 testinde MAE azalmış, 2025 testinde azalmamıştır; iki aralık da sıfırı kapsar. "
        "Tutarlı ek tahmin katkısı gösterilmemiştir."
    )
    st.image(study["model_chart"], caption="WR hız aktarımı: ileri yıl model sonuçları", use_container_width=True)
    show_research_source(study["digests"])

    st.markdown("#### Aynı WR draft sınıfında Combine ve rota ölçümleri")
    cohort = pd.DataFrame(study["cohort"])
    cohort["draft_year"] = pd.to_numeric(cohort["draft_year"])
    draft_years = sorted(cohort["draft_year"].dropna().astype(int).unique())
    selected_year = st.selectbox("WR draft sınıfı", draft_years, key="research_wr_draft_year")
    cohort = cohort[(cohort["nfl_position"] == "WR") & (cohort["draft_year"] == selected_year)]
    st.caption(f"{len(cohort)} oyuncu · WR pozisyonu, {selected_year} draft sınıfı")
    columns = [
        "display_name", "draft_year", "forty", "combine_peak_speed",
        "combine_early_speed", "valid_game_plays",
    ]
    if "game_peak_speed" in cohort.columns:
        columns.insert(-1, "game_peak_speed")
    else:
        st.caption("Oyuncu bazlı rota zirve hızı bu araştırma çıktısında bulunmuyor.")
    st.dataframe(
        cohort[columns].rename(columns={
            "display_name": "Oyuncu",
            "draft_year": "Draft yılı",
            "forty": "40-yard süresi",
            "combine_peak_speed": "Combine zirve hızı",
            "combine_early_speed": "Combine erken hız",
            "game_peak_speed": "Maç rota zirve hızı",
            "valid_game_plays": "Geçerli rota oyunu",
        }).round(3),
        hide_index=True,
        width="stretch",
    )
    show_limitations(summary["limitations"], WR_LIMITATION_LABELS)



MODEL_NAMES = {
    "mean": "Ortalama (referans)", "position_mean": "Pozisyon ortalaması", "ridge": "Ridge",
    "similar_k5": "Benzer 5 oyuncu (ana)", "similar_k3": "Benzer 3 oyuncu (duyarlılık)",
    "similar_k7": "Benzer 7 oyuncu (duyarlılık)",
}


def show_similarity_study(study):
    summary = study["summary"]
    st.subheader("Benzer oyuncular sonraki draft sınıfını tahmin etmeye yardımcı mı?")
    if not summary["consistent_benefit_shown"]:
        st.warning("Tutarlı tahmin faydası gösterilemedi. Benzerlik listeleri yalnızca betimseldir.")
    for name, item in summary["studies"].items():
        st.markdown(f"#### {name} · {item['target_label']}")
        for fold in item["folds"]:
            st.caption(f"Eğitim: {', '.join(map(str, fold['train_years']))} ({fold['train_players']} oyuncu) · "
                       f"Test: {fold['test_year']} ({fold['test_players']} oyuncu)")
            st.table(pd.DataFrame([{
                "Model": MODEL_NAMES[score["model"]], "MAE": f"{score['mae']:.3f}", "RMSE": f"{score['rmse']:.3f}",
                "MAE azalması": f"{score['improvement_over_mean']:+.3f}" if "ci_low" in score else "—",
                "%95 aralık": f"[{score['ci_low']:+.3f}, {score['ci_high']:+.3f}]" if "ci_low" in score else "—",
            } for score in fold["scores"]]))
    st.caption("Pozitif MAE azalması ortalamadan iyi demektir. Aralıklar eğitim ve test oyuncularını yeniden örnekler.")
    show_limitations(summary["limitations"], {})
    show_research_source({"summary": study["digest"], "veri": summary["data_version"]})


def show_research():
    if analytics.is_demo():
        st.info("Demo yalnızca kurgusal veri içerir. Gerçek oyunculara ait araştırma çıktıları "
                "bu ortamda yayınlanmaz; proje deposundaki araştırma yazılarından incelenebilir.")
        return
    try:
        studies = analytics.research_snapshot()
        similarity_results = analytics.similarity_study()
    except FileNotFoundError as exc:
        logger.warning("research_unavailable", extra={"event": "research_unavailable", "error_type": type(exc).__name__})
        st.info("Araştırma çıktıları bu kurulumda bulunmuyor.")
        return
    ol_research, wr_research, similarity_research = st.tabs(
        ["OL faz ayr\u0131\u015ft\u0131rmas\u0131", "WR h\u0131z aktar\u0131m\u0131", "Benzerlik deneyi"])
    with ol_research:
        show_ol_research(studies["ol"])
    with wr_research:
        show_wr_research(studies["wr"])
    with similarity_research:
        show_similarity_study(similarity_results)


def _fmt_pct(value):
    if value is None:
        return "Bilgi yok"
    return f"%{value * 100:.1f}".replace(".", ",")


def _fmt_decimal(value, digits=3):
    if value is None:
        return "—"
    return f"{value:.{digits}f}".replace(".", ",")


def _draft_summary(player):
    if player.get("undrafted"):
        return "Draft edilmedi"
    draft_round = player.get("draft_round")
    overall = player.get("draft_overall_pick")
    if draft_round and overall:
        return f"{draft_round}. tur · {overall}. genel sıra"
    if overall:
        return f"{overall}. genel sıra"
    return "Draft bilgisi yok"


def show_player_forecast(payload):
    data = payload["data"]
    if data.get("status") != "ok":
        st.info(data.get("message", "Bu oyuncu için tahmin bilgisi bulunamadı."))
        return

    player = data["player"]
    pre_draft = data.get("pre_draft_forecast")
    outcome = data["outcome"]
    b1 = data.get("next_season_2026_forecast")

    with st.container(border=True):
        st.markdown(f"### {player['display_name']}")
        draft_year = player.get("draft_year") or "Bilinmiyor"
        st.caption(
            f"{position_label(player.get('nfl_position'))} · {draft_year} draft sınıfı · {_draft_summary(player)}"
        )

        if pre_draft:
            mode_label = (
                "Draft öncesi 3 sezonluk gelecek tahmini"
                if pre_draft["mode"] == "forward_3_season"
                else "Draft öncesi çapraz doğrulama (OOF) tahmini"
            )
            st.markdown(f"#### {mode_label}")
            st.caption(f"Hedef: {pre_draft['target_description']}")
            models = pre_draft["models"]
            if models:
                cols = st.columns(len(models))
                for col, item in zip(cols, models):
                    short_name = "Hepsi" if item["feature_set"].startswith("Hepsi") else item["feature_set"]
                    col.metric(
                        short_name,
                        _fmt_pct(item["probability"]),
                        help=f"{item['model']} · Doğrulama AUC: {_fmt_decimal(item['validation_auc'])}",
                    )
                st.table(pd.DataFrame([{
                    "Özellik seti": item["feature_set"],
                    "Model": item["model"],
                    "Tahmin olasılığı": _fmt_pct(item["probability"]),
                    "Doğrulama AUC": _fmt_decimal(item["validation_auc"]),
                    "Brier skoru": _fmt_decimal(item["validation_brier"]),
                } for item in models]))
            st.info(pre_draft["validation_summary"])

        st.markdown("#### Gerçekleşen durum ve sonuç takvimi")
        outcome_cols = st.columns(3)
        if outcome["is_final"]:
            outcome_cols[0].metric("Gerçek sonuç", outcome["actual_label"])
            started = outcome.get("games_started_so_far")
            started_text = (
                f"{started} maç ({_fmt_pct(outcome.get('start_rate_so_far'))})"
                if started is not None else "Bilgi yok"
            )
            outcome_cols[1].metric("İlk 11 (3 sezon)", started_text)
            outcome_cols[2].metric("Sonuç takvimi", f"Belli oldu ({outcome['when_known_season']})")
        else:
            outcome_cols[0].metric("3 sezonluk kesin sonuç", outcome["actual_label"])
            started = outcome.get("games_started_so_far")
            seasons_obs = outcome.get("observed_seasons")
            so_far_text = (
                f"{started} ilk 11 / {seasons_obs} sezon ({_fmt_pct(outcome.get('start_rate_so_far'))})"
                if started is not None and seasons_obs is not None else "Bilgi yok"
            )
            outcome_cols[1].metric("Şimdiye kadar", so_far_text)
            when_season = outcome.get("when_known_season")
            outcome_cols[2].metric(
                "Ne zaman belli olacak?",
                f"{when_season} sezonu sonu" if when_season else "Bilinmiyor",
            )
        st.caption(outcome["when_known"])

        if b1:
            st.divider()
            st.markdown("#### 2026 normal sezon tahmini (B1 · ilk %25 snap)")
            st.caption(
                f"Hedef: {b1['target_description']} · "
                f"2025 çaylak verisi: {b1['rookie_snaps']} snap, {b1['rookie_games']} maç"
            )
            b1_models = b1["models"]
            if b1_models:
                b1_cols = st.columns(len(b1_models))
                for col, item in zip(b1_cols, b1_models):
                    col.metric(item["feature_set"], _fmt_pct(item["probability"]))
                st.table(pd.DataFrame([{
                    "Özellik seti": item["feature_set"],
                    "Model": item["model"],
                    "2026 olasılığı": _fmt_pct(item["probability"]),
                    "Doğrulama AUC": _fmt_decimal(item["validation_auc"]),
                    "Brier skoru": _fmt_decimal(item["validation_brier"]),
                } for item in b1_models]))
            st.caption(b1["validation_summary"])
            st.caption(f"Sonuç takvimi: {b1['when_known']}")

        st.caption(f"Uyarı: {data['disclaimer']}")
        show_research_source(data["digests"])


def show_forecast():
    if analytics.is_demo():
        st.info(
            "Kurgusal demo verisinde tahmin sonuçları bulunmaz. Tahmin sekmesi yalnızca "
            "gerçek yarışma verisiyle üretilmiş, manifest doğrulamalı çıktılarla çalışır."
        )
        return
    try:
        snapshot = analytics.forecast_snapshot()
    except FileNotFoundError as exc:
        logger.warning("forecast_unavailable", extra={"event": "forecast_unavailable", "error_type": type(exc).__name__})
        st.info("Tahmin çıktıları bu kurulumda bulunmuyor. Model çıktıları üretildiğinde bu sekme otomatik açılır.")
        return
    except ValueError as exc:
        logger.warning("forecast_manifest_failed", extra={"event": "forecast_manifest_failed", "error_type": type(exc).__name__})
        st.error("Tahmin dosyaları manifestteki SHA-256 doğrulamasından geçemedi; doğrulanamayan tahmin verisi gösterilmiyor.")
        return

    st.subheader("Oyuncu tahminleri")
    st.warning(analytics.FORECAST_DISCLAIMER)
    st.caption(
        "Uygulama içinde model eğitilmez; önceden üretilmiş ve SHA-256 manifestiyle doğrulanan CSV çıktıları salt okunur okunur."
    )
    search_col, year_col = st.columns([3, 1])
    with search_col:
        query_text = st.text_input(
            "Tahmin için oyuncu ara",
            placeholder="Oyuncu adı veya kimliği (ör. Will Campbell, Joe Alt, Will Anderson)",
            key="forecast_search",
        )
    with year_col:
        year_choice = st.selectbox("Draft sınıfı", ["Tümü", 2025, 2024, 2023], key="forecast_draft_year")

    matches = analytics.forecast_players(
        search=query_text,
        draft_year=None if year_choice == "Tümü" else int(year_choice),
        snapshot=snapshot,
    )
    if not matches:
        st.info("Bu arama veya draft sınıfı için tahmin kaydı bulunamadı.")
        return

    options = {
        f"{row['display_name']} · {row['nfl_position'] or '—'} · {row['draft_year'] or '—'} · #{row['nfl_id']}": row["nfl_id"]
        for row in matches
    }
    st.caption(f"{len(matches)} oyuncu · Draft ana model olasılığına göre sıralı")
    selected_label = st.selectbox("Oyuncu seç", list(options), key="forecast_selected_player")
    payload = analytics.player_forecast(options[selected_label], snapshot=snapshot)
    show_player_forecast(payload)


def _render_percentile_chart(dimensions: list[dict]) -> bytes | None:
    measured = [d for d in dimensions if d.get("position_percentile") is not None]
    if not measured:
        return None
    measured = sorted(measured, key=lambda d: d["position_percentile"])
    labels = [d["label"] for d in measured]
    vals = [d["position_percentile"] for d in measured]
    colors = ["#d9534f" if d["status"] == "Gelişime Açık" else ("#00b894" if d["status"] == "Güçlü" else "#257de0")
              for d in measured]
    fig, ax = plt.subplots(figsize=(6.8, max(2.8, 0.36 * len(measured) + 1.0)))
    ax.barh(labels, vals, color=colors, height=0.6)
    ax.axvline(50.0, color="#666666", linestyle="--", lw=1.0, label="Pozisyon medyanı (%50)")
    for i, v in enumerate(vals):
        ax.text(min(99.0, v + 1.5), i, f"%{v:.0f}", va="center", fontsize=8)
    ax.set_xlim(0, 108)
    ax.set_xlabel("Pozisyon grubu içi yüzdelik (yüksek = daha iyi)")
    ax.set_title("Pozisyona Göre Güçlü & Gelişime Açık Özellik Profili")
    ax.legend(loc="lower right", fontsize=8)
    ax.grid(axis="x", linestyle="-", color="#e6e6e6", lw=0.6)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=140, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def _render_progression_chart(prog: list[dict]) -> bytes | None:
    if len(prog) < 2:
        return None
    df = pd.DataFrame(prog)
    fig, ax = plt.subplots(figsize=(5.6, 2.8))
    ax.plot(df["season"], df["snaps_per_game"], color="#257de0", marker="o", lw=2.2, ms=6)
    for _, row in df.iterrows():
        ax.text(row["season"], row["snaps_per_game"] + 0.8, f"{row['snaps_per_game']:.1f}",
                ha="center", fontsize=8)
    ax.set_xticks(df["season"].tolist())
    ax.set_xlabel("Normal Sezon")
    ax.set_ylabel("Maç Başına Snap")
    ax.set_title("Sezonlar Arası Rol / Süre Gelişimi")
    ax.grid(True, linestyle="-", color="#e6e6e6", lw=0.6)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=140, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def show_development():
    if analytics.is_demo():
        st.info(
            "Kurgusal demo verisinde oyuncu gelişim takibi ve antrenman reçetesi gösterilmez. "
            "Gerçek NFL verisi yüklendiğinde bu sekme otomatik açılır."
        )
        return
    st.subheader("Oyuncu Gelişim Takibi, Eksik Analizi & Antrenman Reçetesi")
    st.caption(
        "Her oyuncunun pozisyon grubundaki kalıcı ilk 11 medyanına göre güçlü/zayıf yönlerini, "
        "beklenen kırılma dönemini ve kişiselleştirilmiş antrenman drillerini inceler."
    )
    try:
        filter_data = analytics.player_filter_options()["data"]
        pos_opts = ["Tümü"] + [r["nfl_position"] for r in filter_data.get("positions", []) if r.get("nfl_position")]
        year_opts = ["Tümü"] + [r["draft_year"] for r in filter_data.get("draft_years", []) if r.get("draft_year")]
    except Exception:
        pos_opts = ["Tümü"]
        year_opts = ["Tümü"]

    c1, c2, c3 = st.columns([2, 1, 1])
    with c1:
        dev_search = st.text_input(
            "Gelişim analizi için oyuncu ara",
            placeholder="Örn. Will Campbell, Will Anderson, Malik Nabers...",
            key="dev_search",
        )
    with c2:
        dev_pos = st.selectbox(
            "Pozisyon", pos_opts,
            format_func=lambda v: "Tümü" if v == "Tümü" else position_label(v),
            key="dev_pos",
        )
    with c3:
        dev_year = st.selectbox("Draft yılı", year_opts, key="dev_year")

    try:
        matches = analytics.player_directory(
            search=dev_search,
            position=None if dev_pos == "Tümü" else dev_pos,
            draft_year=None if dev_year == "Tümü" else int(dev_year),
            limit=100,
            offset=0,
            paginated=True,
        )["data"]["rows"]
    except Exception as exc:
        logger.warning("dev_directory_failed", extra={"event": "dev_directory_failed", "error_type": type(exc).__name__})
        st.info("Oyuncu listesi şu anda yüklenemedi.")
        return

    if not matches:
        st.info("Bu arama ve filtre için oyuncu bulunamadı.")
        return

    options = {
        f"{r['display_name']} · {r['nfl_position'] or '—'} · {r['draft_year'] or '—'} · #{r['nfl_id']}": r["nfl_id"]
        for r in matches
    }
    selected_label = st.selectbox("Oyuncu seç", list(options), key="dev_selected_player")
    nfl_id = options[selected_label]

    try:
        base_payload = analytics.player_development(nfl_id)
    except (FileNotFoundError, ValueError) as exc:
        logger.warning("dev_load_failed", extra={"event": "dev_load_failed", "error_type": type(exc).__name__})
        st.error("Gelişim dosyaları doğrulanamadı veya okunamadı.")
        return
    except Exception as exc:
        logger.warning("dev_unexpected_failed", extra={"event": "dev_unexpected_failed", "error_type": type(exc).__name__})
        st.info("Bu oyuncu için gelişim verisi hesaplanamadı.")
        return

    data = base_payload["data"]
    if data.get("status") != "ok":
        st.info("Seçili oyuncu için gelişim verisi bulunamadı.")
        return

    p = data["player"]
    r = data["readiness"]
    tl = data["development_timeline"]
    st.markdown(f"### {p['display_name']} ({p['position_label']} · {p['draft_year'] or '—'} Sınıfı)")
    kpi = st.columns(4)
    kpi[0].metric("Hazırlık Skoru", _fmt_decimal(r["current_score"], 1))
    kpi[1].metric("Starter Medyan Hedefi", _fmt_decimal(r["starter_target_score"], 1))
    kpi[2].metric("Gelişim Evresi", tl["stage"])
    kpi[3].metric(
        "İlk 11 Başlama Oranı",
        _fmt_pct(p["start_rate"]) if p["start_rate"] is not None else "Bilgi yok",
    )

    st.info(f"**Ne zaman gelişir?** {tl['when_develops']}")
    st.caption(f"Sezonlar arası eğilim: {tl['yoy_summary']}")

    st.divider()
    col_str, col_weak = st.columns(2)
    with col_str:
        st.markdown("#### Güçlü Yönler (Pozisyon Üst Grubu)")
        if data["strengths"]:
            for item in data["strengths"]:
                st.markdown(
                    f"- **{item['label']}**: `{item['display_value']}` "
                    f"(Pozisyon içinde **%{item['position_percentile']:.0f}.** yüzdelik · "
                    f"Starter medyanı: `{item['display_starter_median']}`)"
                )
        else:
            st.caption("Belirgin üst yüzdelikte ölçülen özellik yok veya veri sınırlı.")
    with col_weak:
        st.markdown("#### Gelişime Açık / Eksik Özellikler")
        if data["weaknesses"]:
            for item in data["weaknesses"]:
                st.markdown(
                    f"- **{item['label']}**: `{item['display_value']}` "
                    f"(Pozisyon içinde **%{item['position_percentile']:.0f}.** yüzdelik · "
                    f"Hedef starter medyanı: `{item['display_starter_median']}`)"
                )
        else:
            st.caption("Seçili metriklerde belirgin eksik alan saptanmadı.")

    pct_png = _render_percentile_chart(data["dimensions"])
    if pct_png:
        st.image(pct_png)

    if data["season_progression"]:
        st.divider()
        st.markdown("#### Sezonluk Gelişim Takibi (Normal Sezon)")
        prog_df = pd.DataFrame(data["season_progression"]).rename(columns={
            "season": "Sezon", "games": "Maç", "snaps": "Snap", "snaps_per_game": "Maç/Snap",
        })
        st.dataframe(prog_df, hide_index=True, width="stretch")
        prog_png = _render_progression_chart(data["season_progression"])
        if prog_png:
            st.image(prog_png)

    st.divider()
    st.markdown("#### Kişiselleştirilmiş Antrenman & Saha Drili Reçetesi")
    if data["training_plan"]:
        for idx, card in enumerate(data["training_plan"], start=1):
            gain_txt = f"+{card['estimated_gain_pp']:.1f} puan etki" if card["estimated_gain_pp"] > 0 else "Dengeleyici gelişim"
            with st.expander(
                f"{idx}. {card['focus_area']} ({card['metric_label']}: {card['current_display']} → {card['target_display']} · {gain_txt})",
                expanded=(idx == 1),
            ):
                st.caption(card["why_it_matters"])
                for drill in card["drills"]:
                    st.markdown(f"- {drill}")
    else:
        st.success("Oyuncunun ölçülen tüm temel özellikleri pozisyon starter medyanının üzerinde.")

    st.divider()
    st.markdown("#### Etkileşimli 'What-If' Gelişim Simülatörü")
    st.caption(
        "Aşağıdaki kaydırıcılarla oyuncunun zayıf özelliklerini geliştirip hazırlık skorunun "
        "nasıl değişeceğini simüle edin."
    )
    sim_candidates = [d for d in data["dimensions"] if d["value"] is not None][:6]
    adjustments = {}
    if sim_candidates:
        preset = st.checkbox(
            "Tüm zayıf özellikleri starter medyanına çek",
            value=False,
            key=f"dev_preset_{nfl_id}",
        )
        s_cols = st.columns(2)
        for idx, d in enumerate(sim_candidates):
            cur = float(d["value"])
            st_med = float(d["starter_median"]) if d["starter_median"] is not None else cur
            span = max(abs(cur) * 0.5, abs(st_med - cur) * 1.5, 0.2 if abs(cur) < 5 else 5.0)
            lo = round(min(cur, st_med) - span, 3)
            hi = round(max(cur, st_med) + span, 3)
            if not d["higher_is_better"] and lo < 0 and cur >= 0:
                lo = 0.0
            default_val = st_med if (preset and d["status"] == "Gelişime Açık") else cur
            default_val = min(hi, max(lo, default_val))
            with s_cols[idx % 2]:
                chosen = st.slider(
                    f"{d['label']} ({d['unit'] or 'değer'})",
                    min_value=float(lo),
                    max_value=float(hi),
                    value=float(default_val),
                    step=max(0.005, round((hi - lo) / 40.0, 4)),
                    key=f"dev_slider_{nfl_id}_{d['key']}_{int(preset)}",
                )
            if abs(chosen - cur) > 1e-6:
                adjustments[d["key"]] = chosen

        sim_payload = analytics.player_development(nfl_id, adjustments=adjustments)["data"] if adjustments else data
        wi = sim_payload["what_if"]
        sc_cols = st.columns(3)
        sc_cols[0].metric("Mevcut Hazırlık Skoru", _fmt_decimal(wi["baseline_score"], 1))
        sc_cols[1].metric(
            "Simüle Edilen Skor",
            _fmt_decimal(wi["custom_simulated_score"], 1),
            delta=f"{wi['custom_gain_pp']:+.1f} puan",
        )
        sc_cols[2].metric(
            "Tüm Eksikler Giderilirse",
            _fmt_decimal(wi["all_weaknesses_to_starter_score"], 1),
            delta=f"{wi['all_weaknesses_gain_pp']:+.1f} puan",
        )
    st.caption(f"Bilimsel uyarı: {data['disclaimer']}")


st.set_page_config(page_title="NFL Veri Asistanı", page_icon="🏈", layout="wide")
st.title("🏈 NFL Veri Asistanı")
if analytics.is_demo():
    st.warning(analytics.DEMO_NOTE)
    st.caption("Kurgusal örnek veri • Tanıtım ortamı • MVP 0.1")
else:
    st.caption("Yalnızca yerel dataset • Gözlenen veriler ve kaynaklı analiz • MVP 0.1")
if not DB.exists():
    st.info("Oyuncu analizi i\u00e7in \u00f6nce `python -m pipelines.ingest` \u00e7al\u0131\u015ft\u0131r\u0131n. Ara\u015ft\u0131rma ve tahmin sonu\u00e7lar\u0131 manifestlerden g\u00f6r\u00fcnt\u00fclenebilir.")
    research, forecast = st.tabs(["Ara\u015ft\u0131rma", "Tahmin"])
    with research:
        show_research()
    with forecast:
        show_forecast()
    st.stop()

players, development, forecast, research, chat, coverage = st.tabs(
    ["Oyuncu analizi", "Gelişim & Antrenman", "Tahmin", "Araştırma", "Sohbet", "Veri kapsamı"]
)
with research:
    show_research()
with coverage:
    summary = analytics.dataset_summary()
    st.warning(analytics.COVERAGE_NOTE)
    provenance = summary.get("provenance")
    if provenance:
        version = provenance.get("data_version")
        st.caption(
            f"Kaynak: {provenance.get('source') or 'Bilgi yok'} "
            f"· Yükleme (UTC): {provenance.get('loaded_at_utc') or 'Bilgi yok'} "
            f"· Veri sürümü (SHA-256): {version[:12] if version else 'Bilgi yok'}"
        )
        st.caption("Veri kalite raporu: data/curated/quality_report.json")
    st.dataframe(summary["data"]["seasons"], hide_index=True)
    st.dataframe(summary["data"]["coverage"], hide_index=True)
with players:
    st.subheader("Oyuncu bul ve karşılaştır")
    st.caption("Oyuncu ara, listeye ekle ve aynı sezon ile maç türündeki kayıtları karşılaştır.")
    options = analytics.player_filter_options()["data"]
    filter_cols = st.columns([3, 1, 1, 1])
    with filter_cols[0]:
        search = st.text_input("Oyuncu veya takım ara", placeholder="İsim, takım kodu veya adı")
    with filter_cols[1]:
        positions = [row["nfl_position"] for row in options["positions"]]
        position = st.selectbox("Pozisyon", ["Tümü"] + positions,
                                format_func=lambda value: "Tümü" if value == "Tümü" else position_label(value))
    with filter_cols[2]:
        teams = [row["team_abbr"] for row in options.get("teams", [])]
        team = st.selectbox("Takım", ["Tümü"] + teams,
                            format_func=lambda value: "Tümü" if value == "Tümü" else team_label(value))
    with filter_cols[3]:
        seasons = sorted({r["season"] for r in analytics.dataset_summary()["data"]["seasons"]}, reverse=True)
        season = st.selectbox("Sezon", seasons, index=0) if seasons else None
    page_size = 100
    query_args = (search, None if position == "Tümü" else position)
    team_filter = {} if team == "Tümü" else {"team": team}
    first_page = analytics.player_directory(*query_args, limit=page_size, offset=0,
                                             paginated=True, **team_filter)["data"]
    total = first_page["total"]
    page_count = max(1, (total + page_size - 1) // page_size)
    page = st.number_input("Oyuncu listesi · sayfa", min_value=1, max_value=page_count, value=1, step=1)
    directory = first_page if page == 1 else analytics.player_directory(
        *query_args, limit=page_size, offset=(page - 1) * page_size,
        paginated=True, **team_filter,
    )["data"]
    matches = directory["rows"]
    selected_ids = st.session_state.setdefault("selected_player_ids", [])
    selected_records = st.session_state.setdefault("selected_player_records", {})
    selected_records.update({player["nfl_id"]: player for player in matches})
    by_id = selected_records
    if matches:
        st.caption(f"{total} oyuncu · Sayfa {page}/{page_count} · Bu sayfadan en fazla 10 oyuncu seç")
        st.dataframe(pd.DataFrame(matches)[["display_name", "teams", "nfl_position", "draft_year"]].rename(columns={
            "display_name": "Oyuncu", "teams": "Kayıtlı takımlar",
            "nfl_position": "Pozisyon", "draft_year": "Draft yılı",
        }), hide_index=True, width="stretch")
        player_options = {
            f'{player["display_name"]} · {player["nfl_position"]} · {player["draft_year"]} · #{player["nfl_id"]}': player["nfl_id"]
            for player in matches
        }
        widget_key = f"player_selection:{search.strip().casefold()}:{position}:{team}:{page}"
        page_defaults = [label for label, player_id in player_options.items() if player_id in selected_ids]
        if widget_key not in st.session_state:
            st.session_state[widget_key] = page_defaults
        selected_labels = st.multiselect("Kar\u015f\u0131la\u015ft\u0131r\u0131lacak oyuncular", list(player_options),
                                         max_selections=10, key=widget_key)
        page_selected = [player_options[label] for label in selected_labels]
        current_page_ids = {player["nfl_id"] for player in matches}
        selected_ids = [player_id for player_id in selected_ids if player_id not in current_page_ids]
        remaining_slots = max(0, 10 - len(selected_ids))
        if len(page_selected) > remaining_slots:
            st.warning("Karşılaştırma listesinde en fazla 10 oyuncu olabilir.")
        selected_ids.extend(page_selected[:remaining_slots])
        st.session_state.selected_player_ids = selected_ids
        selected = list(selected_ids)
        selected_players = [by_id[player_id] for player_id in selected if player_id in by_id]
    else:
        selected = list(selected_ids)
        selected_players = [by_id[player_id] for player_id in selected if player_id in by_id]
        st.info("Oyuncu bulunamad\u0131. Arama veya filtreleri de\u011fi\u015ftir.")
    if selected:
        active = [player_id for player_id in selected
                  if position == "Tümü" or by_id[player_id]["nfl_position"] == position]
        if len(active) < len(selected):
            st.info("Pozisyon filtresiyle eşleşmeyen seçili oyuncular listede korunur; aşağıdaki sonuçlara katılmaz.")
        if not active:
            st.info("Bu pozisyonda seçili oyuncu yok.")
        else:
            season_type = st.selectbox("Maç türü", list(SEASON_TYPES), format_func=SEASON_TYPES.get)
            with st.spinner("Sezon verileri hazırlanıyor..."):
                payload = analytics.player_performance(active, season=season, season_type=season_type)
            rows = [row for row in payload["data"] if team == "Tümü" or row["team_abbr"] == team]
            st.caption(f"Bağlam: {season} · {SEASON_TYPES[season_type]} · "
                       f"{'Tüm takımlar' if team == 'Tümü' else team_label(team)}")
            if rows:
                show_comparisons(rows)
                with st.expander("Sezon kayıtları ve metrik açıklamaları"):
                    show_performance(payload, rows)
                    for label in ("games", "pressure_allowed_rate", "receiving_yards",
                                  "rushing_yards", "sacks", "tackles"):
                        st.caption(payload["metric_definitions"][label])
            else:
                st.info("Seçilen sezon, maç türü ve takım için kayıt bulunamadı. Filtreleri değiştir.")
        st.divider()
        st.subheader("Oyuncu profilleri")
        for player_id in selected:
            show_profile(player_id, by_id[player_id], expanded=len(selected) == 1)
    else:
        st.info("Karşılaştırmaya başlamak için arama sonucundan bir oyuncu ekle.")
with forecast:
    show_forecast()
with development:
    show_development()
def _load_all_players(search="", position=None, draft_year=None):
    rows = []
    offset = 0
    total = 0
    while True:
        page = analytics.player_directory(
            search=search,
            position=position,
            draft_year=draft_year,
            limit=250,
            offset=offset,
            paginated=True,
        )["data"]
        batch = page["rows"]
        total = page["total"]
        rows.extend(batch)
        if not batch or len(rows) >= total:
            break
        offset += len(batch)
    return rows, total


def _filter_roster_rows(rows, search_text):
    term = search_text.strip().casefold()
    if not term:
        return rows
    return [
        p for p in rows
        if term in (
            f"{p.get('display_name', '')} {p.get('nfl_position', '')} "
            f"{p.get('teams', '')} {p.get('draft_year', '')}"
        ).casefold()
    ]


def _player_option_label(player):
    return f"{player['display_name']} · {player['nfl_position']} · {player['teams']} · {player['draft_year']}"


def _render_chat_player_picker(side_key, title, placeholder, all_rows, by_label):
    st.markdown(f"**{title}**")
    search_val = st.text_input(
        f"{title} ara",
        placeholder=placeholder,
        key=f"chat_search_{side_key}",
        label_visibility="collapsed",
    )
    filtered = _filter_roster_rows(all_rows, search_val)
    filtered_labels = [_player_option_label(p) for p in filtered]

    select_key = f"chat_select_{side_key}"
    pending_key = f"chat_pending_select_{side_key}"
    if pending_key in st.session_state:
        st.session_state[select_key] = st.session_state.pop(pending_key)

    current_val = st.session_state.get(select_key)
    empty_label = "— Oyuncu seçin —"
    options = [empty_label]
    if current_val and current_val in by_label and current_val not in filtered_labels:
        options.append(current_val)
    options.extend(filtered_labels)
    if current_val not in options:
        st.session_state[select_key] = empty_label

    chosen_label = st.selectbox(
        f"{title} seçimi",
        options=options,
        key=select_key,
        label_visibility="collapsed",
    )

    st.caption(f"Liste: {len(filtered)} / {len(all_rows)} oyuncu (satıra tıklayarak da seçebilirsiniz)")
    if filtered:
        df = pd.DataFrame(filtered)[["display_name", "nfl_position", "teams", "draft_year"]].rename(columns={
            "display_name": "Oyuncu",
            "nfl_position": "Poz.",
            "teams": "Takım",
            "draft_year": "Draft",
        })
        event = st.dataframe(
            df,
            hide_index=True,
            width="stretch",
            height=240,
            on_select="rerun",
            selection_mode="single-row",
            key=f"chat_table_{side_key}",
        )
        selected_rows = []
        if event is not None and getattr(event, "selection", None) is not None:
            selected_rows = list(getattr(event.selection, "rows", []) or [])
        last_clicked_key = f"chat_table_last_{side_key}"
        if selected_rows:
            row_idx = selected_rows[0]
            if 0 <= row_idx < len(filtered):
                clicked_label = _player_option_label(filtered[row_idx])
                if st.session_state.get(last_clicked_key) != clicked_label:
                    st.session_state[last_clicked_key] = clicked_label
                    if chosen_label != clicked_label:
                        st.session_state[pending_key] = clicked_label
                        st.rerun()
        else:
            st.session_state[last_clicked_key] = None
    else:
        st.info("Aramaya uyan oyuncu bulunamadı.")

    return by_label.get(chosen_label)


with chat:
    st.caption("Sohbet, yapılandırılmış bir LLM bağlantısı gerektirir. Aşağıdaki karşılaştırma panelinden tüm veri setindeki oyuncuları arayıp karşılıklı seçebilirsiniz.")
    if not provider_configured():
        st.info("Bu ortamda sohbet sağlayıcısı yapılandırılmamış; diğer sekmeler kullanılabilir.")
    else:
        with st.expander("LLM sağlayıcı ve kota durumu (otomatik geçiş)", expanded=False):
            for status_row in provider_status_summary(configured_providers()):
                badge = "Hazır" if status_row["available"] else f"Beklemede ({status_row['status']})"
                st.markdown(
                    f"- **{status_row['label']}** (`{status_row['model']}`): **{badge}** · "
                    f"Dakika: `{status_row['rpm_used']}/{status_row['rpm_limit']}` · "
                    f"Günlük token: `{status_row['tokens_used']:,}/{status_row['daily_token_limit']:,}`"
                )

    all_roster_rows, all_roster_total = _load_all_players()
    roster_by_label = {_player_option_label(p): p for p in all_roster_rows}

    with st.container(border=True):
        st.subheader(f"Oyuncu Karşılaştırma Paneli ({all_roster_total} oyuncu)")
        st.caption("Sol ve sağ taraftan isim, pozisyon veya takım arayarak iki oyuncu seçin; tabloda satıra tıklayarak da seçim yapabilirsiniz.")
        side_a_col, side_b_col = st.columns(2, gap="large")
        with side_a_col:
            player_a = _render_chat_player_picker(
                "a",
                "1. Oyuncu (Oyuncu A)",
                "1. oyuncuyu ara (ör. C.J. Stroud, QB, HOU)",
                all_roster_rows,
                roster_by_label,
            )
        with side_b_col:
            player_b = _render_chat_player_picker(
                "b",
                "2. Oyuncu (Karşı Taraf · Oyuncu B)",
                "2. oyuncuyu ara (ör. Bryce Young, QB, CAR)",
                all_roster_rows,
                roster_by_label,
            )

        st.divider()
        chat_seasons = sorted({r["season"] for r in analytics.dataset_summary()["data"]["seasons"]}, reverse=True)
        ctrl_col1, ctrl_col2, ctrl_col3, ctrl_col4 = st.columns([1.2, 1.2, 1.8, 1.5])
        with ctrl_col1:
            chat_season_choice = st.selectbox(
                "Sezon",
                ["Tüm sezonlar"] + chat_seasons,
                key="chat_prompt_season",
            )
        with ctrl_col2:
            chat_stype_choice = st.selectbox(
                "Maç türü",
                list(SEASON_TYPES),
                format_func=SEASON_TYPES.get,
                key="chat_prompt_season_type",
            )
        season_phrase = (
            f"{chat_season_choice} {SEASON_TYPES[chat_stype_choice].lower()}unda"
            if chat_season_choice != "Tüm sezonlar"
            else f"aynı sezon ve {SEASON_TYPES[chat_stype_choice].lower()} türünde"
        )

        if player_a and player_b:
            st.markdown(
                f"**Seçilen eşleşme:** `{player_a['display_name']}` ({player_a['nfl_position']}, {player_a['teams']}) "
                f"**VS** `{player_b['display_name']}` ({player_b['nfl_position']}, {player_b['teams']})"
            )
            a_ref = f"{player_a['display_name']} (nfl_id: {player_a['nfl_id']})"
            b_ref = f"{player_b['display_name']} (nfl_id: {player_b['nfl_id']})"
            with ctrl_col3:
                st.write("")
                if st.button("İki oyuncuyu karşılaştır", key="chat_btn_compare_selected", type="primary", width="stretch"):
                    st.session_state.pending_chat_example = (
                        f"{a_ref} ve {b_ref} oyuncularını "
                        f"{season_phrase} performans ve temel metrikler açısından karşılaştır."
                    )
            with ctrl_col4:
                st.write("")
                if st.button("Combine & profil karşılaştır", key="chat_btn_profile_selected", width="stretch"):
                    st.session_state.pending_chat_example = (
                        f"{a_ref} ve {b_ref} oyuncularının "
                        "Combine ölçümlerini ve profillerini karşılaştır."
                    )
        elif player_a or player_b:
            single_player = player_a or player_b
            single_ref = f"{single_player['display_name']} (nfl_id: {single_player['nfl_id']})"
            st.markdown(
                f"**Seçili oyuncu:** `{single_player['display_name']}` ({single_player['nfl_position']}, {single_player['teams']}) "
                "· Karşılaştırmak için diğer taraftan ikinci bir oyuncu daha seçebilirsiniz."
            )
            with ctrl_col3:
                st.write("")
                if st.button("Seçili oyuncuyu analiz et", key="chat_btn_analyze_selected", type="primary", width="stretch"):
                    st.session_state.pending_chat_example = (
                        f"{single_ref} için {season_phrase} performansını ve profilini özetle."
                    )
            with ctrl_col4:
                st.write("")
                if st.button("Benzer oyuncuları sor", key="chat_btn_similar_selected", width="stretch"):
                    st.session_state.pending_chat_example = (
                        f"{single_ref} ile Combine ölçümleri en benzer oyuncuları ve farklarını özetle."
                    )
        else:
            st.info("Karşılaştırma başlatmak için yukarıdaki iki listeden birer oyuncu seçin.")

    action_col1, action_col2 = st.columns([1, 5])
    with action_col1:
        if st.button("Konuşmayı temizle", key="chat_clear_btn"):
            st.session_state.messages = []
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if st.session_state.messages:
        transcript = "\n\n".join(
            f"## {'Kullanıcı' if m['role'] == 'user' else 'Asistan'}\n\n{m['content']}"
            for m in st.session_state.messages
        )
        with action_col2:
            st.download_button("Konuşmayı indir", transcript, file_name="nfl_analiz.md", mime="text/markdown")

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            show_evidence(message.get("evidence"))

    st.caption("Hızlı örnek sorular")
    example_columns = st.columns(3)
    if player_a and player_b:
        compare_prompt = (
            f"{player_a['display_name']} ve {player_b['display_name']} "
            "oyuncularını aynı sezon ve maç türünde karşılaştır."
        )
    elif player_a or player_b:
        single_player = player_a or player_b
        compare_prompt = (
            f"{single_player['display_name']} oyuncusunun profilini, Combine ölçümlerini "
            "ve sezon performansını özetle."
        )
    elif len(all_roster_rows) >= 2:
        compare_prompt = (
            f"{all_roster_rows[0]['display_name']} ve {all_roster_rows[1]['display_name']} "
            "oyuncularını aynı sezon ve maç türünde karşılaştır."
        )
    else:
        compare_prompt = "Dataset içindeki en çok maça çıkan oyuncuları listele."

    examples = [
        ("Veri kapsamı", "Dataset hangi sezonları ve maç türlerini içeriyor?"),
        ("Oyuncu karşılaştır" if not ((player_a and not player_b) or (player_b and not player_a)) else "Seçili oyuncu özeti", compare_prompt),
        ("Kanıt sınırı", "Üçüncü hakta 3–6 yard mesafede hangi rota daha çok first down kazandırıyor?"),
    ]
    for column, (label, prompt) in zip(example_columns, examples):
        if column.button(label, key=f"chat_example_{label}"):
            st.session_state.pending_chat_example = prompt
    question = st.chat_input("Dataset hakkında bir soru sorun", max_chars=4000)
    if st.session_state.get("pending_chat_example"):
        question = st.session_state.pop("pending_chat_example")
    if question:
        history = st.session_state.messages[-12:]
        with st.chat_message("user"):
            st.markdown(question)
        try:
            with st.spinner("Veriler inceleniyor..."):
                client_id = st.session_state.setdefault("client_id", f"ui:{uuid.uuid4()}")
                response = answer(question, history, client_id=client_id)
            st.session_state.messages.extend([{"role": "user", "content": question},
                                              {"role": "assistant", "content": response["answer"],
                                               "evidence": response["evidence"],
                                               "provider": response.get("provider"),
                                               "failover_note": response.get("failover_note")}])
            with st.chat_message("assistant"):
                if response.get("provider"):
                    st.caption(
                        f"Sağlayıcı: {response['provider']} (`{response.get('model', '')}`)"
                        + (f" · Otomatik geçiş: {response['failover_note']}" if response.get("failover_note") else "")
                    )
                st.markdown(response["answer"])
                show_evidence(response["evidence"])
        except LimitExceeded as exc:
            logger.warning("chat_limited", extra={"event": "chat_limited", "error_type": "LimitExceeded"})
            st.warning(str(exc))
        except Exception as exc:
            logger.error("chat_ui_failed", extra={"event": "chat_ui_failed", "error_type": type(exc).__name__})
            st.error("Sohbet tamamlanamadı. Bağlantı ayarlarını kontrol edip tekrar deneyin.")
