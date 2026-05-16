
# Flow Groups

Aggregates [csf_velocity](https://github.com/mariomjr1/csf_velocity) pipeline outputs across subjects, assigns them to user-defined groups (e.g. HC vs CI), separates the two acquisition types (**FreeBreath** and **PacedBreath**), and exports publication-ready spreadsheets for Prism or any statistical package.

---

## Quick start

```bash
# 1. Clone
git clone https://github.com/mariomjr1/flow_groups.git
cd flow_groups

# 2. Install Python dependencies
pip install -r gui/requirements.txt

# 3. Launch GUI
bash gui/run.sh Neuroimaging   # replace with your conda env name
```

---

## Data folder layout

Place each subject's csf_velocity outputs under `data/`, organised by subject ID and task:

```
data/
└── sub-7T0111CI110124/
    ├── FreeBreath/          ← csf_velocity output folder for FreeBreath run
    │   ├── velocity_amplitudes_summary.csv
    │   ├── velocity_stats.csv
    │   ├── csf_timeseries_stats.csv
    │   └── qc_metrics.csv
    └── PacedBreath/         ← csf_velocity output folder for PacedBreath run
        ├── velocity_amplitudes_summary.csv
        └── ...
```

> **Tip:** The GUI's **Scan subjects** button auto-detects `sub-*` folders and tries common folder names (`FreeBreath/`, `PacedBreath/`, `csf_output_FreeBreath/`, etc.). If the auto-detection doesn't match your naming, use the Browse buttons to point to each folder manually.

---

## GUI workflow

1. **Set data root** → Browse to the `data/` folder.
2. **Enter group names** → Type comma-separated names matching your study design (e.g. `HC, CI`).
3. **Scan subjects** → Auto-fills one row per `sub-*` folder.
4. **Assign groups** → Use the Group dropdown on each row to assign each subject.
5. **Check paths** → Verify or manually browse to the FreeBreath and PacedBreath output folders.
6. **Set output folder** → Defaults to `results/`.
7. **Build Spreadsheet** → Runs `aggregate.py`, outputs two CSVs.

---

## Outputs

| File | Format | Description |
|------|--------|-------------|
| `flow_groups_wide.csv` | One row per subject | All metrics as separate columns (`FreeBreath_mean_amp_cm_s`, `PacedBreath_bold_snr`, …). Ideal for Prism grouped analysis. |
| `flow_groups_long.csv` | One row per subject × task | Tidy format with `task` column. Useful for mixed-effects models. |

---

## Parameters extracted per subject × task

These are the columns populated in the output spreadsheets. Each column is prefixed with the task name in the wide-format file (e.g. `FreeBreath_mean_amp_cm_s`).

### Velocity amplitude (from `velocity_amplitudes_summary.csv`)

| Column | Description | Expected range |
|--------|-------------|----------------|
| `n_cycles` | Number of complete breath cycles analysed | 20–60 |
| `mean_amp_cm_s` | Mean per-cycle velocity amplitude — **primary outcome** | 0.5–15 cm/s |
| `se_amp_cm_s` | Standard error of the mean amplitude | — |
| `min_amp_cm_s` | Minimum single-cycle amplitude | — |
| `max_amp_cm_s` | Maximum single-cycle amplitude | — |

### Velocity time series (from `velocity_stats.csv`)

| Column | Description | Expected range |
|--------|-------------|----------------|
| `mean_velocity_cm_s` | Mean CSF velocity across all volumes | ±5 cm/s |
| `sd_velocity_cm_s` | Standard deviation of velocity | — |
| `p15_velocity_cm_s` | 15th-percentile velocity (no-flow baseline) | — |
| `n_volumes` | Number of MR volumes | 200–500 |

### Quality control (from `qc_metrics.csv`)

| Column | Description | Threshold |
|--------|-------------|-----------|
| `bold_snr` | BOLD signal-to-noise ratio (mean/SD) | ✓ >50, ⚠ 20–50, ✗ <20 |
| `motion_pct` | Motion outlier volumes (%) | ✓ <5%, ⚠ 5–15%, ✗ >15% |
| `p1p2_ratio` | p1/p2 phase modulation ratio | ✓ >1.5, ⚠ 1.0–1.5, ✗ <1.0 |
| `breath_rate_bpm` | Detected respiratory rate | ✓ 8–20, ⚠ 4–30, ✗ outside |
| `vel_resp_corr` | Absolute velocity–respiration correlation | ✓ >0.3, ⚠ 0.1–0.3, ✗ <0.1 |
| `qc_vel_amplitude` | Velocity amplitude from QC step | — |

### BOLD signal (from `csf_timeseries_stats.csv`)

| Column | Description |
|--------|-------------|
| `mean_bold_signal` | Mean BOLD signal in the CSF ROI (a.u.) |
| `sd_bold_signal` | SD of BOLD signal |
| `p15_bold_signal` | 15th-percentile BOLD (no-flow baseline) |

---

## Suggested Prism analysis

Import `flow_groups_wide.csv` into Prism as a **Grouped** table:

- **Rows** = subjects
- **Columns** = FreeBreath vs PacedBreath (two task columns)
- **Groups** = HC vs CI (defined by the `group` column — filter or separate sheets)

Recommended tests:

| Comparison | Test |
|------------|------|
| HC vs CI within one task | Unpaired t-test or Mann-Whitney |
| FreeBreath vs PacedBreath within one group | Paired t-test or Wilcoxon |
| Full 2×2 (group × task) | Two-way ANOVA with multiple comparisons |

Primary outcome: **`mean_amp_cm_s`** (mean per-cycle CSF velocity amplitude).

Secondary outcomes: `breath_rate_bpm`, `p1p2_ratio`, `bold_snr`.

---

## Command-line usage (without GUI)

```bash
python aggregate.py config.json results/
```

`config.json` format:

```json
{
  "subjects": [
    {
      "id":      "sub-7T0111CI110124",
      "group":   "CI",
      "session": "ses-01",
      "tasks": {
        "FreeBreath":  "data/sub-7T0111CI110124/FreeBreath",
        "PacedBreath": "data/sub-7T0111CI110124/PacedBreath"
      }
    }
  ]
}
```

---

## Dependencies

| Package | Purpose |
|---------|---------|
| `numpy` | Descriptive statistics on time series |
| `Pillow` | Optional — GUI plot thumbnails |

```bash
pip install -r gui/requirements.txt
```

---

## Repository layout

```
flow_groups/
├── aggregate.py        ← harvests metrics, writes CSVs
├── gui/
│   ├── app.py          ← tkinter GUI
│   ├── runner.py       ← thread-safe subprocess runner
│   ├── run.sh          ← launcher script
│   └── requirements.txt
├── data/               ← one sub-* folder per subject (gitignored)
└── results/            ← output spreadsheets (gitignored)
```
