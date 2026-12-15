import csv
import hashlib
import io
import json
import logging
import sys
from copy import deepcopy
from functools import lru_cache
from typing import Any

import duckdb

from app import development, similarity
from app.config import DB, ROOT

logger = logging.getLogger("nfl")


@lru_cache(maxsize=128)
def _cached_query(database: str, version: tuple[int, int], sql: str, params_json: str):
    """Cache read-only results by database identity and on-disk version."""
    del version  # Included in the LRU key; intentionally not used in SQL.
    with duckdb.connect(database, read_only=True) as con:
        cursor = con.execute(sql, json.loads(params_json))
        columns = [c[0] for c in cursor.description]
        return tuple(dict(zip(columns, row)) for row in cursor.fetchall())

COVERAGE_NOTE = (
    "Sonuçlar yalnızca dataset içindeki oyuncu ve oyun kayıtlarını kapsar; "
    "tam takım kadrosu veya bütün maç performansı olarak yorumlanmamalıdır. "
    "Tracking dosyaları bu sürümün sorgu katmanına henüz dahil değildir."
)


def query(sql, params=None):
    if not DB.exists():
        raise FileNotFoundError("Veritabanı hazır değil. Önce veri kurulumunu çalıştırın.")
    try:
        stat = DB.stat()
        version = (stat.st_mtime_ns, stat.st_size)
        return list(deepcopy(_cached_query(str(DB.resolve()), version, sql, json.dumps(params or [], default=str))))
    except Exception as exc:
        logger.error("analytics_query_failed", extra={"event": "analytics_query_failed", "error_type": type(exc).__name__})
        raise


DEMO_NOTE = (
    "DEMO: Bütün oyuncu, takım, maç ve ölçümler kurgusaldır; gerçek NFL verisi değildir."
)


def _catalog():
    path = DB.parent / "catalog.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def is_demo():
    """Decided by the loaded database's own catalog, not by an environment flag."""
    return DB.exists() and _catalog().get("demo") is True


def result(data, sources):
    demo = is_demo()
    return {"data": data, "sources": sources,
            "coverage_notes": ([DEMO_NOTE] if demo else []) + [COVERAGE_NOTE],
            "kind": "synthetic_demo" if demo else "observed", "model_version": None}


def dataset_summary():
    payload = result({
        "players": query("SELECT count(*) AS count, min(draft_year) AS first_draft, max(draft_year) AS last_draft FROM players"),
        "seasons": query("SELECT season, season_type, count(*) AS games FROM games GROUP BY season, season_type ORDER BY season, season_type"),
        "coverage": query("SELECT * FROM team_season_coverage ORDER BY season, team_abbr"),
    }, ["players", "games", "player_play"])
    info = _catalog()
    payload["provenance"] = None
    if info:
        payload["provenance"] = {
            key: info.get(key) for key in ("source", "loaded_at_utc", "data_version", "seasons")
        }
    return payload


def search_players(name):
    # Literal substring matching, with parameter binding.
    return result(query(
        "SELECT nfl_id, display_name, nfl_position, draft_year FROM players "
        "WHERE contains(lower(display_name), lower(?)) ORDER BY display_name LIMIT 25", [name]
    ), ["players"])


def player_filter_options():
    return result({
        "positions": query("SELECT DISTINCT nfl_position FROM players WHERE nfl_position IS NOT NULL ORDER BY nfl_position"),
        "draft_years": query("SELECT DISTINCT draft_year FROM players WHERE draft_year IS NOT NULL ORDER BY draft_year DESC"),
        "teams": query("SELECT DISTINCT team_abbr FROM player_play WHERE team_abbr IS NOT NULL ORDER BY team_abbr"),
    }, ["players", "player_play"])


