"""G6 (C2): Pass-protection pressure allowed prediction from early snap-to-window tracking.

Design & pre-registration: nfl/TASARIM.md (G6 section).
Primary metric: PR-AUC (Average Precision) due to rare positive class (~8.2%).
Leakage control: window ends BEFORE pressure occurs (window_sec < time_to_pressure_allowed),
and post-play features such as `dropback_duration` are strictly excluded.
Important limitation: tracking contains only the 510 dataset players (pass rusher is unseen).

Run from the repo root:
    python -m nfl.gorev_c2           # full run (5-fold GroupKFold + 2025 time test)
    python -m nfl.gorev_c2 --quick   # fast smoke run (2 folds, 2 CNN epochs)
"""
import argparse
import json
import time
import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from scipy import stats
from sklearn.metrics import average_precision_score, precision_recall_curve
from sklearn.model_selection import GroupKFold
from torch import nn

from . import grafikler as G
from . import veri
from .degerlendirme import (bootstrap_ci, corrected_ttest, holm, metrics,
                            paired_bootstrap_diff)
from .modeller import DEVICE, SkModel
from .veri import read

warnings.filterwarnings("ignore", category=RuntimeWarning)
warnings.filterwarnings("ignore", category=UserWarning)

FIELD_MID_Y = 53.3 / 2
DEFAULT_WINDOW_FRAMES = 12   # 1.2 s at 10 Hz (within 1.0-1.5 s pre-registered range)
MIN_FRAMES = 5
CHANNELS = ["dx", "dy", "vx", "vy", "s", "a"]
FORBIDDEN_LEAK_COLS = frozenset({
    "dropback_duration",
    "time_to_pressure_allowed",
    "peak_pressure_probability_allowed",
    "pressure_allowed",
})


def _parse_bool(series):
    s = series.astype(str).str.strip().str.upper()
    return s.map({"TRUE": 1.0, "FALSE": 0.0, "1": 1.0, "0": 0.0, "1.0": 1.0, "0.0": 0.0})


# ----------------------------------------------------------------- data ----

