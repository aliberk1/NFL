"""G5: C1 extension — sequence model comparison, data augmentation, window-length and error analysis.

Design & pre-registration: nfl/TASARIM.md (G5 section).
Reuses gorev_c1.build_sequences() and evaluates all models on identical splits:
  1. Grouped 5-fold CV by player (GroupKFold)
  2. 2025 temporal split (train 2023-2024, test 2025) + McNemar test

Run from the repo root:
    python -m nfl.gorev_c1_genisletme           # full run
    python -m nfl.gorev_c1_genisletme --quick   # fast smoke run (2 folds, 2 epochs)
"""
import argparse
import json
import math
import time
import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from sklearn.metrics import confusion_matrix, f1_score
from sklearn.model_selection import GroupKFold
from torch import nn

from . import gorev_c1 as C1
from . import grafikler as G
from . import veri
from .degerlendirme import corrected_ttest, holm
from .modeller import DEVICE
from .veri import read

warnings.filterwarnings("ignore", category=RuntimeWarning)
warnings.filterwarnings("ignore", category=UserWarning)

WINDOWS = [(1.0, 10), (2.0, 20), (3.5, 35)]
CENTER_BAND_YD = 5.0


# ------------------------------------------------------- sequence models ----

class RouteGRU(nn.Module):
    """2-layer GRU reading the masked last valid timestep."""

    def __init__(self, c_in, n_cls, hidden=64, layers=2, dropout=0.3):
        super().__init__()
        self.rnn = nn.GRU(
            c_in, hidden, num_layers=layers, batch_first=True,
            dropout=dropout if layers > 1 else 0.0,
        )
        self.head = nn.Sequential(
            nn.Dropout(dropout), nn.Linear(hidden, 64), nn.ReLU(), nn.Linear(64, n_cls),
        )

    def forward(self, x, m):
        out, _ = self.rnn(x)
        last = (m.sum(1).long() - 1).clamp(min=0, max=x.size(1) - 1)
        h = out[torch.arange(x.size(0), device=x.device), last]
        return self.head(h)


class RouteLSTM(nn.Module):
    """2-layer LSTM reading the masked last valid timestep."""

    def __init__(self, c_in, n_cls, hidden=64, layers=2, dropout=0.3):
        super().__init__()
        self.rnn = nn.LSTM(
            c_in, hidden, num_layers=layers, batch_first=True,
            dropout=dropout if layers > 1 else 0.0,
        )
        self.head = nn.Sequential(
            nn.Dropout(dropout), nn.Linear(hidden, 64), nn.ReLU(), nn.Linear(64, n_cls),
        )

    def forward(self, x, m):
        out, _ = self.rnn(x)
        last = (m.sum(1).long() - 1).clamp(min=0, max=x.size(1) - 1)
        h = out[torch.arange(x.size(0), device=x.device), last]
        return self.head(h)


class _ResConvBlock(nn.Module):
    def __init__(self, c_in, c_out, kernel=3, dilation=1, dropout=0.2):
        super().__init__()
        pad = (kernel - 1) * dilation // 2
        self.block = nn.Sequential(
            nn.Conv1d(c_in, c_out, kernel, padding=pad, dilation=dilation),
            nn.BatchNorm1d(c_out),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Conv1d(c_out, c_out, kernel, padding=pad, dilation=dilation),
            nn.BatchNorm1d(c_out),
        )
        self.skip = nn.Conv1d(c_in, c_out, 1) if c_in != c_out else nn.Identity()
        self.act = nn.ReLU()

    def forward(self, x):
        return self.act(self.block(x) + self.skip(x))


class RouteTCN(nn.Module):
    """Residual dilated 1D-TCN with masked mean + max pooling."""

    def __init__(self, c_in, n_cls, width=64, dropout=0.3):
        super().__init__()
        self.blocks = nn.Sequential(
            _ResConvBlock(c_in, width, kernel=3, dilation=1, dropout=0.15),
            _ResConvBlock(width, width, kernel=3, dilation=2, dropout=0.15),
            _ResConvBlock(width, 2 * width, kernel=3, dilation=4, dropout=0.2),
        )
        self.head = nn.Sequential(
            nn.Dropout(dropout), nn.Linear(4 * width, 64), nn.ReLU(), nn.Linear(64, n_cls),
        )

    def forward(self, x, m):
        h = self.blocks(x.transpose(1, 2))
        mm = m[:, None, :]
        mean = (h * mm).sum(-1) / mm.sum(-1).clamp(min=1)
        mx = h.masked_fill(mm == 0, -1e4).max(-1).values
        return self.head(torch.cat([mean, mx], dim=1))