def player_directory(search="", position=None, draft_year=None, limit=100, offset=0, team=None, paginated=False):
    if limit < 1 or limit > 250 or offset < 0:
        raise ValueError("Sayfa boyutu 1–250, başlangıç değeri sıfır veya üzeri olmalıdır.")
    filters = []
    params = []
    if search.strip():
        filters.append("(contains(lower(p.display_name), lower(?)) OR contains(lower(coalesce(t.teams, '')), lower(?)))")
        params.extend([search.strip(), search.strip()])
    if position:
        filters.append("p.nfl_position = ?")
        params.append(position)
    if draft_year is not None:
        filters.append("p.draft_year = ?")
        params.append(int(draft_year))
    if team:
        filters.append("list_contains(string_split(coalesce(t.teams, ''), ', '), ?)")
        params.append(team)
    where = " WHERE " + " AND ".join(filters) if filters else ""
    rows = query(f"""
        WITH teams AS (
            SELECT nfl_id, string_agg(DISTINCT team_abbr, ', ' ORDER BY team_abbr) AS teams
            FROM player_play GROUP BY nfl_id
        )
        SELECT p.nfl_id, p.display_name, p.nfl_position, p.draft_year,
               count(*) OVER () AS total_count,
               coalesce(t.teams, 'Takım kaydı yok') AS teams
        FROM players p LEFT JOIN teams t USING (nfl_id){where}
        ORDER BY p.display_name, p.nfl_id LIMIT ? OFFSET ?
    """, [*params, limit, offset])
    if rows:
        total = rows[0]["total_count"]
    elif offset:
        total_rows = query(f"""
            WITH teams AS (
                SELECT nfl_id, string_agg(DISTINCT team_abbr, ', ' ORDER BY team_abbr) AS teams
                FROM player_play GROUP BY nfl_id
            )
            SELECT count(*) AS total FROM players p LEFT JOIN teams t USING (nfl_id){where}
        """, params)
        total = total_rows[0]["total"]
    else:
        total = 0
    for row in rows:
        row.pop("total_count")
    data = {"rows": rows, "total": total, "limit": limit, "offset": offset}
    is_paginated = (paginated or bool(search.strip()) or position is not None or
                    draft_year is not None or team is not None or limit != 100 or offset != 0)
    return result(data if is_paginated else rows, ["players", "player_play"])


def player_profile(player_id):
    return result({
        "player": query("SELECT * FROM players WHERE nfl_id = ?", [player_id]),
        "combine": query("SELECT * FROM combine_results WHERE nfl_id = ?", [player_id]),
        "career_snapshot": query("SELECT * FROM player_career_successes WHERE nfl_id = ?", [player_id]),
    }, ["players", "combine_results", "player_career_successes"])


SIMILARITY_NOTES = [
    "Benzerlik yalnızca Combine ölçümlerine dayanır; gelecekte eşit başarı anlamına gelmez.",
    "Mesafe bir olasılık veya kalite puanı değildir; farklı pozisyon gruplarının mesafeleri karşılaştırılamaz.",
    "Mesafe aralığı, ölçümler tek tek çıkarıldığında görülen en küçük ve en büyük değerdir; güven aralığı değildir.",
]


def similar_players(player_id):
    rows = query("SELECT nfl_id, display_name, nfl_position, draft_year FROM players WHERE nfl_id = ?", [player_id])
    if not rows:
        return result({"status": "player_not_found", "neighbors": []}, ["players", "combine_results"])
    group = similarity.group_for(rows[0]["nfl_position"])
    positions = similarity.GROUPS[group]["positions"] if group else (rows[0]["nfl_position"],)
    marks = ",".join("?" for _ in positions)
    pool = query(f"""
        SELECT c.*, p.display_name, p.nfl_position FROM players p
        JOIN combine_results c ON c.nfl_id = p.nfl_id AND c.draft_year = p.draft_year
        WHERE p.nfl_position IN ({marks}) ORDER BY p.nfl_id
    """, list(positions))
    target = next((row for row in pool if row["nfl_id"] == player_id), rows[0])
    payload = result(similarity.similar(target, pool), ["players", "combine_results"])
    payload["interpretation_rules"] = SIMILARITY_NOTES
    return payload


def similarity_study():
    summary, digest = _verified_research_json("reports/similarity", "reports/similarity/summary.json")
    return {"summary": summary, "digest": digest}


FORECAST_PACKAGE = "nfl/ciktilar"
FORECAST_DISCLAIMER = (
    "Bu değerler istatistiksel model olasılıklarıdır; kesin sonuç değildir. "
    "Sakatlık, takım kadrosu, koç değişikliği ve oyun içi etkenler modelde yer almaz."
)
FORECAST_NOTES = [
    FORECAST_DISCLAIMER,
    "Draft öncesi modeller oyuncunun NFL maç performansını girdi olarak kullanmaz; 2023 sınıfı olasılıkları çapraz doğrulama dışı (OOF) tahminlerdir.",
    "2024 ve 2025 sınıflarının 3 sezonluk kesin sonuçları sırasıyla 2026 ve 2027 sezonları sonunda belli olacaktır.",
    "2026 B1 tahmini, oyuncunun kendi draft sınıfı ve pozisyon grubunda normal sezon snap sayısında ilk %25'te olma olasılığıdır; çaylak verisinin Draft'a ek katkısı istatistiksel olarak anlamlı bulunmamıştır.",
]
_FORWARD_MODELS = (
    ("Draft", "Draft | LogReg", True),
    ("Combine", "Combine | GradBoost", False),
    ("Combine+Takip", "Combine+Takip | LogReg", False),
    ("Hepsi (Combine+Takip+Draft)", "Combine+Takip+Draft | RandomForest", False),
)
_OOF_MODELS = (
    ("Draft", "Draft | LogReg", True),
    ("Combine", "Combine | LogReg", False),
    ("Combine+Takip", "Combine+Takip | LogReg", False),
    ("Hepsi (Combine+Takip+Draft)", "Combine+Takip+Draft | CNN-Hibrit", False),
)
_B1_2026_MODELS = (
    ("Draft + Çaylak", "Draft+Çaylak | LogReg", True),
    ("Draft", "Draft | LogReg", False),
)