def build_pressure_sequences(window_frames=DEFAULT_WINDOW_FRAMES):
    """Build early-window tracking sequences and play context for pressure_allowed plays."""
    cache_path = veri.OUT / "cache" / f"pressure_sequences_w{window_frames}.npz"
    if cache_path.exists():
        z = np.load(cache_path, allow_pickle=True)
        return {k: z[k] for k in z.files}

    pp_head = read("player_play.csv", nrows=1)
    available = set(pp_head.columns)
    base_cols = ["game_id", "play_id", "nfl_id", "pressure_allowed", "play_direction"]
    opt_cols = [c for c in ["down", "yards_to_go", "offense_formation",
                            "time_to_pressure_allowed", "peak_pressure_probability_allowed"]
                if c in available]
    pp = read("player_play.csv", usecols=base_cols + opt_cols, low_memory=False)
    pp["y_pressure"] = _parse_bool(pp["pressure_allowed"])
    pp = pp[pp["y_pressure"].notna()].copy()
    pp["y_pressure"] = pp["y_pressure"].astype(np.int64)

    games = read("games.csv")[["game_id", "season"]]
    players = read("players.csv")[["nfl_id", "nfl_position"]]
    pp = pp.merge(games, on="game_id").merge(players, on="nfl_id", how="left")
    pp["nfl_position"] = pp["nfl_position"].fillna("UNKNOWN").astype(str)

    for col in ["down", "yards_to_go", "time_to_pressure_allowed", "peak_pressure_probability_allowed"]:
        if col not in pp.columns:
            pp[col] = np.nan
        else:
            pp[col] = pd.to_numeric(pp[col], errors="coerce")
    if "offense_formation" not in pp.columns:
        pp["offense_formation"] = "UNKNOWN"
    else:
        pp["offense_formation"] = pp["offense_formation"].fillna("UNKNOWN").astype(str)

    seqs, masks, meta = [], [], []
    for season in sorted(pp["season"].unique()):
        lab = pp[pp["season"] == season].drop_duplicates(["game_id", "play_id", "nfl_id"])
        t = read(f"game_tracking_{int(season)}.csv",
                 usecols=["game_id", "play_id", "nfl_id", "time", "x", "y", "s", "a", "event"])
        t = t.merge(lab[["game_id", "play_id", "nfl_id"]], on=["game_id", "play_id", "nfl_id"])
        t = t.sort_values(["game_id", "play_id", "nfl_id", "time"])
        lab = lab.set_index(["game_id", "play_id", "nfl_id"])
        for key, g in t.groupby(["game_id", "play_id", "nfl_id"], sort=False):
            snap = np.flatnonzero(g["event"].to_numpy() == "ball_snap")
            if len(snap) == 0:
                continue
            w = g.iloc[snap[0]:snap[0] + window_frames]
            if len(w) < MIN_FRAMES:
                continue
            x, y = w["x"].to_numpy(float), w["y"].to_numpy(float)
            row = lab.loc[key]
            if row["play_direction"] == "left":
                x, y = 120.0 - x, 53.3 - y
            dx, dy = x - x[0], y - y[0]
            if y[0] > FIELD_MID_Y:
                dy = -dy
            vx = np.diff(dx, prepend=dx[0]) * 10.0
            vy = np.diff(dy, prepend=dy[0]) * 10.0
            arr = np.stack([dx, dy, vx, vy, w["s"].to_numpy(float), w["a"].to_numpy(float)], axis=1)
            pad = np.zeros((window_frames, len(CHANNELS)), dtype=np.float32)
            m = np.zeros(window_frames, dtype=np.float32)
            pad[:len(arr)], m[:len(arr)] = arr, 1.0
            pad[len(arr):] = arr[-1] * np.array([1, 1, 0, 0, 0, 0], dtype=np.float32)
            seqs.append(pad)
            masks.append(m)
            meta.append((
                int(key[0]), int(key[1]), int(key[2]), int(season),
                int(row["y_pressure"]),
                str(row["nfl_position"]),
                float(row["down"]) if pd.notna(row["down"]) else np.nan,
                float(row["yards_to_go"]) if pd.notna(row["yards_to_go"]) else np.nan,
                str(row["offense_formation"]),
                float(row["time_to_pressure_allowed"]) if pd.notna(row["time_to_pressure_allowed"]) else np.nan,
                float(row["peak_pressure_probability_allowed"])
                if pd.notna(row["peak_pressure_probability_allowed"]) else np.nan,
            ))
        del t

    meta = np.array(meta, dtype=object)
    out = dict(
        seq=np.stack(seqs).astype(np.float32),
        mask=np.stack(masks).astype(np.float32),
        game_id=meta[:, 0].astype(np.int64),
        play_id=meta[:, 1].astype(np.int64),
        nfl_id=meta[:, 2].astype(np.int64),
        season=meta[:, 3].astype(np.int64),
        y=meta[:, 4].astype(np.int64),
        nfl_position=meta[:, 5].astype(str),
        down=meta[:, 6].astype(np.float32),
        yards_to_go=meta[:, 7].astype(np.float32),
        offense_formation=meta[:, 8].astype(str),
        time_to_pressure=meta[:, 9].astype(np.float32),
        peak_pressure_prob=meta[:, 10].astype(np.float32),
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cache_path, **out)
    return out


# ------------------------------------------------------- leakage control ----

def leakage_audit(y, time_to_pressure, window_sec):
    """Audit time_to_pressure_allowed vs window_sec and return leak-free mask.

    Any play where pressure occurred at or before `window_sec` is excluded so that
    100% of retained timed positive plays satisfy `window_sec < time_to_pressure`.
    """
    y = np.asarray(y, dtype=int)
    ttp = np.asarray(time_to_pressure, dtype=float)
    pos = y == 1
    timed_pos = pos & ~np.isnan(ttp)
    vals = ttp[timed_pos]

    if len(vals) > 0:
        n_early = int((vals <= window_sec).sum())
        pct_early = float(100.0 * n_early / len(vals))
        q = np.percentile(vals, [5, 10, 25, 50, 75])
        summary = dict(
            pencere_sn=float(window_sec),
            toplam_oyun=int(len(y)),
            pozitif_oyun=int(pos.sum()),
            zamanli_pozitif=int(len(vals)),
            p5_sn=float(q[0]),
            p10_sn=float(q[1]),
            p25_sn=float(q[2]),
            medyan_sn=float(q[3]),
            p75_sn=float(q[4]),
            pencere_ici_baski=n_early,
            pencere_ici_baski_yuzde=pct_early,
        )
    else:
        n_early = 0
        summary = dict(
            pencere_sn=float(window_sec),
            toplam_oyun=int(len(y)),
            pozitif_oyun=int(pos.sum()),
            zamanli_pozitif=0,
            p5_sn=np.nan,
            p10_sn=np.nan,
            p25_sn=np.nan,
            medyan_sn=np.nan,
            p75_sn=np.nan,
            pencere_ici_baski=0,
            pencere_ici_baski_yuzde=0.0,
        )

    # Exclude plays where pressure occurred before or at window end (target leakage).
    keep = np.isnan(ttp) | (ttp > window_sec)
    retained_timed_pos = (y[keep] == 1) & ~np.isnan(ttp[keep])
    summary["kalan_oyun"] = int(keep.sum())
    summary["kalan_pozitif"] = int(y[keep].sum())
    summary["filtre_sonrasi_sizinti"] = int((ttp[keep][retained_timed_pos] <= window_sec).sum())
    return keep, pd.DataFrame([summary])