class RouteTransformer(nn.Module):
    """2-layer, 4-head Transformer encoder with sinusoidal positional encoding."""

    def __init__(self, c_in, n_cls, d_model=64, nhead=4, layers=2, dropout=0.2, max_len=64):
        super().__init__()
        self.proj = nn.Linear(c_in, d_model)
        pos = torch.arange(max_len, dtype=torch.float32)[:, None]
        div = torch.exp(torch.arange(0, d_model, 2, dtype=torch.float32) * (-math.log(10000.0) / d_model))
        pe = torch.zeros(1, max_len, d_model, dtype=torch.float32)
        pe[0, :, 0::2] = torch.sin(pos * div)
        pe[0, :, 1::2] = torch.cos(pos * div)
        self.register_buffer("pe", pe)
        enc_layer = nn.TransformerEncoderLayer(
            d_model=d_model, nhead=nhead, dim_feedforward=2 * d_model,
            dropout=dropout, batch_first=True,
        )
        self.encoder = nn.TransformerEncoder(enc_layer, num_layers=layers)
        self.head = nn.Sequential(
            nn.Dropout(dropout), nn.Linear(d_model, 64), nn.ReLU(), nn.Linear(64, n_cls),
        )

    def forward(self, x, m):
        seq_len = x.size(1)
        h = self.proj(x) + self.pe[:, :seq_len, :]
        pad_mask = m == 0
        # Guard against all-zero masks causing NaN in softmax
        all_pad = pad_mask.all(dim=1)
        if all_pad.any():
            pad_mask = pad_mask.clone()
            pad_mask[all_pad, 0] = False
        h = self.encoder(h, src_key_padding_mask=pad_mask)
        mm = m[:, :, None]
        pooled = (h * mm).sum(1) / mm.sum(1).clamp(min=1)
        return self.head(pooled)


ARCH_REGISTRY = {
    "1D-CNN": lambda c_in, n_cls: C1.RouteCNN(c_in, n_cls),
    "GRU": lambda c_in, n_cls: RouteGRU(c_in, n_cls),
    "LSTM": lambda c_in, n_cls: RouteLSTM(c_in, n_cls),
    "TCN-ResNet": lambda c_in, n_cls: RouteTCN(c_in, n_cls),
    "Transformer": lambda c_in, n_cls: RouteTransformer(c_in, n_cls),
}


# --------------------------------------------------------- augmentation ----

def augment_batch(x_np, m_np, rng, noise_std=0.03, scale_range=(0.9, 1.1)):
    """Training-only augmentation: ±10% time scaling + small Gaussian noise.

    Lateral mirroring is intentionally NEVER applied because +y encodes inside/outside
    direction relative to the field centre.
    """
    B, T, C = x_np.shape
    out_x = np.zeros_like(x_np, dtype=np.float32)
    out_m = np.zeros_like(m_np, dtype=np.float32)
    scales = rng.uniform(scale_range[0], scale_range[1], size=B)
    for i in range(B):
        valid_len = int(m_np[i].sum())
        if valid_len <= 1:
            out_x[i] = x_np[i]
            out_m[i] = m_np[i]
            continue
        new_len = int(np.clip(round(valid_len * scales[i]), 1, T))
        src_t = np.linspace(0.0, valid_len - 1, new_len)
        base_t = np.arange(valid_len, dtype=np.float32)
        for c in range(C):
            out_x[i, :new_len, c] = np.interp(src_t, base_t, x_np[i, :valid_len, c])
        out_m[i, :new_len] = 1.0
    if noise_std > 0:
        noise = rng.normal(0.0, noise_std, size=out_x.shape).astype(np.float32)
        out_x = out_x + noise * out_m[:, :, None]
    return out_x, out_m


# -------------------------------------------- shared fit/predict wrapper ----

class RouteSeqModel:
    """Shared fit(ctx, idx) / predict(ctx, idx) interface for PyTorch route models."""

    def __init__(self, arch, seed=0, epochs=40, patience=6, batch=256,
                 augment=False, noise_std=0.03, scale_range=(0.9, 1.1)):
        if arch not in ARCH_REGISTRY:
            raise ValueError(f"Unknown route architecture: {arch}")
        self.name = f"{arch} + Artırma" if augment else arch
        self.arch = arch
        self.seed = seed
        self.epochs = epochs
        self.patience = patience
        self.batch = batch
        self.augment = augment
        self.noise_std = noise_std
        self.scale_range = scale_range

    def fit(self, ctx, idx):
        idx = np.asarray(idx)
        seq, mask, y = ctx["seq"], ctx["mask"], ctx["y"]
        n_cls = int(ctx["n_cls"])
        torch.manual_seed(self.seed)
        rng = np.random.default_rng(self.seed)

        # Standardise strictly from training indices (no leakage).
        tr_seq = seq[idx]
        self.mu_ = tr_seq.reshape(-1, seq.shape[2]).mean(0).astype(np.float32)
        self.sd_ = (tr_seq.reshape(-1, seq.shape[2]).std(0) + 1e-6).astype(np.float32)

        X_tr_np = ((tr_seq - self.mu_) / self.sd_).astype(np.float32)
        M_tr_np = mask[idx].astype(np.float32)
        Y_tr_np = y[idx].astype(np.int64)

        perm = rng.permutation(len(idx))
        n_va = max(1, int(0.1 * len(perm)))
        va_loc, trn_loc = perm[:n_va], perm[n_va:]
        if len(trn_loc) == 0:
            trn_loc = perm

        X_va = torch.from_numpy(X_tr_np[va_loc]).to(DEVICE)
        M_va = torch.from_numpy(M_tr_np[va_loc]).to(DEVICE)
        Y_va = torch.from_numpy(Y_tr_np[va_loc]).to(DEVICE)

        net = ARCH_REGISTRY[self.arch](seq.shape[2], n_cls).to(DEVICE)
        opt = torch.optim.AdamW(net.parameters(), lr=2e-3, weight_decay=1e-3)
        loss_fn = nn.CrossEntropyLoss()

        best = np.inf
        state = {k: v.clone() for k, v in net.state_dict().items()}
        bad = 0

        for _ in range(self.epochs):
            net.train()
            order = rng.permutation(trn_loc)
            for b in range(0, len(order), self.batch):
                bi = order[b:b + self.batch]
                xb_np, mb_np = X_tr_np[bi], M_tr_np[bi]
                if self.augment:
                    xb_np, mb_np = augment_batch(
                        xb_np, mb_np, rng,
                        noise_std=self.noise_std, scale_range=self.scale_range,
                    )
                xb = torch.from_numpy(xb_np).to(DEVICE)
                mb = torch.from_numpy(mb_np).to(DEVICE)
                yb = torch.from_numpy(Y_tr_np[bi]).to(DEVICE)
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
                out.append(self.net(xb, mb).argmax(1).cpu().numpy())
        return np.concatenate(out)