def _float_or_none(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int_or_none(value: Any) -> int | None:
    number = _float_or_none(value)
    return int(round(number)) if number is not None else None


def _tr_decimal(value: float | None, digits: int = 3) -> str:
    if value is None:
        return "—"
    return f"{value:.{digits}f}".replace(".", ",")


def _index_summary_rows(rows: list[dict[str, str]]) -> dict[str, dict[str, float | None]]:
    indexed: dict[str, dict[str, float | None]] = {}
    for row in rows:
        name = row.get("model")
        if not name:
            continue
        indexed[name] = {key: _float_or_none(val) for key, val in row.items() if key != "model"}
    return indexed


def forecast_snapshot() -> dict[str, Any]:
    oof_rows, oof_digest = _verified_research_csv(
        FORECAST_PACKAGE, "nfl/ciktilar/gorev_a/y_starter/oof_tahminler.csv"
    )
    oof_summary_rows, oof_summary_digest = _verified_research_csv(
        FORECAST_PACKAGE, "nfl/ciktilar/gorev_a/y_starter/ozet.csv"
    )
    future_rows, future_digest = _verified_research_csv(
        FORECAST_PACKAGE, "nfl/ciktilar/ileri_tahmin/gelecek_tahminleri.csv"
    )
    future_summary_rows, future_summary_digest = _verified_research_csv(
        FORECAST_PACKAGE, "nfl/ciktilar/ileri_tahmin/ozet.csv"
    )
    future_time_rows, future_time_digest = _verified_research_csv(
        FORECAST_PACKAGE, "nfl/ciktilar/ileri_tahmin/zaman_kontrolu_2024.csv"
    )
    b1_rows, b1_digest = _verified_research_csv(
        FORECAST_PACKAGE, "nfl/ciktilar/gorev_b1/tahmin_2026.csv"
    )
    b1_summary_rows, b1_summary_digest = _verified_research_csv(
        FORECAST_PACKAGE, "nfl/ciktilar/gorev_b1/ozet.csv"
    )
    return {
        "oof_by_id": {int(row["nfl_id"]): row for row in oof_rows},
        "future_by_id": {int(row["nfl_id"]): row for row in future_rows},
        "b1_by_id": {int(row["nfl_id"]): row for row in b1_rows},
        "oof_metrics": _index_summary_rows(oof_summary_rows),
        "future_metrics": _index_summary_rows(future_summary_rows),
        "future_time_check": _index_summary_rows(future_time_rows),
        "b1_metrics": _index_summary_rows(b1_summary_rows),
        "digests": {
            "oof_tahminler": oof_digest,
            "gorev_a_ozet": oof_summary_digest,
            "gelecek_tahminleri": future_digest,
            "ileri_tahmin_ozet": future_summary_digest,
            "zaman_kontrolu_2024": future_time_digest,
            "tahmin_2026": b1_digest,
            "gorev_b1_ozet": b1_summary_digest,
        },
    }


def _directory_lookup() -> dict[int, dict[str, Any]]:
    if not DB.exists() or is_demo():
        return {}
    try:
        first = player_directory(limit=250, offset=0, paginated=True)["data"]
    except Exception:
        return {}
    rows = list(first["rows"])
    total = first["total"]
    offset = len(rows)
    while offset < total and rows:
        page = player_directory(limit=250, offset=offset, paginated=True)["data"]["rows"]
        if not page:
            break
        rows.extend(page)
        offset += len(page)
    return {int(row["nfl_id"]): row for row in rows}


def forecast_players(search: str = "", draft_year: int | None = None, snapshot: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    if is_demo():
        return []
    bundle = snapshot if snapshot is not None else forecast_snapshot()
    directory = _directory_lookup()
    all_ids = sorted(set(bundle["oof_by_id"]) | set(bundle["future_by_id"]) | set(bundle["b1_by_id"]))
    needle = search.strip().casefold()
    entries = []
    for player_id in all_ids:
        future_row = bundle["future_by_id"].get(player_id)
        oof_row = bundle["oof_by_id"].get(player_id)
        b1_row = bundle["b1_by_id"].get(player_id)
        db_row = directory.get(player_id)

        name = (
            (db_row and db_row.get("display_name"))
            or (future_row and future_row.get("display_name"))
            or (b1_row and b1_row.get("display_name"))
            or f"Oyuncu #{player_id}"
        )
        position = (
            (db_row and db_row.get("nfl_position"))
            or (future_row and future_row.get("nfl_position"))
            or (b1_row and b1_row.get("nfl_position"))
        )
        year = (
            _int_or_none(db_row.get("draft_year")) if db_row else None
        ) or (
            _int_or_none(future_row.get("draft_year")) if future_row else None
        ) or (2025 if b1_row else None)
        if draft_year is not None and year != int(draft_year):
            continue
        if needle and needle not in f"{name} {player_id} {position or ''}".casefold():
            continue

        primary_prob = (
            _float_or_none(future_row.get("Draft | LogReg"))
            if future_row is not None
            else _float_or_none(oof_row.get("Draft | LogReg")) if oof_row is not None else None
        )
        entries.append({
            "nfl_id": player_id,
            "display_name": name,
            "nfl_position": position,
            "draft_year": year,
            "draft_overall_pick": _int_or_none((future_row or b1_row or {}).get("draft_overall_pick")),
            "primary_probability": round(primary_prob, 4) if primary_prob is not None else None,
            "outcome_status": "pending" if future_row is not None else "observed",
            "has_2026_b1": b1_row is not None,
        })
    entries.sort(
        key=lambda item: (
            -(item["draft_year"] or 0),
            -(item["primary_probability"] if item["primary_probability"] is not None else -1.0),
            item["display_name"],
        )
    )
    return entries


def _build_model_rows(
    row: dict[str, str],
    spec: tuple[tuple[str, str, bool], ...],
    metrics_by_model: dict[str, dict[str, float | None]],
) -> list[dict[str, Any]]:
    models = []
    for feature_set, model_name, is_primary in spec:
        probability = _float_or_none(row.get(model_name))
        if probability is None:
            continue
        metric = metrics_by_model.get(model_name, {})
        models.append({
            "feature_set": feature_set,
            "model": model_name,
            "probability": round(probability, 4),
            "validation_auc": metric.get("auc_mean"),
            "validation_auc_ci_low": metric.get("auc_ci_low"),
            "validation_auc_ci_high": metric.get("auc_ci_high"),
            "validation_brier": metric.get("brier_mean"),
            "is_primary": is_primary,
        })
    return models


def player_forecast(nfl_id: int, snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
    player_id = int(nfl_id)
    if is_demo():
        payload = result({
            "status": "demo_unavailable",
            "nfl_id": player_id,
            "message": "Kurgusal demo verisinde gerçek model tahminleri gösterilmez.",
        }, [])
        payload["interpretation_rules"] = FORECAST_NOTES
        return payload

    bundle = snapshot if snapshot is not None else forecast_snapshot()
    oof_row = bundle["oof_by_id"].get(player_id)
    future_row = bundle["future_by_id"].get(player_id)
    b1_row = bundle["b1_by_id"].get(player_id)
    if oof_row is None and future_row is None and b1_row is None:
        payload = result({
            "status": "not_found",
            "nfl_id": player_id,
            "message": "Bu oyuncu için kayıtlı model tahmini bulunamadı.",
        }, [])
        payload["kind"] = "model_forecast"
        payload["interpretation_rules"] = FORECAST_NOTES
        return payload

    db_player, db_career = None, None
    sources = []
    if DB.exists():
        try:
            profile = player_profile(player_id)["data"]
            db_player = next(iter(profile.get("player") or []), None)
            db_career = next(iter(profile.get("career_snapshot") or []), None)
            if db_player:
                sources.append("players")
            if db_career:
                sources.append("player_career_successes")
        except Exception:
            db_player, db_career = None, None

    display_name = (
        (db_player and db_player.get("display_name"))
        or (future_row and future_row.get("display_name"))
        or (b1_row and b1_row.get("display_name"))
        or f"Oyuncu #{player_id}"
    )
    nfl_position = (
        (db_player and db_player.get("nfl_position"))
        or (future_row and future_row.get("nfl_position"))
        or (b1_row and b1_row.get("nfl_position"))
    )
    position_group = (
        (future_row and future_row.get("position_group"))
        or (b1_row and b1_row.get("position_group"))
    )
    draft_year = (
        _int_or_none(db_player.get("draft_year")) if db_player else None
    ) or (
        _int_or_none(future_row.get("draft_year")) if future_row else None
    ) or (2025 if b1_row else None)
    draft_round = _int_or_none(db_player.get("draft_round")) if db_player else None
    draft_overall_pick = (
        _int_or_none(db_player.get("draft_overall_pick")) if db_player else None
    ) or (
        _int_or_none(future_row.get("draft_overall_pick")) if future_row else None
    ) or (
        _int_or_none(b1_row.get("draft_overall_pick")) if b1_row else None
    )

    player_info = {
        "nfl_id": player_id,
        "display_name": display_name,
        "nfl_position": nfl_position,
        "position_group": position_group,
        "draft_year": draft_year,
        "draft_round": draft_round,
        "draft_overall_pick": draft_overall_pick,
        "undrafted": draft_overall_pick is None,
    }

    used_digests: dict[str, str] = {}
    if future_row is not None:
        sources.extend([
            "nfl/ciktilar/ileri_tahmin/gelecek_tahminleri.csv",
            "nfl/ciktilar/ileri_tahmin/ozet.csv",
            "nfl/ciktilar/ileri_tahmin/zaman_kontrolu_2024.csv",
        ])
        used_digests.update({
            "gelecek_tahminleri": bundle["digests"]["gelecek_tahminleri"],
            "ileri_tahmin_ozet": bundle["digests"]["ileri_tahmin_ozet"],
            "zaman_kontrolu_2024": bundle["digests"]["zaman_kontrolu_2024"],
        })
        models = _build_model_rows(future_row, _FORWARD_MODELS, bundle["future_metrics"])
        primary_metrics = bundle["future_metrics"].get("Draft | LogReg", {})
        time_check_auc = bundle["future_time_check"].get("Draft | LogReg", {}).get("auc")
        auc_mean = primary_metrics.get("auc_mean")
        auc_low = primary_metrics.get("auc_ci_low")
        auc_high = primary_metrics.get("auc_ci_high")
        validation_summary = (
            f"Ana model (Draft | LogReg) 2023 sınıfında 5×10 çapraz doğrulamada "
            f"AUC {_tr_decimal(auc_mean, 3)} (%95 GA {_tr_decimal(auc_low, 3)}–{_tr_decimal(auc_high, 3)})"
        )
        if time_check_auc is not None:
            validation_summary += f" ve 2024 zaman kontrolünde AUC {_tr_decimal(time_check_auc, 3)}"
        validation_summary += " elde etti. Draft sırası en güçlü sinyaldir; Combine ölçümleri ek doğrulama katkısı sağlamamıştır."

        pre_draft_forecast = {
            "source_file": "nfl/ciktilar/ileri_tahmin/gelecek_tahminleri.csv",
            "mode": "forward_3_season",
            "target_description": "İlk 3 sezonda (51 maç) en az %50 maçta ilk 11 başlamak",
            "primary_model": "Draft | LogReg",
            "validation_auc": auc_mean,
            "validation_auc_ci_low": auc_low,
            "validation_auc_ci_high": auc_high,
            "time_check_2024_auc": time_check_auc,
            "validation_summary": validation_summary,
            "models": models,
        }

        observed_seasons = _int_or_none(future_row.get("gozlenen_sezon"))
        games_started = _int_or_none(future_row.get("simdiye_kadar_ilk11"))
        start_rate = _float_or_none(future_row.get("simdiye_kadar_oran"))
        when_known_season = _int_or_none(future_row.get("sonucun_belli_olacagi_sezon"))
        outcome = {
            "status": "pending",
            "is_final": False,
            "observed_seasons": observed_seasons,
            "games_started_so_far": games_started,
            "start_rate_so_far": round(start_rate, 4) if start_rate is not None else None,
            "actual_starter": None,
            "actual_label": "Henüz belli değil",
            "when_known_season": when_known_season,
            "when_known": (
                f"{when_known_season} sezonu sonunda belli olacak "
                f"(şimdiye kadar {observed_seasons} sezon gözlendi)."
            ),
        }
    elif oof_row is not None:
        sources.extend([
            "nfl/ciktilar/gorev_a/y_starter/oof_tahminler.csv",
            "nfl/ciktilar/gorev_a/y_starter/ozet.csv",
        ])
        used_digests.update({
            "oof_tahminler": bundle["digests"]["oof_tahminler"],
            "gorev_a_ozet": bundle["digests"]["gorev_a_ozet"],
        })
        models = _build_model_rows(oof_row, _OOF_MODELS, bundle["oof_metrics"])
        primary_metrics = bundle["oof_metrics"].get("Draft | LogReg", {})
        auc_mean = primary_metrics.get("auc_mean")
        validation_summary = (
            f"Ana model (Draft | LogReg) 510 oyuncu üzerinde 5×5 çapraz doğrulamada "
            f"AUC {_tr_decimal(auc_mean, 3)} elde etti. Gösterilen olasılıklar çapraz doğrulama dışı (OOF) "
            f"tahminlerdir; oyuncu kendi eğitim katmanında yer almaz."
        )
        pre_draft_forecast = {
            "source_file": "nfl/ciktilar/gorev_a/y_starter/oof_tahminler.csv",
            "mode": "oof_cv",
            "target_description": "İlk 3 sezonda (51 maç) en az %50 maçta ilk 11 başlamak",
            "primary_model": "Draft | LogReg",
            "validation_auc": auc_mean,
            "validation_auc_ci_low": None,
            "validation_auc_ci_high": None,
            "time_check_2024_auc": None,
            "validation_summary": validation_summary,
            "models": models,
        }

        actual_starter = bool(int(oof_row["y_starter"]))
        games_started = _int_or_none(db_career.get("career_games_started")) if db_career else None
        observed_seasons = 3 if draft_year in (None, 2023) else max(1, 2026 - draft_year)
        start_rate = (
            round(games_started / (17 * observed_seasons), 4)
            if games_started is not None and observed_seasons
            else None
        )
        outcome = {
            "status": "observed",
            "is_final": True,
            "observed_seasons": observed_seasons,
            "games_started_so_far": games_started,
            "start_rate_so_far": start_rate,
            "actual_starter": actual_starter,
            "actual_label": (
                "Kalıcı starter (≥ %50 ilk 11)" if actual_starter else "Kalıcı starter değil (< %50 ilk 11)"
            ),
            "when_known_season": 2025,
            "when_known": "Sonuç belli oldu (2023–2025, 3 sezon tamamlandı).",
        }
    else:
        pre_draft_forecast = None
        outcome = {
            "status": "pending",
            "is_final": False,
            "observed_seasons": None,
            "games_started_so_far": None,
            "start_rate_so_far": None,
            "actual_starter": None,
            "actual_label": "Henüz belli değil",
            "when_known_season": 2026 if b1_row is not None else None,
            "when_known": "2026 normal sezonu sonunda belli olacak." if b1_row is not None else "Bilgi yok.",
        }

    next_season_2026 = None
    if b1_row is not None:
        sources.extend([
            "nfl/ciktilar/gorev_b1/tahmin_2026.csv",
            "nfl/ciktilar/gorev_b1/ozet.csv",
        ])
        used_digests.update({
            "tahmin_2026": bundle["digests"]["tahmin_2026"],
            "gorev_b1_ozet": bundle["digests"]["gorev_b1_ozet"],
        })
        b1_models = _build_model_rows(b1_row, _B1_2026_MODELS, bundle["b1_metrics"])
        b1_primary = bundle["b1_metrics"].get("Draft+Çaylak | LogReg", {})
        b1_auc = b1_primary.get("auc_mean")
        b1_low = b1_primary.get("auc_ci_low")
        b1_high = b1_primary.get("auc_ci_high")
        next_season_2026 = {
            "source_file": "nfl/ciktilar/gorev_b1/tahmin_2026.csv",
            "target_description": "2026 normal sezonunda snap sayısında kendi sınıfı ve pozisyon grubunda ilk %25'te olmak",
            "primary_model": "Draft+Çaylak | LogReg",
            "rookie_snaps": _int_or_none(b1_row.get("rk_snaps")),
            "rookie_games": _int_or_none(b1_row.get("rk_games")),
            "when_known_season": 2026,
            "when_known": "2026 normal sezonu sonunda belli olacak.",
            "validation_auc": b1_auc,
            "validation_auc_ci_low": b1_low,
            "validation_auc_ci_high": b1_high,
            "validation_summary": (
                f"Bu model 2023–2024 sınıflarında 5×5 çapraz doğrulamada AUC {_tr_decimal(b1_auc, 3)} "
                f"(%95 GA {_tr_decimal(b1_low, 3)}–{_tr_decimal(b1_high, 3)}) elde etti; çaylak verisinin "
                f"Draft modeline ek katkısı istatistiksel olarak anlamlı bulunmadı."
            ),
            "models": b1_models,
        }

    data = {
        "status": "ok",
        "player": player_info,
        "pre_draft_forecast": pre_draft_forecast,
        "outcome": outcome,
        "next_season_2026_forecast": next_season_2026,
        "disclaimer": FORECAST_DISCLAIMER,
        "digests": used_digests,
    }
    payload = result(data, list(dict.fromkeys(sources)))
    payload["kind"] = "model_forecast"
    payload["model_version"] = next(iter(used_digests.values()))[:12] if used_digests else None
    payload["interpretation_rules"] = FORECAST_NOTES
    return payload


def player_development(nfl_id: int, adjustments: dict[str, float] | None = None) -> dict[str, Any]:
    return development.compute_player_development(sys.modules[__name__], int(nfl_id), adjustments=adjustments)


def _read_verified_research_artifact(package: str, relative_path: str) -> tuple[bytes, str]:
    manifest_path = ROOT / package / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError(f"{manifest_path} geçerli bir araştırma manifesti değil.")
    verification = manifest.get("verification")
    if not isinstance(verification, dict) or verification.get("status") != "passed":
        raise ValueError(f"{manifest_path} doğrulamadan geçmemiş.")

    artifacts = manifest.get("files")
    if artifacts is None:
        artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        raise ValueError(f"{manifest_path} sürümlü dosya listesini içermiyor.")
    entry = next(
        (
            item for item in artifacts
            if isinstance(item, dict)
            and item.get("path", item.get("file")) == relative_path
        ),
        None,
    )
    if entry is None or not isinstance(entry.get("sha256"), str):
        raise ValueError(f"{relative_path} {manifest_path} içinde sürümlenmemiş.")

    artifact_path = (ROOT / relative_path).resolve()
    if not artifact_path.is_relative_to(ROOT.resolve()):
        raise ValueError(f"{relative_path} proje dizininin dışına çıkıyor.")
    content = artifact_path.read_bytes()
    hash_content = content
    if artifact_path.suffix.lower() in {".csv", ".html", ".json", ".md", ".txt"}:
        hash_content = content.replace(b"\r\n", b"\n")
    actual_digest = hashlib.sha256(hash_content).hexdigest()
    if actual_digest != entry["sha256"]:
        raise ValueError(f"{relative_path} manifestteki SHA-256 özetiyle eşleşmiyor.")
    return content, actual_digest


def _verified_research_json(package: str, relative_path: str) -> tuple[dict[str, Any], str]:
    content, digest = _read_verified_research_artifact(package, relative_path)
    data = json.loads(content)
    if not isinstance(data, dict):
        raise ValueError(f"{relative_path} bir JSON nesnesi olmalıdır.")
    return data, digest


def _verified_research_csv(package: str, relative_path: str) -> tuple[list[dict[str, str]], str]:
    content, digest = _read_verified_research_artifact(package, relative_path)
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    if reader.fieldnames is None:
        raise ValueError(f"{relative_path} CSV başlık satırı içermiyor.")
    return list(reader), digest


def research_snapshot() -> dict[str, Any]:
    ol_summary, ol_summary_digest = _verified_research_json(
        "submission_mirror", "reports/trenches/mirror_summary.json"
    )
    ol_measurements, ol_measurements_digest = _verified_research_json(
        "submission_mirror", "reports/trenches/mirror_measurement_summary.json"
    )
    ol_cohort, ol_cohort_digest = _verified_research_csv(
        "submission_mirror", "reports/trenches/mirror_measurement_rank_comparison.csv"
    )
    ol_explorer, ol_explorer_digest = _read_verified_research_artifact(
        "submission_mirror", "submission_mirror/mirror_explorer.html"
    )
    ol_chart, ol_chart_digest = _read_verified_research_artifact(
        "submission_mirror", "submission_mirror/figures/mirror_model_comparison.png"
    )
    wr_summary, wr_summary_digest = _verified_research_json(
        "submission", "reports/speed_study/summary.json"
    )
    wr_cohort, wr_cohort_digest = _verified_research_csv(
        "submission", "reports/speed_study/player_features.csv"
    )
    wr_chart, wr_chart_digest = _read_verified_research_artifact(
        "submission", "submission/figures/speed_transfer_results.png"
    )

    return {
        "ol": {
            "summary": ol_summary,
            "measurements": ol_measurements,
            "cohort": ol_cohort,
            "explorer_html": ol_explorer.decode("utf-8"),
            "model_chart": ol_chart,
            "digests": {
                "summary": ol_summary_digest,
                "measurements": ol_measurements_digest,
                "cohort": ol_cohort_digest,
                "explorer": ol_explorer_digest,
                "model_chart": ol_chart_digest,
            },
        },
        "wr": {
            "summary": wr_summary,
            "cohort": wr_cohort,
            "model_chart": wr_chart,
            "digests": {
                "summary": wr_summary_digest,
                "cohort": wr_cohort_digest,
                "model_chart": wr_chart_digest,
            },
        },
    }


def same_comparison_context(players: list[dict[str, Any]]) -> bool:
    if not players:
        return False
    contexts = set()
    for player in players:
        position = player.get("nfl_position")
        draft_year = player.get("draft_year")
        if position is None or draft_year is None:
            return False
        contexts.add((position, draft_year))
    return len(contexts) == 1


def player_performance(player_ids, season=None, season_type=None):
    if not player_ids or len(player_ids) > 10:
        raise ValueError("1–10 oyuncu kimliği gereklidir.")
    if season_type is not None and season_type not in ("PRE", "REG", "POST"):
        raise ValueError("season_type PRE, REG veya POST olmalıdır.")
    marks = ",".join("?" for _ in player_ids)
    params = list(player_ids)
    season_filter = ""
    if season is not None:
        season_filter = " AND g.season = ?"
        params.append(season)
    if season_type is not None:
        season_filter += " AND g.season_type = ?"
        params.append(season_type)
    rows = query(f"""
        SELECT p.nfl_id, p.display_name, p.nfl_position, g.season, g.season_type, pp.team_abbr,
               count(*) AS player_play_rows,
               count(DISTINCT pp.game_id) AS games,
               count(pp.pressure_allowed) AS pressure_labeled_plays,
               avg(CAST(pp.pressure_allowed AS INTEGER)) AS pressure_allowed_rate,
               sum(pp.rec_yards) AS receiving_yards,
               count(pp.rec_yards) AS receiving_labeled_plays,
               sum(pp.rush_yards) AS rushing_yards,
               count(pp.rush_yards) AS rushing_labeled_plays,
               sum(pp.sack) AS sacks,
               count(pp.sack) AS sack_labeled_plays,
               sum(pp.tackle) AS tackles,
               count(pp.tackle) AS tackle_labeled_plays,
               sum(pp.sack) / count(DISTINCT pp.game_id) AS sacks_per_observed_game
        FROM player_play pp JOIN players p USING (nfl_id) JOIN games g USING (game_id)
        WHERE pp.nfl_id IN ({marks}) {season_filter}
        GROUP BY p.nfl_id, p.display_name, p.nfl_position, g.season, g.season_type, pp.team_abbr
        ORDER BY g.season, g.season_type, p.display_name
    """, params)
    payload = result(rows, ["players", "games", "player_play"])
    payload["metric_definitions"] = {
        "games": "Oyuncunun seçilen sezon/tür/takım grubunda kaydının bulunduğu benzersiz game_id sayısı. Maç birimindedir; oyuncu–oyun satırı veya takımın tüm maç sayısı değildir.",
        "player_play_rows": "Oyuncu–oyun kayıt sayısı. Bir maçta birden çok kayıt bulunur. Maç sayısı değildir.",
        "sacks": "Datasetin sack alanındaki sayısal değerlerin toplamı; 0.5 gibi kesirli krediler korunur. Resmi istatistikle aynı olduğu varsayılmaz.",
        "sack_labeled_plays": "sack alanı dolu kayıtların sayısı. Toplam satırdan azsa sack ölçümünün kapsamı kısmi olabilir.",
        "tackles": "Datasetin tackle alanındaki sayısal değerlerin toplamı; yalnızca etiketli oyunları kapsar.",
        "tackle_labeled_plays": "tackle alanı dolu oyun sayısı; ölçüm kapsamını gösterir.",
        "sacks_per_observed_game": "Kodda hesaplanan sacks / games. Birimi gözlenen maç başına sack; pas baskısı fırsatı veya snap başına oran değildir.",
        "pressure_labeled_plays": "pressure_allowed alanı dolu kayıtların sayısı; pressure_allowed_rate paydasıdır.",
        "pressure_allowed_rate": "Etiketli kayıtlardaki baskı verme oranı (0–1). Savunmacının baskı üretme oranı değildir.",
        "receiving_yards": "Dolu rec_yards değerlerinin toplamı; tümü eksikse null.",
        "receiving_labeled_plays": "rec_yards alanı dolu oyun sayısı; pas yardı ölçümünün kapsamıdır.",
        "rushing_yards": "Dolu rush_yards değerlerinin toplamı; tümü eksikse null.",
        "rushing_labeled_plays": "rush_yards alanı dolu oyun sayısı; koşu yardı ölçümünün kapsamıdır.",
    }
    payload["interpretation_rules"] = [
        "PRE, REG ve POST gruplarını karıştırma. Farklı takımlardaki oranları basitçe ortalama.",
        "Tek metrik üstünlüğünü genel yetenek veya en güçlü/en iyi sezon olarak sunma.",
        "Maç başına sack artışı snap veya pass-rush fırsatı başına verim artışını kanıtlamaz.",
        "null eksiktir; sıfır değildir. Az gözlemde kesin üstünlük veya gelişim iddiası üretme.",
        "Pozisyonlar farklı fırsatlara sahiptir: pressure_allowed özellikle hücum hattı, rec_yards pas yakalayıcılar, rush_yards koşu rolleri, sack savunma rolleri için anlamlıdır. Etiket sayısı ve gözlenen maç sayısı azsa oranları karşılaştırma.",
    ]
    payload["scope"] = {"season": season, "season_type": season_type or "PRE/REG/POST ayrı gruplar"}
    return payload


def team_summary(team, season):
    return result(query(
        "SELECT * FROM team_season_coverage WHERE upper(team_abbr) = upper(?) AND season = ?",
        [team, season]), ["games", "player_play"])


def as_json(value):
    return json.dumps(value, ensure_ascii=False, default=str, allow_nan=False)