# -------------------------------------------------------------- features ----

def handcrafted_pressure(seq, mask):
    """Tabular motion features extracted strictly from the early pre-pressure window."""
    n = np.maximum(mask.sum(1).astype(int), 1)
    idx = np.arange(len(seq))
    last = n - 1
    dx = seq[:, :, 0]
    dy = seq[:, :, 1]
    vy = seq[:, :, 3]
    s = seq[:, :, 4]
    a = seq[:, :, 5]
    steps = np.hypot(np.diff(dx, axis=1), np.diff(dy, axis=1))
    path_len = (steps * mask[:, 1:]).sum(1)
    lat_len = (np.abs(np.diff(dy, axis=1)) * mask[:, 1:]).sum(1)
    return pd.DataFrame({
        "final_dx": dx[idx, last],
        "min_dx": dx.min(1),
        "max_dx": dx.max(1),
        "final_dy": dy[idx, last],
        "abs_final_dy": np.abs(dy[idx, last]),
        "max_abs_dy": np.abs(dy).max(1),
        "max_s": s.max(1),
        "mean_s": (s * mask).sum(1) / n,
        "end_s": s[idx, last],
        "max_a": a.max(1),
        "mean_a": (a * mask).sum(1) / n,
        "max_abs_vy": np.abs(vy).max(1),
        "mean_abs_vy": (np.abs(vy) * mask).sum(1) / n,
        "path_len": path_len,
        "lateral_ratio": lat_len / (path_len + 1e-6),
    })


def build_feature_table(d):
    """Build context + handcrafted motion feature table; strictly excludes post-play columns."""
    ctx_df = pd.DataFrame({
        "down": d["down"],
        "yards_to_go": d["yards_to_go"],
    })
    pos_dummies = pd.get_dummies(pd.Series(d["nfl_position"]), prefix="pos", dtype=float)
    form_dummies = pd.get_dummies(pd.Series(d["offense_formation"]), prefix="form", dtype=float)
    context_df = pd.concat([ctx_df, pos_dummies, form_dummies], axis=1)
    context_cols = list(context_df.columns)

    # Hard guard against post-play leakage columns (e.g. dropback_duration).
    assert not (set(context_cols) & FORBIDDEN_LEAK_COLS), "Forbidden post-play column detected!"

    motion_df = handcrafted_pressure(d["seq"], d["mask"])
    motion_cols = list(motion_df.columns)
    X = pd.concat([context_df, motion_df], axis=1)
    return X, context_cols, context_cols + motion_cols


# ---------------------------------------------------------------- models ----

class PressureCNN(nn.Module):
    """1D-CNN for binary pass-protection pressure prediction from early tracking."""

    def __init__(self, c_in, width=48, dropout=0.3):
        super().__init__()
        self.conv = nn.Sequential(
            nn.Conv1d(c_in, width, 3, padding=1), nn.BatchNorm1d(width), nn.ReLU(),
            nn.Conv1d(width, width, 3, padding=2, dilation=2), nn.BatchNorm1d(width), nn.ReLU(),
            nn.Conv1d(width, 2 * width, 3, padding=1), nn.BatchNorm1d(2 * width), nn.ReLU(),
        )
        self.head = nn.Sequential(
            nn.Dropout(dropout), nn.Linear(4 * width, 32), nn.ReLU(), nn.Linear(32, 1),
        )

    def forward(self, x, m):
        h = self.conv(x.transpose(1, 2))
        mm = m[:, None, :]
        mean = (h * mm).sum(-1) / mm.sum(-1).clamp(min=1)
        mx = h.masked_fill(mm == 0, -1e4).max(-1).values
        return self.head(torch.cat([mean, mx], dim=1)).squeeze(1)