# ---------------------------------------------- metadata & window helper ----

def slice_window(seq, mask, n_frames):
    """Truncate sequences and masks to the first `n_frames` after ball_snap."""
    return seq[:, :n_frames, :].copy(), mask[:, :n_frames].copy()


def load_route_metadata(d):
    """Load lined_up_position and ball_snap start_y aligned to build_sequences() rows."""
    cache_path = veri.OUT / "cache" / "route_meta_g5.npz"
    keys = np.stack([d["game_id"], d["play_id"], d["nfl_id"]], axis=1)
    if cache_path.exists():
        z = np.load(cache_path, allow_pickle=True)
        if np.array_equal(z["keys"], keys):
            return {"lined_up_position": z["lined_up_position"], "start_y": z["start_y"]}

    n = len(d["game_id"])
    pos_arr = np.full(n, "UNKNOWN", dtype=object)
    start_y = np.full(n, np.nan, dtype=np.float32)

    try:
        pp_head = read("player_play.csv", nrows=1)
        cols = ["game_id", "play_id", "nfl_id", "play_direction"]
        has_pos = "lined_up_position" in pp_head.columns
        if has_pos:
            cols.append("lined_up_position")
        pp = read("player_play.csv", usecols=cols, low_memory=False)
        pp_idx = pp.drop_duplicates(["game_id", "play_id", "nfl_id"]).set_index(
            ["game_id", "play_id", "nfl_id"]
        )
        key_tuples = [tuple(row) for row in keys]
        if has_pos:
            aligned_pos = pp_idx["lined_up_position"].reindex(key_tuples).fillna("UNKNOWN").astype(str)
            pos_arr = aligned_pos.to_numpy(dtype=str)
        play_dir = pp_idx["play_direction"].reindex(key_tuples).to_numpy()

        # Extract ball_snap y-coordinate per season to measure distance from field centre.
        key_to_row = {tuple(row): i for i, row in enumerate(keys)}
        for season in sorted(np.unique(d["season"])):
            t = read(f"game_tracking_{int(season)}.csv",
                     usecols=["game_id", "play_id", "nfl_id", "y", "event"])
            snaps = t[t["event"] == "ball_snap"].drop_duplicates(["game_id", "play_id", "nfl_id"])
            for g_id, p_id, n_id, y_val in snaps[["game_id", "play_id", "nfl_id", "y"]].itertuples(index=False):
                row_i = key_to_row.get((int(g_id), int(p_id), int(n_id)))
                if row_i is not None:
                    yv = float(y_val)
                    if play_dir[row_i] == "left":
                        yv = 53.3 - yv
                    start_y[row_i] = yv
    except FileNotFoundError:
        pass

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cache_path, keys=keys, lined_up_position=pos_arr.astype(str), start_y=start_y)
    return {"lined_up_position": pos_arr.astype(str), "start_y": start_y}


# --------------------------------------------------------- error analysis ----

def top_confused_pairs(cm, classes, k=3):
    """Return top-k off-diagonal (true_class, pred_class, count, true_total, rate) rows."""
    rows = []
    totals = cm.sum(axis=1)
    for i, true_c in enumerate(classes):
        for j, pred_c in enumerate(classes):
            if i == j or cm[i, j] == 0:
                continue
            rows.append(dict(
                gercek=true_c,
                tahmin=pred_c,
                hata_sayisi=int(cm[i, j]),
                sinif_toplam=int(totals[i]),
                hata_orani=float(cm[i, j] / max(totals[i], 1)),
            ))
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=["gercek", "tahmin", "hata_sayisi", "sinif_toplam", "hata_orani"])
    return df.sort_values("hata_sayisi", ascending=False).head(k).reset_index(drop=True)


