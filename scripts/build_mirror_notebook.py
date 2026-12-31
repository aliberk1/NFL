"""Standalone flagship research notebook for Offensive Line Combine phase validation."""
from pathlib import Path
import nbformat

ROOT = Path(__file__).resolve().parents[1]


def source(name):
    text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
    text = text.replace('ROOT = Path(__file__).resolve().parents[1]', 'ROOT = WORK_DIR')
    text = text.replace('DATA = ROOT / "data/nfl-big-data-bowl-2027"', 'DATA = DATA_DIR')
    text = "\n".join(line for line in text.splitlines()
                     if not line.startswith("from analyze_mirror_protection import ")
                     and not line.startswith("from extract_mirror_features import "))
    return text.replace('if __name__ == "__main__":\n    main()', 'main()')


def main():
    md, code = nbformat.v4.new_markdown_cell, nbformat.v4.new_code_cell
    setup = """import os
from pathlib import Path
import platform
import numpy as np
import pandas as pd
import sklearn
from IPython.display import display, Image, Markdown

def resolve_data_dir() -> Path:
    if os.environ.get('NFL_DATA_DIR'):
        return Path(os.environ['NFL_DATA_DIR'])
    candidates = [
        Path.cwd() / 'data/nfl-big-data-bowl-2027',
        Path.cwd().parent / 'data/nfl-big-data-bowl-2027',
        Path('/kaggle/input/nfl-big-data-bowl-2027'),
        Path('/kaggle/input/nfl-big-data-bowl-2027/nfl-big-data-bowl-2027'),
        Path('/kaggle/input/competitions/nfl-big-data-bowl-2027'),
        Path('/kaggle/input/competitions/nfl-big-data-bowl-2027/nfl-big-data-bowl-2027'),
    ]
    for p in candidates:
        if (p / 'combine_tracking.csv').is_file() and (p / 'players.csv').is_file():
            return p
    if Path('/kaggle/input').exists():
        matches = sorted({m.parent.resolve() for m in Path('/kaggle/input').rglob('combine_tracking.csv')
                          if (m.parent / 'players.csv').is_file()})
        preferred = [m for m in matches if 'nfl-big-data-bowl-2027' in str(m)]
        if preferred:
            return preferred[0]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise RuntimeError(f'Multiple datasets found: {matches}. Set NFL_DATA_DIR explicitly.')
    raise FileNotFoundError('Competition CSVs not found; attach NFL Big Data Bowl 2027 or set NFL_DATA_DIR.')

DATA_DIR = resolve_data_dir()
WORK_DIR = Path(os.environ.get('NFL_WORK_DIR', '/kaggle/working' if Path('/kaggle').exists()
                            else str(Path.cwd() / 'notebook_output')))
WORK_DIR.mkdir(parents=True, exist_ok=True)
required = ['players.csv', 'combine_results.csv', 'combine_tracking.csv', 'games.csv',
            'player_play.csv'] + [f'game_tracking_{y}.csv' for y in (2023, 2024, 2025)]
missing = [f for f in required if not (DATA_DIR / f).is_file()]
assert not missing, f'Missing competition files in {DATA_DIR}: {missing}'
print({'python': platform.python_version(), 'numpy': np.__version__,
       'pandas': pd.__version__, 'sklearn': sklearn.__version__,
       'data_directory': str(DATA_DIR), 'output_directory': str(WORK_DIR)})
"""
    cells = [md("""# The Fastest Part Is the Exit
## Phase-Aware Validation of Offensive Line Combine Tracking Across Drills, Movements, and Rookie Pass Protection

**Methodological & Scouting Validation Study (NFL Big Data Bowl 2027).** This notebook
rebuilds the complete offensive line (C/G/T) Combine phase-segmentation audit across
all three OL footwork drills (`Pass-Pro Mirror Drill`, `5-Yard Wave Drill`, and
`Pass Rush Drop` — 470 accepted recordings), two-attempt trial repeatability bounds,
rookie one-on-one pass-protection out-of-time modeling (across binary pressure allowed
and continuous Next Gen Stats peak pressure probability), same-axis early-game lateral
movement transfer (`0–1.5 s`), and 400-replicate full-refit player bootstrap uncertainty.

CPU only; no external data or internet required. Attach the competition dataset and
run all cells. Physical Next Gen Stats tracking units are verified across the pipeline
(`x, y` in `yards`, `s` in `yd/s`, `a` in `yd/s²`, `10 Hz` sampling).
"""), code(setup), md("""## 1. Rookie Offensive Line Cohort Metadata

We restrict to offensive linemen (`C`, `G`, `T`) in their rookie regular season on
non-nullified plays. The downstream pass-protection analysis retains `C/G/T` game
alignments, an observed `pressure_allowed` and `peak_pressure_probability_allowed`
label, **exactly one encountered pass rusher**, and at least `100` eligible one-on-one
opportunities per player (`50` players, `20,853` snaps, `1,850` pressures).
"""), code(source("prepare_ol_metadata.py")), md("""## 2. Segment Functional Footwork from the Exit Sprint Across All Three OL Drills

Both spelling variants of the Mirror drill (`PASS_PRO-MIRROR_DRILL` and
`PASS_PRO_MIRROR_DRILL`) are combined. A sustained forward departure of `1.5 yards`
for four consecutive frames (`0.4 s`) relative to the initial five-frame median $x_0$
anchor defines exit onset. We require strictly increasing `10 Hz` timestamps with no
frame gaps above `0.21 s`, at least `3.0 seconds` of mirror tracking, and at least
two detected lateral reversals (`113` accepted players/attempts).

Five-frame quadratic Savitzky–Golay smoothing of $y(t)$ precedes differentiation to
compute lateral velocity $v_y(t)$ (`yd/s`). The two predeclared mirror-phase features
are `lateral_speed_p75` (75th percentile of $|v_y(t)|$ in `yd/s`) and
`reversal_recovery` (median ratio of post-turn to pre-turn lateral speed). We compare
these against `whole_drill_speed` (95th percentile of 3-frame median-smoothed total
speed $s(t)$ across the full recording).

We also audit `FIVE_YARD_WAVE_DRILL_SLIDE_AND_SHUFFLE` (`118` attempts) and
`PASS_RUSH_DROP` (`239` attempts, including `118` OL with two tracked repetitions)
to test whether exit-sprint dominance is universal across OL Combine drills and to
quantify trial-to-trial repeatability.
"""), code(source("extract_mirror_features.py")), md("""## 3. Out-of-Time Validation: Rookie One-on-One Pass Protection

The classic player baseline uses official `40-yard dash`, `10-yard split`,
`combine_weight`, `arm_length`, and position (`C/G/T`). We compare `Classic Combine`
alone, `Classic + Whole-Drill Speed`, and `Classic + Mirror-Phase Features` using
fixed `Ridge(alpha=10)` models under strict forward-year evaluation (`2023 -> 2024`
and `2023–2024 -> 2025`), with training-only imputation, scaling, and play-context
adjustment (`lined_up_position`, `offense_formation`, `down`, `yards_to_go`,
`dropback_duration`, and `duration_sq`).

Three outcome specifications are evaluated side-by-side:
1. **Primary (`primary_with_duration`):** Binary `pressure_allowed` adjusted for play context including dropback duration.
2. **Predeclared Sensitivity (`sensitivity_without_duration`):** Binary `pressure_allowed` without dropback duration.
3. **Continuous NGS Outcome (`continuous_pressure_probability`):** Context-adjusted `peak_pressure_probability_allowed` (where game split-half reliability increases from `r = 0.367` to `r = 0.696`).
"""), code(source("analyze_mirror_protection.py")), code("""display(Image(filename=str(WORK_DIR / 'reports/trenches/mirror_model_comparison.png')))
display(pd.read_csv(WORK_DIR / 'reports/trenches/mirror_forward_year_scores.csv'))
"""), md("""## 4. Intermediate Construct Validation: Early-Game Lateral Speed (0–1.5 s)

Specified after observing the primary pressure results, this check tests whether
Combine mirror lateral speed transfers directly to on-field lateral speed during the
first `1.5 seconds` after snap (`20,110` valid plays across the `50` linemen, `>= 50`
plays per player), using the exact same Savitzky–Golay differentiation (`yd/s`) and
training-only context adjustment (`lined_up_position`, `offense_formation`, `down`,
`yards_to_go`, `snap_speed`).
"""), code(source("extract_ol_movement.py")), code(source("analyze_ol_movement.py")), code("""display(Image(filename=str(WORK_DIR / 'reports/trenches/movement_bridge_results.png')))
display(pd.read_csv(WORK_DIR / 'reports/trenches/movement_forward_year_scores.csv'))
"""), md("""## 5. Diagnostic Visualization and Bilingual Interactive Explorer

Within-class percentile comparisons (`Spearman r = +0.005`) demonstrate that
exit-contaminated whole-drill speed and isolated mirror lateral speed produce nearly
orthogonal rankings. This section generates `mirror_phase_story.png`,
`mirror_ranking_shift.png`, and the standalone bilingual (`TR` / `EN`) interactive
explorer `mirror_explorer.html` covering all `113` accepted offensive linemen.
"""), code(source("mirror_measurement_report.py")), code("""display(Image(filename=str(WORK_DIR / 'reports/trenches/mirror_phase_story.png')))
display(Image(filename=str(WORK_DIR / 'reports/trenches/mirror_ranking_shift.png')))
"""), md("""## 6. Physical Invariance Checks and 400-Replicate Full-Refit Bootstrap

Seven synthetic checks verify exact invariance to coordinate translation, lateral
reflection, timestamp origin, and input row ordering, plus rejection of duplicate or
gapped frames and detection of synthetic reversals. The 2025 full-refit bootstrap
resamples whole training players within class and test players across `400`
replicates, refitting both play-context and player ridge models in every replicate.
"""), code(source("validate_mirror_study.py")), md("""## 7. Position Breakdown, Scouting Vignettes, Spearman–Brown Protocol, and Broadcast Animation

This final cell prints the exact position-unit breakdown (`Tackle` vs. `Interior G/C`),
the rookie pass-protection case summary (`Dominick Puni`, `Tyler Booker`, `Donovan Jackson`),
the Spearman–Brown Combine redesign table, and renders the English animated GIF
(`mirror_phase_animation_en.gif`) directly from the verified 10 Hz Combine traces.
"""), code("""import json, re
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation, PillowWriter
from scipy.stats import spearmanr

OUT = WORK_DIR / 'reports/trenches'
rank = pd.read_csv(OUT / 'mirror_measurement_rank_comparison.csv')
preds = pd.read_csv(OUT / 'mirror_predictions.csv')
audit = json.loads((OUT / 'mirror_feature_audit.json').read_text(encoding='utf-8'))
summary = json.loads((OUT / 'mirror_summary.json').read_text(encoding='utf-8'))

rank['unit'] = np.where(rank.nfl_position.eq('T'), 'Tackle (T)', 'Interior (G/C)')
pos_rows = []
for unit, grp in rank.groupby('unit'):
    rs, _ = spearmanr(grp.lateral_speed_p75, grp.whole_drill_speed)
    pos_rows.append({'unit': unit, 'players': len(grp), 'spearman_r': round(float(rs), 3),
                     'median_abs_shift_pp': round(float(grp.rank_difference_pp.abs().median()), 1)})
display(pd.DataFrame(pos_rows))

unit_mae = []
for yr in (2024, 2025):
    for var in ('primary_with_duration', 'continuous_pressure_probability'):
        sub = preds.loc[(preds.variant == var) & (preds.draft_year == yr)].copy()
        sub['unit'] = np.where(sub.nfl_position.eq('T'), 'Tackle (T)', 'Interior (G/C)')
        for unit, g in sub.groupby('unit'):
            c_mae = float((g.target - g.classic).abs().mean())
            m_mae = float((g.target - g.mirror_phase).abs().mean())
            unit_mae.append({'year': yr, 'variant': var, 'unit': unit, 'n': len(g),
                             'classic_mae': round(c_mae, 3), 'mirror_mae': round(m_mae, 3),
                             'delta_c_minus_m': round(c_mae - m_mae, 3)})
display(pd.DataFrame(unit_mae))

case_names = ['Dominick Puni', 'Tyler Booker', 'Donovan Jackson']
display(preds.loc[preds.display_name.isin(case_names) &
                  preds.variant.isin(['primary_with_duration', 'continuous_pressure_probability']),
                  ['display_name', 'draft_year', 'opportunities', 'variant', 'target']].round(2))

r1_obs = float(audit['pass_rush_drop_repeatability']['drop_lateral_speed_p75']['pearson_r'])
ryy_bin = float(summary['raw_game_split_half_correlation'])
ryy_cont = float(summary['continuous_pressure_prob_split_half_correlation'])
sb_rows = []
for label, r1, ks in [('Observed human-cued', r1_obs, (1, 2, 3)), ('Standardized cues (target)', 0.40, (1, 2, 3))]:
    for k in ks:
        rk = (k * r1) / (1.0 + (k - 1) * r1)
        sb_rows.append({'protocol': label, 'r1': round(r1, 3), 'reps_k': k, 'spearman_brown_rk': round(rk, 3),
                        'binary_ceiling': round(float(np.sqrt(rk * ryy_bin)), 3),
                        'continuous_ceiling': round(float(np.sqrt(rk * ryy_cont)), 3)})
display(pd.DataFrame(sb_rows))

html_text = (OUT / 'mirror_explorer.html').read_text(encoding='utf-8')
traces = json.loads(re.search(r'const rawData=(\\[.*?\\]);\\n', html_text, re.S).group(1).replace('<\\\\/', '</'))
by_name = {d['name']: d for d in traces}
p1, p2 = by_name['Donovan Jackson'], by_name['Darnell Wright']
fig, axes = plt.subplots(2, 2, figsize=(11.6, 6.8), dpi=110)
fig.patch.set_facecolor('#0f172a')
players = [
    (p1, 'Donovan Jackson (2025 G) — Fast Mirror Slide (+91 pp)\\nLateral: 94.1st pct | Whole-Drill: 2.9th pct'),
    (p2, 'Darnell Wright (2023 T) — Fast Exit Sprint (−89 pp)\\nLateral: 8.1st pct | Whole-Drill: 97.3rd pct'),
]
max_time, n_frames = 8.4, 43
for col, (p, title) in enumerate(players):
    ax_p, ax_s = axes[0, col], axes[1, col]
    for ax in (ax_p, ax_s):
        ax.set_facecolor('#1e293b')
        ax.tick_params(colors='#cbd5e1', labelsize=8.5)
        for sp in ax.spines.values():
            sp.set_color('#475569')
        ax.grid(linestyle=':', color='#334155', alpha=0.7)
    x, y, t, s, end = np.array(p['x']), np.array(p['y']), np.array(p['time']), np.array(p['s']), p['end']
    ax_p.plot(x[:end], y[:end], color='#38bdf8', lw=1.2, alpha=0.28)
    ax_p.plot(x[end - 1:], y[end - 1:], color='#f59e0b', lw=1.2, alpha=0.28)
    ax_p.axvline(p['x_exit'], color='#94a3b8', ls='--', lw=1.2, label='Exit Threshold (+1.5 yd)')
    ax_p.set_title(title, color='#f8fafc', fontsize=10, fontweight='bold', pad=8)
    ax_p.set(xlabel='Field x Coordinate (yards)', ylabel='Field y Coordinate (yards)')
    ax_p.xaxis.label.set_color('#cbd5e1'); ax_p.yaxis.label.set_color('#cbd5e1')
    ax_p.set_xlim(min(x) - 0.6, max(x) + 0.8); ax_p.set_ylim(min(y) - 0.6, max(y) + 0.6)
    ax_s.axvspan(t[end], max(t[-1], max_time), color='#f59e0b', alpha=0.16, label='Exit Sprint Window')
    ax_s.plot(t, s, color='#64748b', lw=1.0, alpha=0.3)
    ax_s.set(xlim=(0, max_time), ylim=(0, 6.8), xlabel='Time from Drill Start (seconds)', ylabel='Speed (yd/s)')
    ax_s.xaxis.label.set_color('#cbd5e1'); ax_s.yaxis.label.set_color('#cbd5e1')

artists = []
for col in (0, 1):
    lm, = axes[0, col].plot([], [], color='#38bdf8', lw=3.0, label='Mirror Phase (Lateral)' if col == 0 else None)
    le, = axes[0, col].plot([], [], color='#f59e0b', lw=3.2, label='Exit Sprint Phase' if col == 0 else None)
    dt, = axes[0, col].plot([], [], 'o', color='#ffffff', markersize=9, markeredgecolor='#0f172a', zorder=6)
    rv = axes[0, col].scatter([], [], color='#ef4444', s=45, zorder=5, label='Detected Reversal' if col == 0 else None)
    st, = axes[1, col].plot([], [], color='#f8fafc', lw=2.3, label='Total Speed s(t)' if col == 0 else None)
    sl, = axes[1, col].plot([], [], color='#38bdf8', lw=1.8, ls='--', label='Lateral Speed |vy(t)|' if col == 0 else None)
    sd, = axes[1, col].plot([], [], 'o', color='#ef4444', markersize=8, zorder=6)
    tx = axes[1, col].text(0.97, 0.90, '', transform=axes[1, col].transAxes, ha='right', color='#f8fafc', fontsize=8.2,
                           fontweight='bold', bbox=dict(boxstyle='round,pad=0.25', facecolor='#0f172a', edgecolor='#475569', alpha=0.88))
    artists.append((lm, le, dt, rv, st, sl, sd, tx))
axes[0, 0].legend(loc='upper right', fontsize=7.5, facecolor='#0f172a', edgecolor='#475569', labelcolor='#f8fafc')
axes[1, 0].legend(loc='upper left', fontsize=7.4, facecolor='#0f172a', edgecolor='#475569', labelcolor='#f8fafc')
fig.suptitle('NFL Big Data Bowl 2027 — Real 10 Hz Tracking: Mirror Lateral Phase vs. Finishing Exit Sprint',
             color='#38bdf8', fontsize=12.5, fontweight='bold', y=0.98)
fig.tight_layout(rect=[0, 0, 1, 0.94])

def update(frame_idx):
    cur_t = frame_idx * 0.2
    for (p, _), (lm, le, dt, rv, st, sl, sd, tx) in zip(players, artists):
        t, x, y, s, vy, end = np.array(p['time']), np.array(p['x']), np.array(p['y']), np.array(p['s']), np.array(p['vy']), p['end']
        idx = max(1, int(np.sum(t <= cur_t + 1e-6)))
        mir_end = min(idx, end)
        lm.set_data(x[:mir_end], y[:mir_end])
        le.set_data(x[end - 1:idx], y[end - 1:idx]) if idx > end else le.set_data([], [])
        dt.set_data([x[idx - 1]], [y[idx - 1]])
        turns = [ti for ti in p['turns'] if ti < idx]
        rv.set_offsets(np.column_stack([x[turns], y[turns]]) if turns else np.empty((0, 2)))
        st.set_data(t[:idx], s[:idx]); sl.set_data(t[:mir_end], vy[:mir_end]); sd.set_data([t[idx - 1]], [s[idx - 1]])
        tx.set_text(f"t = {t[idx - 1]:.1f} s | {'MIRROR PHASE' if idx <= end else 'EXIT SPRINT!'} | {s[idx - 1]:.2f} yd/s")
    return []

gif_out = OUT / 'mirror_phase_animation_en.gif'
FuncAnimation(fig, update, frames=n_frames, interval=140, blit=False).save(gif_out, writer=PillowWriter(fps=7))
plt.close(fig)
print(f'Saved English GIF: {gif_out} ({gif_out.stat().st_size} bytes)')
"""), md("""## Summary & Practical Takeaways for NFL Front Offices

1. **Universal Exit-Sprint Contamination (`470 / 470` OL Recordings):** Across `Pass-Pro Mirror` (`113/113`), `5-Yard Wave` (`118/118`), and `Pass Rush Drop` (`239/239`), maximum smoothed speed always occurs in the finishing sprint rather than the lateral or pass-set phase.
2. **Repeatability Explains Attenuation:** In two-attempt `Pass Rush Drop` data (`n = 118` paired OL), exit sprint speed repeats at `r = +0.510`, whereas reactive pass-set lateral speed repeats at `r = +0.104`, bounding downstream game correlations.
3. **Honest Out-of-Time Validation:** Removing the exit sprint prevents `whole_drill_speed` from degrading 2025 pass-protection predictions, but single-rep mirror features do not achieve statistically significant out-of-time improvements over classic Combine measurements (`2025` full-refit 95% CI: `[−0.264, +0.353]` percentage points).

Sources: [NFL Big Data Bowl 2027](https://www.kaggle.com/competitions/nfl-big-data-bowl-2027),
[Offensive Line Combine Drill Coaching Guide](https://coachesinsider.com/football/offensive-linemen-specific-combine-drills/).
""")]
    output = ROOT / "submission_mirror"
    output.mkdir(exist_ok=True)
    notebook = nbformat.v4.new_notebook(cells=cells, metadata={
        "kernelspec": {"name": "python3", "language": "python", "display_name": "Python 3"},
        "language_info": {"name": "python", "version": "3.10"}})
    nbformat.validate(notebook)
    nbformat.write(notebook, output / "mirror_phase_validation.ipynb")
    print(f"Built mirror notebook: {len(cells)} cells")


if __name__ == "__main__":
    main()