class PressureCNNModel:
    """Shared fit(ctx, idx) / predict(ctx, idx) wrapper for PressureCNN."""

    def __init__(self, seed=0, epochs=30, patience=5, batch=256):
        self.name = "Ham dizi | 1D-CNN"
        self.seed = seed
        self.epochs = epochs
        self.patience = patience
        self.batch = batch

    def fit(self, ctx, idx):
        idx = np.asarray(idx)
        seq, mask, y = ctx["seq"], ctx["mask"], ctx["y"]
        torch.manual_seed(self.seed)
        rng = np.random.default_rng(self.seed)

        tr_seq = seq[idx]
        self.mu_ = tr_seq.reshape(-1, seq.shape[2]).mean(0).astype(np.float32)
        self.sd_ = (tr_seq.reshape(-1, seq.shape[2]).std(0) + 1e-6).astype(np.float32)

        X_tr = ((tr_seq - self.mu_) / self.sd_).astype(np.float32)
        M_tr = mask[idx].astype(np.float32)
        Y_tr = y[idx].astype(np.float32)

        perm = rng.permutation(len(idx))
        n_va = max(1, int(0.1 * len(perm)))
        va_loc, trn_loc = perm[:n_va], perm[n_va:]
        if len(trn_loc) == 0:
            trn_loc = perm

        X_va = torch.from_numpy(X_tr[va_loc]).to(DEVICE)
        M_va = torch.from_numpy(M_tr[va_loc]).to(DEVICE)
        Y_va = torch.from_numpy(Y_tr[va_loc]).to(DEVICE)

        net = PressureCNN(seq.shape[2]).to(DEVICE)
        opt = torch.optim.AdamW(net.parameters(), lr=2e-3, weight_decay=1e-3)
        pos_count = max(float(Y_tr[trn_loc].sum()), 1.0)
        neg_count = max(float(len(trn_loc) - pos_count), 1.0)
        pos_weight = torch.tensor([min(neg_count / pos_count, 20.0)], dtype=torch.float32, device=DEVICE)
        loss_fn = nn.BCEWithLogitsLoss(pos_weight=pos_weight)

        best = np.inf
        state = {k: v.clone() for k, v in net.state_dict().items()}
        bad = 0

        for _ in range(self.epochs):
            net.train()
            order = rng.permutation(trn_loc)
            for b in range(0, len(order), self.batch):
                bi = order[b:b + self.batch]
                xb = torch.from_numpy(X_tr[bi]).to(DEVICE)
                mb = torch.from_numpy(M_tr[bi]).to(DEVICE)
                yb = torch.from_numpy(Y_tr[bi]).to(DEVICE)
                opt.zero_grad()
                loss_fn(net(xb, mb), yb).backward()
                opt.step()
            net.eval()
            with torch.no_grad():
                vl = loss_fn(net(X_va, M_va), Y_va).item()
            if vl < best - 1e-4:
                best, bad = vl, 0
                state = {k: v.clone() for k, v in net.state_dict().items()}
            else:
                bad += 1
                if bad >= self.patience:
                    break

        net.load_state_dict(state)
        net.eval()
        self.net = net
        return self

    def predict(self, ctx, idx):
        idx = np.asarray(idx)
        X_te = ((ctx["seq"][idx] - self.mu_) / self.sd_).astype(np.float32)
        M_te = ctx["mask"][idx].astype(np.float32)
        out = []
        self.net.eval()
        with torch.no_grad():
            for b in range(0, len(idx), 4096):
                xb = torch.from_numpy(X_te[b:b + 4096]).to(DEVICE)
                mb = torch.from_numpy(M_te[b:b + 4096]).to(DEVICE)
                out.append(torch.sigmoid(self.net(xb, mb)).cpu().numpy())
        return np.concatenate(out)


# -------------------------------------------- player-season aggregation ----

