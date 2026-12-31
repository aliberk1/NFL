# The Fastest Part Is the Exit
## Phase-Aware Validation of Offensive Line Combine Tracking Across Drills, Movements, and Rookie Pass Protection

### A Football Question Hiding Inside a Measurement Choice

The NFL Scouting Combine’s offensive line footwork drills—the **Pass-Pro Mirror Drill**, **5-Yard Wave Drill**, and **Pass Rush Drop**—are designed to evaluate short-area lateral agility, balance, and recovery. Yet a tracking file records everything between whistle and stop, not just the intended football task.

Auditing Next Gen Stats (NGS) Combine tracking (`10 Hz`, coordinates in `yards`, speed in `yd/s`) uncovers a universal measurement trap: **in 100.0% of accepted recordings across all three offensive line footwork drills (470 of 470 attempts), peak speed occurs during the finishing exit sprint**, after lateral or pass-set footwork has ended.

This raises a direct question for NFL front offices: *when we rank offensive linemen using Combine drill speed metrics, are we grading pass-protection footwork—or accidentally re-measuring straight-line sprint speed?*

We answer this via a four-stage validation funnel:
1. **Phase Isolation & Multi-Drill Audit:** Segment footwork from the exit sprint across all three OL drills (`470` attempts) and verify physical invariance.
2. **Ranking Shift & Repeatability:** Quantify ranking distortion and use two-attempt `Pass Rush Drop` data ($n = 118$ paired OL) to bound repeatability.
3. **Out-of-Time Pass Protection:** Across **50 rookie OL and 20,853 one-on-one snaps**, test mirror features over classic Combine metrics (`40-yard`, `10-yard split`, `weight`, `arm length`) on binary `pressure_allowed` and continuous NGS `peak_pressure_probability_allowed`.
4. **Early-Game Transfer:** Test whether Combine lateral speed transfers to `0–1.5 s` post-snap lateral speed (`20,110` plays).

Our takeaway is two-fold: **phase segmentation is mandatory** because whole-drill speed completely misranks lateral footwork ($r_s = +0.005$), while **rigorous out-of-time validation prevents false scouting claims**, showing that single-rep coach-cued drill features do not reliably beat classic Combine baselines (`2025` full-refit 95% CI: `[−0.264, +0.353]` pp).

![Figure 1. Real 10 Hz Combine tracking animation contrasting Donovan Jackson (94.1st lateral vs. 2.9th whole-drill percentile) and Darnell Wright (8.1st lateral vs. 97.3rd whole-drill percentile). Peak speed always spikes during the orange exit sprint, never during the blue lateral mirror phase.](figures/mirror_phase_animation_en.gif)

---

### 1. Isolate the Football Task Before Computing the Feature

In the `Pass-Pro Mirror Drill`, a lineman slides laterally to mirror a coach before sprinting forward (`+x`). Combining both spelling variants (`PASS_PRO-MIRROR_DRILL` and `PASS_PRO_MIRROR_DRILL`), `121` linemen (`C`, `G`, `T`) have tracking across 2023–2025.

We fix a geometric rule prior to outcome modeling:
- **Exit Onset:** First frame where forward displacement exceeds `1.5 yards` from the initial five-frame median anchor ($x_0$) for four consecutive frames (`0.4 s`).
- **Quality Filters:** Strictly increasing `10 Hz` timestamps (no gaps above `0.21 s`), at least `3.0 s` of mirror tracking, and at least two lateral reversals, yielding **113 accepted attempts (113 linemen)**; eight fail the reversal filter.
- **Mirror Features:** Lateral coordinates $y(t)$ are smoothed with a five-frame quadratic Savitzky–Golay filter before differentiation into $v_y(t)$ (`yd/s`):
  1. **Mirror Lateral Speed (`lateral_speed_p75`):** 75th percentile of $|v_y(t)|$ during the mirror phase (`yd/s`).
  2. **Post-Reversal Recovery (`reversal_recovery`):** Median ratio of mean $|v_y(t)|$ `0.3–0.6 s` after a reversal to `0.5–0.2 s` before it.
- **Whole-Drill Speed (`whole_drill_speed`):** 95th percentile of three-frame median-smoothed total speed $s(t)$ (`yd/s`) over the full recording.

![Figure 2. Field trajectories (top, yards) and speed profiles (bottom, yd/s) for the first accepted lineman per class. Across all 113 Mirror recordings, global peak speed occurs in the exit sprint.](figures/mirror_phase_story.png)

In **113 of 113 Mirror recordings (100.0%)**, global peak speed occurs after the `1.5-yard` exit threshold (`Figure 2`). Shifting the threshold to `1.0` or `2.0 yards` barely changes rankings (`Spearman r = 0.992` and `0.998` for `lateral_speed_p75`; `1.000` and `0.999` for `reversal_recovery`), and seven synthetic checks verify exact invariance to translation, lateral reflection, timestamp shifts, and row order.

Extending segmentation across the full OL footwork suite confirms universal exit-sprint dominance (`Table 1`):