def normalize_position(pos_series):
    """Group lined_up_position into WR, SLOT_WR, TE, and DİĞER."""
    out = []
    for p in pos_series:
        s = str(p).upper().strip()
        if s in ("WR", "SLOT_WR", "TE"):
            out.append(s)
        else:
            out.append("DİĞER")
    return np.array(out, dtype=str)


def position_f1_table(y_true, y_pred, positions, n_cls):
    """Compute macro-F1 and accuracy broken down by lined_up_position group."""
    groups = normalize_position(positions)
    rows = []
    for g in ["WR", "SLOT_WR", "TE", "DİĞER"]:
        sel = groups == g
        if sel.sum() == 0:
            continue
        present = np.unique(y_true[sel])
        rows.append(dict(
            pozisyon=g,
            ornek=int(sel.sum()),
            makro_f1=float(f1_score(y_true[sel], y_pred[sel], labels=present, average="macro", zero_division=0)),
            dogruluk=float((y_true[sel] == y_pred[sel]).mean()),
        ))
    return pd.DataFrame(rows)


def center_proximity_analysis(y_true, y_pred, start_y, classes, band_yd=CENTER_BAND_YD):
    """Compare F1 and IN/OUT confusion for plays starting near vs far from field centre."""
    valid = ~np.isnan(start_y)
    if valid.sum() == 0:
        return pd.DataFrame(columns=["bolge", "ornek", "makro_f1", "dogruluk",
                                     "in_f1", "out_f1", "in_out_karisma_orani"])
    dist = np.abs(start_y - C1.FIELD_MID_Y)
    in_idx = classes.index("IN") if "IN" in classes else None
    out_idx = classes.index("OUT") if "OUT" in classes else None
    rows = []
    for label, sel in [
        (f"Saha merkezine yakın (≤ {band_yd:.0f} yd)", valid & (dist <= band_yd)),
        (f"Saha merkezinden uzak (> {band_yd:.0f} yd)", valid & (dist > band_yd)),
    ]:
        if sel.sum() == 0:
            continue
        yt, yp = y_true[sel], y_pred[sel]
        present = np.unique(yt)
        in_f1 = (float(f1_score(yt == in_idx, yp == in_idx, zero_division=0))
                 if in_idx is not None and (yt == in_idx).any() else np.nan)
        out_f1 = (float(f1_score(yt == out_idx, yp == out_idx, zero_division=0))
                  if out_idx is not None and (yt == out_idx).any() else np.nan)
        if in_idx is not None and out_idx is not None:
            io_mask = (yt == in_idx) | (yt == out_idx)
            io_err = ((yt == in_idx) & (yp == out_idx)) | ((yt == out_idx) & (yp == in_idx))
            io_rate = float(io_err.sum() / io_mask.sum()) if io_mask.sum() > 0 else np.nan
        else:
            io_rate = np.nan
        rows.append(dict(
            bolge=label,
            ornek=int(sel.sum()),
            makro_f1=float(f1_score(yt, yp, labels=present, average="macro", zero_division=0)),
            dogruluk=float((yt == yp).mean()),
            in_f1=in_f1,
            out_f1=out_f1,
            in_out_karisma_orani=io_rate,
        ))
    return pd.DataFrame(rows)


# --------------------------------------------------------------- figures ----

def plot_window_curve(win_df, path):
    fig, ax = plt.subplots(figsize=(6.0, 3.4))
    ax.plot(win_df["pencere_sn"], win_df["makro_f1"], color=G.SET_COLORS["Draft"],
            lw=2.2, marker="o", ms=7, markeredgecolor="white", label="Makro-F1")
    ax.plot(win_df["pencere_sn"], win_df["dogruluk"], color=G.SET_COLORS["Combine+Takip"],
            lw=1.8, linestyle="--", marker="s", ms=6, markeredgecolor="white", label="Doğruluk")
    for _, r in win_df.iterrows():
        ax.text(r["pencere_sn"], r["makro_f1"] + 0.015, f"{r['makro_f1']:.3f}",
                ha="center", fontsize=8, color=G.TEXT)
    ax.set_xticks(win_df["pencere_sn"])
    ax.set_xticklabels([f"{s:.1f} sn\n({int(f)} kare)" for s, f in zip(win_df["pencere_sn"], win_df["kare"])])
    ax.set_ylim(0, min(1.05, max(win_df[["makro_f1", "dogruluk"]].to_numpy().max() + 0.12, 0.5)))
    ax.set_xlabel("Snap anından itibaren girdi penceresi")
    ax.set_ylabel("Skor (2025 zaman testi, 1D-CNN)")
    ax.set_title("Rota ne kadar erken tanınabiliyor? (pencere uzunluğu analizi)")
    ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