def player_season_aggregation(nfl_id, season, y, pred, min_plays=20):
    """Aggregate play predictions to player-season rate and compute Spearman correlations."""
    df = pd.DataFrame(dict(nfl_id=nfl_id, season=season, y=y, pred=pred))
    agg = df.groupby(["nfl_id", "season"]).agg(
        oyun=("y", "size"),
        tahmin_baski_orani=("pred", "mean"),
        gercek_baski_orani=("y", "mean"),
    ).reset_index()
    agg_f = agg[agg["oyun"] >= min_plays].copy()
    if len(agg_f) < 3:
        agg_f = agg.copy()

    rows = []
    if len(agg_f) >= 3 and agg_f["tahmin_baski_orani"].nunique() > 1 and agg_f["gercek_baski_orani"].nunique() > 1:
        r_same, p_same = stats.spearmanr(agg_f["tahmin_baski_orani"], agg_f["gercek_baski_orani"])
    else:
        r_same, p_same = np.nan, np.nan
    rows.append(dict(
        iliski="Aynı sezon (tahmin vs gerçek baskı oranı)",
        n_oyuncu_sezon=int(len(agg_f)),
        spearman_r=float(r_same) if pd.notna(r_same) else np.nan,
        p_degeri=float(p_same) if pd.notna(p_same) else np.nan,
    ))

    nxt = agg_f[["nfl_id", "season", "gercek_baski_orani"]].copy()
    nxt["season"] = nxt["season"] - 1
    nxt = nxt.rename(columns={"gercek_baski_orani": "sonraki_sezon_baski_orani"})
    paired = agg_f.merge(nxt, on=["nfl_id", "season"])
    if (len(paired) >= 3
            and paired["tahmin_baski_orani"].nunique() > 1
            and paired["sonraki_sezon_baski_orani"].nunique() > 1):
        r_next, p_next = stats.spearmanr(paired["tahmin_baski_orani"], paired["sonraki_sezon_baski_orani"])
    else:
        r_next, p_next = np.nan, np.nan
    rows.append(dict(
        iliski="Gelecek sezon (t tahmin vs t+1 gerçek baskı oranı)",
        n_oyuncu_sezon=int(len(paired)),
        spearman_r=float(r_next) if pd.notna(r_next) else np.nan,
        p_degeri=float(p_next) if pd.notna(p_next) else np.nan,
    ))
    return agg_f, paired, pd.DataFrame(rows)


# --------------------------------------------------------------- figures ----

def plot_pressure_timing(time_to_pressure, y, window_sec, path):
    vals = np.asarray(time_to_pressure)[(np.asarray(y) == 1) & ~np.isnan(time_to_pressure)]
    fig, ax = plt.subplots(figsize=(6.2, 3.3))
    if len(vals) > 0:
        ax.hist(vals, bins=30, color=G.SET_COLORS["Draft"], edgecolor="white", alpha=0.85)
        ax.axvline(window_sec, color=G.SET_COLORS["Combine"], lw=2.0,
                   label=f"Girdi penceresi sonu ({window_sec:.1f} sn)")
        ax.axvline(float(np.median(vals)), color=G.TEXT, lw=1.2, linestyle="--",
                   label=f"Medyan baskı anı ({np.median(vals):.2f} sn)")
        ax.legend(loc="upper right", fontsize=8)
    else:
        ax.text(0.5, 0.5, "time_to_pressure_allowed verisi yok.", ha="center", va="center")
    ax.set_xlabel("Baskı gerçekleşme süresi: time_to_pressure_allowed (sn)")
    ax.set_ylabel("Baskı yenen oyun sayısı")
    ax.set_title("Sızıntı kontrolü: girdi penceresi baskı anından önce biter")
    fig.tight_layout()
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


def plot_pr_curves(y_te, preds, path):
    colors = [G.NEUTRAL, G.SET_COLORS["Draft"], G.SET_COLORS["Combine+Takip"], G.SET_COLORS["Combine"]]
    fig, ax = plt.subplots(figsize=(6.0, 4.2))
    base = float(np.mean(y_te))
    ax.axhline(base, color=G.NEUTRAL, lw=1.0, linestyle="--", label=f"Taban çizgisi = %{100 * base:.1f}")
    for (name, p), c in zip(preds.items(), colors):
        if "Taban" in name:
            continue
        pr, rc, _ = precision_recall_curve(y_te, p)
        ap = average_precision_score(y_te, p)
        ax.plot(rc, pr, color=c, lw=2.0, label=f"{name} (PR-AUC = {ap:.3f})")
    ax.set(xlabel="Duyarlılık (recall)", ylabel="Kesinlik (precision)",
           title="Precision-Recall eğrileri (2025 zaman testi)")
    ax.legend(fontsize=8, loc="upper right")
    fig.tight_layout()
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


def plot_player_correlation(agg_df, path):
    fig, ax = plt.subplots(figsize=(5.4, 4.0))
    if not agg_df.empty:
        ax.scatter(agg_df["tahmin_baski_orani"] * 100, agg_df["gercek_baski_orani"] * 100,
                   s=22, color=G.SET_COLORS["Draft"], alpha=0.65, linewidths=0)
    ax.set(xlabel="Sezonluk ortalama tahmini baskı oranı (%)",
           ylabel="Gerçekleşen sezonluk baskı oranı (%)",
           title="Oyuncu-sezon düzeyi: tahmini vs gerçek baskı oranı")
    fig.tight_layout()
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


# ------------------------------------------------------------------ main ----