| Offensive Line Combine Drill | Accepted Reps (Players) | Functional Footwork Phase | Peak Speed in Exit Sprint | Lateral vs. Whole-Drill ($r_s$) |
|---|---:|---|---:|---:|
| **Pass-Pro Mirror Drill** | 113 (113 OL) | Lateral mirror slide (`y` axis) | **100.0% (113 / 113)** | **+0.005** |
| **5-Yard Wave Drill** | 118 (118 OL) | Multi-directional shuffle before `-2.0 yd` exit | **100.0% (118 / 118)** | **−0.022** |
| **Pass Rush Drop** | 239 (120 OL) | Diagonal pass-set drop before `2.2 yd` finish | **100.0% (239 / 239)** | **+0.147** |

Among `109` linemen completing all three drills, whole-recording speeds correlate positively (`Wave vs. Drop` $r_s = +0.406$; `Mirror vs. Drop` $r_s = +0.296$) solely because all three measure finishing sprints, whereas isolated lateral speeds show weak cross-drill agreement ($r_s = -0.005\text{ to }+0.224$).

---

### 2. Re-Ranking Consequences and Trial Repeatability Bounds

Whole-drill speed and mirror lateral speed produce nearly orthogonal rankings (`pooled Spearman r = +0.005`; within-class $r_s = -0.046, +0.268, -0.283$ across 2023–2025). Within-class percentiles shift by a median of **32.4, 21.4, and 32.4 pp** (`Figure 3A`). In 2025, each metric puts nine linemen in the top quartile (`≥75th pct`), yet **only one lineman appears in both**. Prominent starters swing dramatically once the exit sprint is removed: **Donovan Jackson** (`2.9th` vs. `94.1st`, `+91.2 pp`), **Dominick Puni** (`7.1st` vs. `95.2nd`, `+88.1 pp`), **Darnell Wright** (`97.3rd` vs. `8.1st`, `−89.2 pp`), and **Tyler Booker** (`100.0th` vs. `5.9th`, `−94.1 pp`).

![Figure 3. Left: Within-class percentile shifts between exit-contaminated whole-drill speed and isolated mirror lateral speed (Spearman r = +0.005). Right: Universal 100% exit-sprint peak dominance across all three OL drills (470 reps) and 2-rep Pass Rush Drop repeatability.](figures/mirror_ranking_shift.png)

Why avoid treating single-rep lateral speed as a standalone draft grade? In `Pass Rush Drop`, **118 linemen logged two tracked attempts** (`Figure 3B`):
- **Exit-sprint speed (whole-drill):** moderately repeatable (`Pearson r = +0.510`, `Spearman r = +0.510`).
- **Pass-set lateral speed:** low repeatability (`Pearson r = +0.104`, `Spearman r = +0.120`; kick-slide depth `r_s = +0.230`).

Unlike a self-paced `40-yard dash`, OL footwork drills are paced by coaches. By psychometric attenuation ($r_{XY} \le \sqrt{r_{XX} \cdot r_{YY}}$), `r_XX = 0.104` caps single-rep correlation with NFL outcomes at **`0.195`** for binary pressure (`r_YY = 0.367`) and **`0.268`** for continuous pressure probability (`r_YY = 0.696`).

---

### 3. Out-of-Time Validation on Rookie Pass Protection

We link the Mirror cohort to rookie regular-season non-nullified plays at `C`, `G`, or `T` facing **exactly one pass rusher** (`≥100` snaps per player), yielding **50 rookie linemen (`17` in 2023, `16` in 2024, `17` in 2025), 20,853 snaps, and 1,850 pressures allowed**.

All context adjustments, imputations, and scalers are fit strictly on training classes (`2023 → 2024` and `2023–2024 → 2025`) with zero player overlap. We test three outcomes (`Table 2`, `Figure 4`):
1. **Primary (Binary `pressure_allowed`, Duration-Adjusted):** Training-only logistic regression adjusts for lineup, formation, down, yards to go, dropback duration, and duration squared; targets are mean observed-minus-expected pressure (`pp`, negative = better pass protection).
2. **Sensitivity (Binary, No Duration):** Omits dropback duration.
3. **Continuous NGS Sensitivity (`peak_pressure_probability_allowed`):** Split-half game reliability nearly doubles from `r = 0.367` to **`r = 0.696`**.

Fixed `Ridge(alpha=10)` models compare **Classic Combine** (`40-yard`, `10-yard split`, `weight`, `arm length`, position), **+ Whole-Drill Speed**, and **+ Mirror-Phase Features**:

| Outcome Specification | Test ($n$) | Mean Ref | Classic | + Whole-Drill | + Mirror-Phase | Mirror vs. Classic $\Delta$ MAE (95% CI) |
|---|---:|---:|---:|---:|---:|---:|
| **Primary: Binary (Duration-Adj.)** | 2024 ($16$) | 1.971 | 1.972 | 1.922 | **1.909** | +0.062 pp `[−0.171, +0.332]` |
| **Primary: Binary (Duration-Adj.)** | 2025 ($17$) | **2.405** | 2.502 | 2.652 | 2.482 | +0.019 pp `[−0.105, +0.135]` |
| **Sensitivity: Binary (No Duration)** | 2024 ($16$) | 1.996 | 1.876 | **1.871** | 1.888 | −0.012 pp `[−0.123, +0.103]` |
| **Sensitivity: Binary (No Duration)** | 2025 ($17$) | **2.325** | 2.351 | 2.446 | 2.365 | −0.014 pp `[−0.110, +0.081]` |
| **Continuous: Peak Pressure Prob.** | 2024 ($16$) | 2.107 | 2.101 | **2.087** | 2.113 | −0.011 pp `[−0.205, +0.186]` |
| **Continuous: Peak Pressure Prob.** | 2025 ($17$) | 2.164 | 2.189 | 2.215 | **2.157** | +0.032 pp `[−0.139, +0.195]` |

![Figure 4. Out-of-time rookie one-on-one pass-protection MAE (pp) across binary duration-adjusted pressure, binary no-duration sensitivity, and continuous NGS peak pressure probability.](figures/mirror_model_comparison.png)

Three empirical lessons stand out:
- **Exit-contaminated whole-drill speed degrades 2025 prediction across every specification** (`2.502 → 2.652`, `2.351 → 2.446`, `2.189 → 2.215 pp`).
- **Mirror features directionalize properly in 2025** on primary binary (`2.502 → 2.482 pp`) and continuous probability (`2.189 → 2.157 pp`, RMSE `2.639 → 2.532 pp`), yet **400 full-refit player bootstraps** yield a 2025 primary CI of **`[−0.264, +0.353] pp`** (statistically indistinguishable from zero).
- **Scouting & Position Check:** Across 113 OL, rank distortion hits **Tackles (`n = 45`, $r_s = -0.102$, median shift `29.4 pp`)** harder than **Interior OL (`G/C`, `n = 68`, $r_s = +0.061$, `24.3 pp`)**. Mirror features lower primary MAE for Tackles in 2024 (`2.220 → 2.177 pp`) and 2025 (`2.935 → 2.736 pp`; continuous `2.805 → 2.543 pp`), while Interior flips sign (`+0.081` vs. `−0.106 pp`)—consistent with open-space edge protection, though small subgroups (`n = 7–10`) preclude definitive claims. Rookie outcomes show both traps: whole-drill speed buried **Dominick Puni** (`7.1st pct` → `−2.00` / `−2.82 pp`, `557` snaps), whereas single-rep mirror speed ranked **Tyler Booker** `5.9th pct` despite elite protection (`−2.56` / `−2.99 pp`, `532` snaps) and **Donovan Jackson** `94.1st pct` despite `+2.12 pp` (`391` snaps).

---

### 4. Construct Check: Early-Game Lateral Speed Transfer

Across **20,110 pass-protection plays** (`0–1.5 s` post-snap, `≥50` per lineman), on-field early lateral speed is highly reliable across games (**split-half `r = 0.797`**), yet correlates weakly with Combine mirror speed (**`r = +0.053` pooled**; **`r = +0.120` within year/position**) and does not improve forward-year MAE (`0.0916 → 0.0923 yd/s` in 2024; `0.1070 → 0.1087 yd/s` in 2025; `Figure 5`). Early game velocity reflects scheme and rusher alignment rather than unconstrained maximum speed.

![Figure 5. Early-game lateral speed (0–1.5 s post-snap, 20,110 plays) versus Combine mirror lateral speed by position (left) and forward-year MAE (right).](figures/movement_bridge_results.png)

---

### 5. Actionable Recommendations for NFL Teams and Combine Design

1. **Gate Combine Pipelines by Phase, Not Filename:** Isolate lateral/pass-set windows before the `1.5–2.2 yard` exit sprint and audit trajectories visually via `mirror_explorer.html` (generated in the attached Kaggle Notebook output).
2. **Redesign the Mirror Protocol Quantitatively:** Under human-cued reliability (`r_1 = 0.104`), Spearman–Brown ($r_k = \frac{k r_1}{1 + (k-1)r_1}$) shows 3 reps reach only `r_3 = 0.257` (continuous ceiling `0.423`). Standardized light/screen cues (`r_1 ≈ 0.40`) plus `2–3` reps lift reliability to **`0.571–0.667`** (ceiling **`0.631–0.681`**).
3. **Require Four-Stage Validation:** Demand phase isolation, multi-rep reliability, same-axis transfer, and out-of-time gain over classic Combine baselines before adjusting draft grades.

### Reproducibility and Sources

All tables, figures, and invariance checks run on CPU from the [NFL Big Data Bowl 2027 CSVs](https://www.kaggle.com/competitions/nfl-big-data-bowl-2027) with zero external data. Drill context follows [Landow & Jarmon’s coaching guide](https://coachesinsider.com/football/offensive-linemen-specific-combine-drills/).