def plot_confused_trajectories(seq_te, mask_te, y_te, p_te, pairs_df, classes, path):
    n_pairs = len(pairs_df)
    if n_pairs == 0:
        fig, ax = plt.subplots(figsize=(5.5, 3.0))
        ax.text(0.5, 0.5, "2025 testinde karışan sınıf çifti yok.", ha="center", va="center")
        ax.axis("off")
        fig.savefig(path, dpi=160, bbox_inches="tight")
        plt.close(fig)
        return

    fig, axes = plt.subplots(1, n_pairs, figsize=(4.2 * n_pairs, 3.8), sharex=True, sharey=True)
    if n_pairs == 1:
        axes = [axes]
    rng = np.random.default_rng(0)
    for ax, (_, row) in zip(axes, pairs_df.iterrows()):
        ti = classes.index(row["gercek"])
        pi = classes.index(row["tahmin"])
        err_idx = np.flatnonzero((y_te == ti) & (p_te == pi))
        ok_idx = np.flatnonzero((y_te == ti) & (p_te == ti))
        if len(ok_idx) > 0:
            sample_ok = rng.choice(ok_idx, size=min(20, len(ok_idx)), replace=False)
            for i in sample_ok:
                n = int(mask_te[i].sum())
                ax.plot(seq_te[i, :n, 1], seq_te[i, :n, 0],
                        color=G.SET_COLORS["Draft"], alpha=0.18, lw=1.0)
        sample_err = rng.choice(err_idx, size=min(25, len(err_idx)), replace=False)
        for i in sample_err:
            n = int(mask_te[i].sum())
            ax.plot(seq_te[i, :n, 1], seq_te[i, :n, 0],
                    color=G.SET_COLORS["Combine"], alpha=0.65, lw=1.3)
        ax.axhline(0, color=G.NEUTRAL, lw=0.6)
        ax.axvline(0, color=G.NEUTRAL, lw=0.6)
        ax.set_title(f"{row['gercek']} → {row['tahmin']} (n={int(row['hata_sayisi'])})", fontsize=9)
    handles = [
        plt.Line2D([0], [0], color=G.SET_COLORS["Draft"], lw=1.6, alpha=0.5, label="Doğru sınıflanan"),
        plt.Line2D([0], [0], color=G.SET_COLORS["Combine"], lw=1.6, label="Yanlış sınıflanan"),
    ]
    axes[0].legend(handles=handles, loc="upper right", fontsize=7.5)
    fig.supxlabel("Yanal hareket (yard, + = saha merkezine doğru)", fontsize=9)
    fig.supylabel("İleri hareket (yard)", fontsize=9)
    fig.suptitle("En çok karışan sınıf çiftleri: yanlış sınıflanan yollar (2025)", fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


def plot_position_f1(pos_df, path):
    if pos_df.empty:
        return
    df = pos_df.sort_values("makro_f1")
    fig, ax = plt.subplots(figsize=(6.0, 2.8))
    ax.barh(df["pozisyon"], df["makro_f1"], color=G.SET_COLORS["Combine+Takip"], height=0.55)
    for i, r in enumerate(df.itertuples(index=False)):
        ax.text(r.makro_f1 + 0.012, i, f"{r.makro_f1:.3f} (n={r.ornek})",
                va="center", fontsize=8, color=G.TEXT)
    ax.set_xlim(0, min(1.15, max(df["makro_f1"].max() + 0.22, 0.5)))
    ax.set_xlabel("Makro-F1 (2025 zaman testi)")
    ax.set_title("Diziliş pozisyonuna (lined_up_position) göre rota tanıma F1")
    ax.grid(axis="y", visible=False)
    fig.tight_layout()
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


# ------------------------------------------------------------------ main ----

def write_report(out_dir, extra):
    def md(df, **kw):
        return df.to_markdown(**kw)

    time_df = extra["time_df"]
    mcnemar_df = extra["mcnemar_df"]
    best_model = extra["best_model"]
    best_arch_row = extra["best_arch_row"]
    aug_row = extra["aug_row"]
    cnn_row = extra["cnn_row"]

    if best_arch_row is not None:
        mc_best = mcnemar_df[mcnemar_df["model"] == best_arch_row["model"]].iloc[0]
        h_g5a = (
            "DESTEKLENDİ"
            if (best_arch_row["macro_f1"] > cnn_row["macro_f1"] and mc_best["p_mcnemar"] < 0.05)
            else "DESTEKLENMEDİ"
        )
        h_g5a_note = (
            f"En iyi alternatif mimari `{best_arch_row['model']}` "
            f"(makro-F1 = {best_arch_row['macro_f1']:.3f}) ile `1D-CNN` "
            f"(makro-F1 = {cnn_row['macro_f1']:.3f}) karşılaştırıldı; "
            f"McNemar χ² = {mc_best['chi2']:.2f}, p = {mc_best['p_mcnemar']:.2e}. "
            f"Karar: **{h_g5a}**."
        )
    else:
        h_g5a_note = "Alternatif mimari çalıştırılmadı."

    if aug_row is not None:
        h_g5b = "DESTEKLENDİ" if aug_row["macro_f1"] > cnn_row["macro_f1"] else "DESTEKLENMEDİ"
        h_g5b_note = (
            f"`1D-CNN + Artırma` makro-F1 = {aug_row['macro_f1']:.3f} vs `1D-CNN` = "
            f"{cnn_row['macro_f1']:.3f} (fark = {aug_row['macro_f1'] - cnn_row['macro_f1']:+.3f}). "
            f"Karar: **{h_g5b}**."
        )
    else:
        h_g5b_note = "Veri artırma modeli çalıştırılmadı."

    L = [
        "# G5: C1 genişletme — dizi modelleri karşılaştırması ve hata analizi\n",
        "Bu dosya `nfl/gorev_c1_genisletme.py` tarafından otomatik üretilir; "
        "ön kayıt: `nfl/TASARIM.md` (G5).\n",
        "## 1. Veri, DİĞER sınıfı kararı ve protokol\n",
        f"- **Veri:** {extra['n_total']} oyuncu-oyun, {extra['n_players']} oyuncu, "
        f"{len(extra['classes'])} rota sınıfı (`{', '.join(extra['classes'])}`).",
        f"- **DİĞER sınıfı kararı (ön kayıt):** {extra['min_class']} altındaki nadir rotalar "
        f"({extra['n_dropped']} kayıt) ana karşılaştırmadan çıkarıldı; böylece heterojen nadir "
        "sınıfın makro-F1'i yapay olarak bastırması önlendi.",
        f"- **Doğrulama:** Oyuncuya göre gruplu {extra['n_splits']}-katlı CV (`GroupKFold`, "
        "tüm modeller birebir aynı bölmelerde) + 2025 zaman testi (2023–2024 → 2025).",
        f"- **Eğitim:** Tüm PyTorch modelleri aynı eğitim döngüsünü (`AdamW`, erken durdurma, "
        f"maksimum {extra['epochs']} epoch) kullanır. Kanal standartlaştırması yalnızca eğitim "
        "indekslerinden öğrenilir.",
        "- **Veri artırma:** Yalnız eğitimde Gauss gürültüsü (`σ = 0.03`) ve `±%10` zaman "
        "ölçekleme uygulanır; yanal aynalama iç/dış yön anlamını bozduğu için **uygulanmaz**.\n",
        f"## 2. Oyuncuya göre gruplu {extra['n_splits']}-katlı doğrulama\n",
        md(extra["cv_summary"].round(3)) + "\n",
        "### `1D-CNN` referansına göre fark (düzeltilmiş t-testi + Holm)\n",
        md(extra["cv_tests"].round(4), index=False) + "\n",
        "## 3. 2025 zaman testi ve McNemar karşılaştırması\n",
        md(time_df.round(3), index=False) + "\n",
        "### McNemar testi (`1D-CNN` referansına karşı)\n",
        md(mcnemar_df.round(4), index=False) + "\n",
        f"### En iyi modelin (`{best_model}`) sınıf bazında F1 skorları (2025)\n",
        md(extra["per_class"].round(3), index=False) + "\n",
        "![Karışıklık matrisi](karisiklik_matrisi.png)\n",
        "## 4. Girdi uzunluğu analizi (rota kaç saniyede belli oluyor?)\n",
        "1D-CNN, snap anından itibaren 1,0 sn (10 kare), 2,0 sn (20 kare) ve 3,5 sn (35 kare) "
        "pencereleriyle 2025 zaman testinde değerlendirildi:\n",
        md(extra["window_df"].round(3), index=False) + "\n",
        "![Pencere uzunluğu analizi](pencere_uzunlugu.png)\n",
        "## 5. Hata analizi (2025 zaman testi, en iyi model)\n",
        "### 5.1 En çok karışan 3 sınıf çifti\n",
        md(extra["confused_df"].round(3), index=False) + "\n",
        "![Karışan sınıf çiftleri](karisan_ciftler.png)\n",
        "### 5.2 Diziliş pozisyonuna (`lined_up_position`) göre F1\n",
        md(extra["pos_df"].round(3), index=False) + "\n",
        "![Pozisyon bazında F1](pozisyon_f1.png)\n",
        "### 5.3 Saha merkezi yakınlığı ve IN/OUT yaklaşımının etkisi\n",
        "Hareket verisinde top konumu bulunmadığı için iç/dış yönü saha merkezine (`y = 26.65 yd`) "
        "göre yaklaşık belirlenmektedir. Başlangıç `y`'si saha merkezine yakın olan oyunlarda bu "
        "yaklaşımın F1 ve `IN↔OUT` karışması üzerindeki etkisi aşağıdadır:\n",
        md(extra["center_df"].round(3), index=False) + "\n",
        "## 6. Ön kayıtlı hipotez sonuçları\n",
        f"- **H-G5a (Mimari):** {h_g5a_note}",
        f"- **H-G5b (Veri artırma):** {h_g5b_note}\n",
        "## 7. Sınırlar\n",
        "- Yalnız tek oyuncunun hareketi kullanılır; savunmacı ve top konumu yoktur.",
        "- İç/dış yönü saha merkezine göre yaklaşıktır.",
    ]
    (out_dir / "RAPOR.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="G5: C1 dizi modelleri karşılaştırması ve hata analizi.")
    ap.add_argument("--quick", action="store_true",
                    help="Hızlı duman çalıştırması (2 katman, 2 epoch).")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--splits", type=int, default=5)
    ap.add_argument("--min-class", type=int, default=C1.MIN_CLASS)
    ap.add_argument("--models", nargs="+",
                    default=["1D-CNN", "GRU", "LSTM", "TCN-ResNet", "Transformer", "1D-CNN + Artırma"])
    args = ap.parse_args(argv)

    n_splits = 2 if args.quick else args.splits
    epochs = 2 if args.quick else args.epochs
    out_dir = veri.OUT / ("gorev_c1_genisletme_quick" if args.quick else "gorev_c1_genisletme")
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    d = C1.build_sequences()
    meta = load_route_metadata(d)
    route = d["route"].copy()
    counts = pd.Series(route).value_counts()
    min_class = args.min_class
    keep_classes = counts[counts >= min_class].index
    if len(keep_classes) < 2:
        # Fallback for tiny synthetic test datasets
        min_class = 1
        keep_classes = counts.index
    keep_mask = np.isin(route, keep_classes)
    n_dropped = int((~keep_mask).sum())

    seq = d["seq"][keep_mask]
    mask = d["mask"][keep_mask]
    route = route[keep_mask]
    nfl_id = d["nfl_id"][keep_mask]
    season = d["season"][keep_mask]
    positions = meta["lined_up_position"][keep_mask]
    start_y = meta["start_y"][keep_mask]

    classes = sorted(pd.unique(route))
    y = np.array([classes.index(r) for r in route], dtype=np.int64)
    ctx = dict(seq=seq, mask=mask, y=y, n_cls=len(classes))

    print(f"G5: {len(y)} oyun ({n_dropped} nadir kayıt çıkarıldı), "
          f"{len(np.unique(nfl_id))} oyuncu, {len(classes)} sınıf", flush=True)

    def make_model(name, seed):
        if name == "1D-CNN + Artırma":
            return RouteSeqModel("1D-CNN", seed=seed, epochs=epochs, augment=True)
        return RouteSeqModel(name, seed=seed, epochs=epochs, augment=False)

    # ---- 1. Grouped CV (identical splits for every model)
    gkf_splits = list(GroupKFold(n_splits=n_splits).split(seq, y, groups=nfl_id))
    cv_rows = []
    for fold, (tr, te) in enumerate(gkf_splits):
        for name in args.models:
            t1 = time.time()
            pred = make_model(name, seed=fold).fit(ctx, tr).predict(ctx, te)
            sc = C1.scores(y[te], pred)
            cv_rows.append(dict(model=name, fold=fold, n_train=len(tr), n_test=len(te), **sc))
            print(f"  katman {fold} {name:<18s} makro-F1={sc['macro_f1']:.3f} "
                  f"({time.time() - t1:.1f}s)", flush=True)

    fold_df = pd.DataFrame(cv_rows)
    fold_df.to_csv(out_dir / "katman_metrikleri.csv", index=False)
    cv_summary = fold_df.groupby("model")[["macro_f1", "accuracy"]].agg(["mean", "std"])
    cv_summary.columns = [f"{a}_{b}" for a, b in cv_summary.columns]
    cv_summary = cv_summary.sort_values("macro_f1_mean", ascending=False)
    cv_summary.round(4).to_csv(out_dir / "ozet.csv")

    wide = fold_df.pivot_table(index="fold", columns="model", values="macro_f1")
    cv_tests = []
    for m in [x for x in args.models if x != "1D-CNN"]:
        t_stat, p_val = corrected_ttest(
            wide[m], wide["1D-CNN"], fold_df["n_train"].mean(), fold_df["n_test"].mean())
        cv_tests.append(dict(
            model=m,
            f1_diff_model_minus_cnn=(wide[m] - wide["1D-CNN"]).mean(),
            t_corrected=t_stat,
            p_corrected_t=p_val,
        ))
    cv_tests_df = pd.DataFrame(cv_tests)
    if not cv_tests_df.empty:
        cv_tests_df["p_holm"] = holm(cv_tests_df["p_corrected_t"])
    cv_tests_df.round(4).to_csv(out_dir / "test_cnn_karsilastirma.csv", index=False)

    # ---- 2. 2025 temporal split + McNemar
    tr_t = np.flatnonzero(season < 2025)
    te_t = np.flatnonzero(season == 2025)
    time_preds = {}
    time_rows = []
    for name in args.models:
        p = make_model(name, seed=0).fit(ctx, tr_t).predict(ctx, te_t)
        time_preds[name] = p
        time_rows.append(dict(model=name, **C1.scores(y[te_t], p)))
    time_df = pd.DataFrame(time_rows).sort_values("macro_f1", ascending=False).reset_index(drop=True)
    time_df.round(4).to_csv(out_dir / "zaman_testi.csv", index=False)

    mc_rows = []
    p_cnn = time_preds["1D-CNN"]
    for name in [x for x in args.models if x != "1D-CNN"]:
        n01, n10, chi, p_mc = C1.mcnemar(y[te_t], time_preds[name], p_cnn)
        mc_rows.append(dict(
            model=name,
            yalniz_model_dogru=n01,
            yalniz_cnn_dogru=n10,
            chi2=chi,
            p_mcnemar=p_mc,
        ))
    mcnemar_df = pd.DataFrame(mc_rows)
    mcnemar_df.round(4).to_csv(out_dir / "mcnemar.csv", index=False)

    best_model = time_df.iloc[0]["model"]
    p_best = time_preds[best_model]
    per_class = pd.DataFrame({
        "rota": classes,
        "ornek_2025": np.bincount(y[te_t], minlength=len(classes)),
        f"F1_{best_model}": f1_score(y[te_t], p_best, average=None, labels=range(len(classes)), zero_division=0),
        "F1_1D-CNN": f1_score(y[te_t], p_cnn, average=None, labels=range(len(classes)), zero_division=0),
    })
    per_class.round(4).to_csv(out_dir / "sinif_bazinda_f1.csv", index=False)

    cm = confusion_matrix(y[te_t], p_best, labels=range(len(classes)))
    C1.plot_confusion(cm, classes, out_dir / "karisiklik_matrisi.png")

    # ---- 3. Input window-length analysis (1.0 / 2.0 / 3.5 s with 1D-CNN)
    win_rows = []
    for sec, n_frames in WINDOWS:
        w_seq, w_mask = slice_window(seq, mask, n_frames)
        w_ctx = dict(seq=w_seq, mask=w_mask, y=y, n_cls=len(classes))
        p_w = RouteSeqModel("1D-CNN", seed=0, epochs=epochs).fit(w_ctx, tr_t).predict(w_ctx, te_t)
        sc = C1.scores(y[te_t], p_w)
        win_rows.append(dict(pencere_sn=sec, kare=n_frames, makro_f1=sc["macro_f1"], dogruluk=sc["accuracy"]))
    window_df = pd.DataFrame(win_rows)
    window_df.round(4).to_csv(out_dir / "pencere_analizi.csv", index=False)
    plot_window_curve(window_df, out_dir / "pencere_uzunlugu.png")

    # ---- 4. Error analysis on 2025 time test (best model)
    confused_df = top_confused_pairs(cm, classes, k=3)
    confused_df.round(4).to_csv(out_dir / "karisan_ciftler.csv", index=False)
    plot_confused_trajectories(seq[te_t], mask[te_t], y[te_t], p_best, confused_df,
                               classes, out_dir / "karisan_ciftler.png")

    pos_df = position_f1_table(y[te_t], p_best, positions[te_t], len(classes))
    pos_df.round(4).to_csv(out_dir / "pozisyon_f1.csv", index=False)
    plot_position_f1(pos_df, out_dir / "pozisyon_f1.png")

    center_df = center_proximity_analysis(y[te_t], p_best, start_y[te_t], classes)
    center_df.round(4).to_csv(out_dir / "saha_merkezi_analizi.csv", index=False)

    # Hypothesis lookups
    cnn_row = time_df[time_df["model"] == "1D-CNN"].iloc[0]
    alt_df = time_df[~time_df["model"].isin(["1D-CNN", "1D-CNN + Artırma"])]
    best_arch_row = alt_df.iloc[0] if not alt_df.empty else None
    aug_sub = time_df[time_df["model"] == "1D-CNN + Artırma"]
    aug_row = aug_sub.iloc[0] if not aug_sub.empty else None

    write_report(out_dir, dict(
        n_total=len(y),
        n_players=int(len(np.unique(nfl_id))),
        n_dropped=n_dropped,
        min_class=min_class,
        classes=classes,
        n_splits=n_splits,
        epochs=epochs,
        cv_summary=cv_summary,
        cv_tests=cv_tests_df,
        time_df=time_df,
        mcnemar_df=mcnemar_df,
        best_model=best_model,
        per_class=per_class,
        window_df=window_df,
        confused_df=confused_df,
        pos_df=pos_df,
        center_df=center_df,
        cnn_row=cnn_row,
        best_arch_row=best_arch_row,
        aug_row=aug_row,
    ))

    (out_dir / "calisma.json").write_text(
        json.dumps(dict(
            n=int(len(y)),
            n_dropped=n_dropped,
            classes=classes,
            models=args.models,
            best_model_2025=best_model,
            quick=args.quick,
            n_splits=n_splits,
            epochs=epochs,
            seconds=round(time.time() - t0, 2),
        ), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(time_df.round(3).to_string(index=False))
    print(f"Bitti: {out_dir}  ({time.time() - t0:.1f}s)")


if __name__ == "__main__":
    main()