def write_report(out_dir, extra):
    def md(df, **kw):
        return df.to_markdown(**kw)

    time_df = extra["time_df"]
    cv_tests = extra["cv_tests"]
    best_motion = extra["best_motion"]
    cv_row = cv_tests[cv_tests["model"] == best_motion].iloc[0]
    t_row = time_df[time_df["model"] == best_motion].iloc[0]
    supported = (cv_row["p_holm"] < 0.05) and (t_row["ap_diff_vs_baglam_ci_low"] > 0)
    verdict = "DESTEKLENDİ" if supported else "DESTEKLENMEDİ"

    L = [
        "# G6 (C2): Pas korumada baskı yeme tahmini\n",
        "Bu dosya `nfl/gorev_c2.py` tarafından otomatik üretilir; ön kayıt: `nfl/TASARIM.md` (G6).\n",
        "## 1. Önemli kapsam sınırı\n",
        "- **Savunmacı görünmez:** Maç takip verisinde yalnızca veri setindeki 510 oyuncu "
        "bulunmaktadır; karşıdaki pass rusher (savunmacı) sahada görünmez. Bu nedenle model "
        "yalnızca hücum oyuncusunun kendi erken hareketlerinden (pas seti, yanal hız, denge) "
        "baskı riskini öngörmeye çalışır ve tavan performans buna göre değerlendirilmelidir.\n",
        "## 2. Hedef sızıntısı kontrolü (pencere sonu < baskı anı)\n",
        f"- **Girdi penceresi:** `ball_snap` anından itibaren ilk **{extra['window_sec']:.1f} sn** "
        f"({extra['window_frames']} kare, 10 Hz).",
        "- **`dropback_duration` hariç:** Oyun sonrasında belli olan `dropback_duration` ve diğer "
        "oyun sonrası sütunlar kod düzeyinde (`FORBIDDEN_LEAK_COLS`) kesin olarak dışlanmıştır.",
        "- **Baskı anı kontrolü:** `time_to_pressure_allowed ≤ pencere` olan nadir oyunlar "
        "çıkarılmıştır; kalan tüm zamanlı pozitif oyunlarda `pencere_sonu < baskı_anı` "
        f"sağlanmaktadır (filtre sonrası sızıntı = {int(extra['audit_df'].iloc[0]['filtre_sonrasi_sizinti'])}).\n",
        md(extra["audit_df"].round(3), index=False) + "\n",
        "![Baskı zamanı dağılımı ve pencere sınırı](baski_zamani_dagilimi.png)\n",
        f"## 3. Oyuncuya göre gruplu {extra['n_splits']}-katlı doğrulama\n",
        f"Pozitif sınıf oranı (PR-AUC taban çizgisi): **%{100 * extra['pos_rate']:.2f}** "
        f"({extra['n_pos']}/{extra['n_total']}). Ana metrik: **PR-AUC (`ap_mean`)**.\n",
        md(extra["cv_summary"].round(4)) + "\n",
        "### `Bağlam | LogReg` referansına karşı PR-AUC farkı (düzeltilmiş t-testi + Holm)\n",
        md(cv_tests.round(4), index=False) + "\n",
        "## 4. 2025 zaman testi (2023–2024 → 2025)\n",
        f"2025 test pozitif oranı (PR-AUC taban çizgisi): **%{100 * extra['te_pos_rate']:.2f}** "
        f"(n = {extra['n_te']}).\n",
        md(time_df.round(4), index=False) + "\n",
        "![Precision-Recall eğrileri](pr_egri.png)\n",
        "## 5. Oyuncu düzeyine toplama (Spearman korelasyonu)\n",
        f"En iyi hareket modelinin (`{best_motion}`) oyun tahminlerinden oyuncunun sezonluk "
        "ortalama tahmini baskı oranı hesaplandı:\n",
        md(extra["player_corr"].round(4), index=False) + "\n",
        "![Oyuncu-sezon baskı korelasyonu](oyuncu_baski_korelasyon.png)\n",
        "## 6. Hipotez H-G6 sonucu\n",
        f"En iyi hareket modeli (`{best_motion}`) için gruplu CV'de `Bağlam | LogReg`'e karşı "
        f"PR-AUC farkı = {cv_row['ap_diff_vs_baglam']:+.4f} (Holm p = {cv_row['p_holm']:.4f}), "
        f"2025 zaman testinde PR-AUC = {t_row['ap']:.4f} (taban = {extra['te_pos_rate']:.4f}, "
        f"bağlam farkı %95 GA = [{t_row['ap_diff_vs_baglam_ci_low']:+.4f}, "
        f"{t_row['ap_diff_vs_baglam_ci_high']:+.4f}]). Karar: **{verdict}**.\n",
    ]
    if pd.notna(extra["cont_spearman"]):
        L += [
            "## 7. Sürekli alternatif hedef duyarlılığı (`peak_pressure_probability_allowed`)\n",
            f"2025 testinde `{best_motion}` tahminleri ile sürekli `peak_pressure_probability_allowed` "
            f"arasındaki Spearman korelasyonu: r = {extra['cont_spearman']:.3f} "
            f"(p = {extra['cont_p']:.2e}).\n",
        ]
    (out_dir / "RAPOR.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="G6 (C2): Pas korumada baskı yeme tahmini.")
    ap.add_argument("--quick", action="store_true",
                    help="Hızlı duman çalıştırması (2 katman, 2 CNN epoch).")
    ap.add_argument("--window-frames", type=int, default=DEFAULT_WINDOW_FRAMES,
                    help="ball_snap sonrası kare sayısı (10 Hz; varsayılan 12 = 1.2 sn).")
    ap.add_argument("--splits", type=int, default=5)
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--min-plays", type=int, default=20)
    args = ap.parse_args(argv)

    n_splits = 2 if args.quick else args.splits
    epochs = 2 if args.quick else args.epochs
    min_plays = 1 if args.quick else args.min_plays
    window_sec = args.window_frames / 10.0
    out_dir = veri.OUT / ("gorev_c2_quick" if args.quick else "gorev_c2")
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    raw = build_pressure_sequences(window_frames=args.window_frames)
    keep, audit_df = leakage_audit(raw["y"], raw["time_to_pressure"], window_sec)
    audit_df.to_csv(out_dir / "sizinti_kontrolu.csv", index=False)
    plot_pressure_timing(raw["time_to_pressure"], raw["y"], window_sec,
                         out_dir / "baski_zamani_dagilimi.png")

    d = {k: v[keep] for k, v in raw.items()}
    X, context_cols, motion_context_cols = build_feature_table(d)
    y = d["y"]
    ctx = dict(X=X, y=y, seq=d["seq"], mask=d["mask"])

    factories = {
        "Taban (Ön oran)": lambda seed: SkModel("Dummy", context_cols, seed),
        "Bağlam | LogReg": lambda seed: SkModel("LogReg", context_cols, seed),
        "Hareket+Bağlam | GradBoost": lambda seed: SkModel("GradBoost", motion_context_cols, seed),
        "Ham dizi | 1D-CNN": lambda seed: PressureCNNModel(seed=seed, epochs=epochs),
    }

    print(f"G6 (C2): {len(y)} oyun, {int(y.sum())} pozitif (%{100 * y.mean():.1f}), "
          f"pencere={window_sec:.1f}s ({args.window_frames} kare)", flush=True)

    # ---- 1. Grouped CV by player
    gkf_splits = list(GroupKFold(n_splits=n_splits).split(X, y, groups=d["nfl_id"]))
    cv_rows = []
    oof = {name: np.full(len(y), np.nan) for name in factories}
    for fold, (tr, te) in enumerate(gkf_splits):
        for name, make in factories.items():
            t1 = time.time()
            p = make(seed=fold).fit(ctx, tr).predict(ctx, te)
            oof[name][te] = p
            sc = metrics(y[te], p)
            cv_rows.append(dict(model=name, fold=fold, n_train=len(tr), n_test=len(te), **sc))
            print(f"  katman {fold} {name:<28s} PR-AUC={sc['ap']:.3f} ROC-AUC={sc['auc']:.3f} "
                  f"({time.time() - t1:.1f}s)", flush=True)

    fold_df = pd.DataFrame(cv_rows)
    fold_df.to_csv(out_dir / "katman_metrikleri.csv", index=False)
    cv_summary = fold_df.groupby("model")[["ap", "auc", "brier", "logloss"]].agg(["mean", "std"])
    cv_summary.columns = [f"{a}_{b}" for a, b in cv_summary.columns]
    cv_summary = cv_summary.sort_values("ap_mean", ascending=False)
    cv_summary.round(4).to_csv(out_dir / "ozet.csv")

    wide_ap = fold_df.pivot_table(index="fold", columns="model", values="ap")
    ref = "Bağlam | LogReg"
    test_rows = []
    for m in [x for x in factories if x != ref]:
        t_s, p_v = corrected_ttest(wide_ap[m], wide_ap[ref],
                                   fold_df["n_train"].mean(), fold_df["n_test"].mean())
        test_rows.append(dict(
            model=m,
            ap_diff_vs_baglam=(wide_ap[m] - wide_ap[ref]).mean(),
            t_corrected=t_s,
            p_corrected_t=p_v,
        ))
    cv_tests = pd.DataFrame(test_rows)
    cv_tests["p_holm"] = holm(cv_tests["p_corrected_t"])
    cv_tests.round(4).to_csv(out_dir / "test_baglam_karsilastirma.csv", index=False)

    # ---- 2. 2025 temporal split
    tr_t = np.flatnonzero(d["season"] < 2025)
    te_t = np.flatnonzero(d["season"] == 2025)
    time_preds = {}
    for name, make in factories.items():
        time_preds[name] = make(seed=0).fit(ctx, tr_t).predict(ctx, te_t)

    n_boot = 50 if args.quick else 2000
    te_base = float(y[te_t].mean())
    time_rows = []
    for name, p in time_preds.items():
        sc = metrics(y[te_t], p)
        lo, hi = bootstrap_ci(y[te_t], p, n_boot=n_boot, metric=average_precision_score)
        d_ap, d_lo, d_hi, d_p = paired_bootstrap_diff(
            y[te_t], p, time_preds[ref], n_boot=n_boot, metric=average_precision_score)
        time_rows.append(dict(
            model=name,
            ap=sc["ap"],
            ap_ci_low=lo,
            ap_ci_high=hi,
            ap_vs_taban=sc["ap"] - te_base,
            ap_diff_vs_baglam=d_ap,
            ap_diff_vs_baglam_ci_low=d_lo,
            ap_diff_vs_baglam_ci_high=d_hi,
            p_bootstrap=d_p,
            auc=sc["auc"],
            brier=sc["brier"],
        ))
    time_df = pd.DataFrame(time_rows).sort_values("ap", ascending=False).reset_index(drop=True)
    time_df.round(4).to_csv(out_dir / "zaman_testi.csv", index=False)
    plot_pr_curves(y[te_t], time_preds, out_dir / "pr_egri.png")

    # ---- 3. Player-level aggregation (OOF predictions across seasons for t -> t+1)
    motion_models = ["Hareket+Bağlam | GradBoost", "Ham dizi | 1D-CNN"]
    best_motion = max(motion_models, key=lambda m: time_df.loc[time_df["model"] == m, "ap"].iloc[0])
    agg_df, _, player_corr = player_season_aggregation(
        d["nfl_id"], d["season"], y, oof[best_motion], min_plays=min_plays)
    player_corr.round(4).to_csv(out_dir / "oyuncu_sezon_korelasyon.csv", index=False)
    plot_player_correlation(agg_df, out_dir / "oyuncu_baski_korelasyon.png")

    # Continuous alternative target sensitivity (peak_pressure_probability_allowed)
    peak_te = d["peak_pressure_prob"][te_t]
    valid_peak = ~np.isnan(peak_te)
    if valid_peak.sum() >= 3 and np.unique(peak_te[valid_peak]).size > 1:
        cont_r, cont_p = stats.spearmanr(time_preds[best_motion][valid_peak], peak_te[valid_peak])
    else:
        cont_r, cont_p = np.nan, np.nan

    write_report(out_dir, dict(
        window_sec=window_sec,
        window_frames=args.window_frames,
        audit_df=audit_df,
        n_splits=n_splits,
        n_total=len(y),
        n_pos=int(y.sum()),
        pos_rate=float(y.mean()),
        n_te=len(te_t),
        te_pos_rate=te_base,
        cv_summary=cv_summary,
        cv_tests=cv_tests,
        time_df=time_df,
        best_motion=best_motion,
        player_corr=player_corr,
        cont_spearman=float(cont_r) if pd.notna(cont_r) else np.nan,
        cont_p=float(cont_p) if pd.notna(cont_p) else np.nan,
    ))

    (out_dir / "calisma.json").write_text(
        json.dumps(dict(
            n_plays=int(len(y)),
            n_positives=int(y.sum()),
            positive_rate=round(float(y.mean()), 4),
            window_sec=window_sec,
            window_frames=args.window_frames,
            best_motion_model=best_motion,
            quick=args.quick,
            n_splits=n_splits,
            epochs=epochs,
            seconds=round(time.time() - t0, 2),
        ), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(time_df[["model", "ap", "auc", "ap_vs_taban"]].round(4).to_string(index=False))
    print(f"Bitti: {out_dir}  ({time.time() - t0:.1f}s)")


if __name__ == "__main__":
    main()
