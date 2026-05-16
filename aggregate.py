#!/usr/bin/env python3
"""
Flow Groups — CSF Velocity Group Aggregator

Reads csf_velocity pipeline outputs for multiple subjects, assigns them to
user-defined groups, and writes wide-format and long-format spreadsheets
ready for import into Prism or other statistical packages.

Usage:
    python aggregate.py <config.json> <output_dir>

Config JSON format:
    {
      "subjects": [
        {
          "id":      "sub-7T0111CI110124",
          "group":   "CI",
          "session": "ses-01",
          "tasks": {
            "FreeBreath":  "/path/to/csf_output_FreeBreath/",
            "PacedBreath": "/path/to/csf_output_PacedBreath/"
          }
        }
      ]
    }

Outputs (in output_dir):
    flow_groups_wide.csv   — one row per subject, one column per task×metric
    flow_groups_long.csv   — one row per subject×task
"""

import csv
import json
import os
import sys

import numpy as np


# ── Metric extraction ─────────────────────────────────────────────────────────

def _float(val):
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def extract_amplitude_summary(folder):
    """velocity_amplitudes_summary.csv → dict."""
    path = os.path.join(folder, "velocity_amplitudes_summary.csv")
    if not os.path.isfile(path):
        return {}
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return {}
    # If multiple run rows exist, take the first (or aggregate)
    if len(rows) == 1:
        row = rows[0]
    else:
        # Weighted mean across runs by n_cycles
        ns   = [_float(r.get("n_cycles", 0)) or 0 for r in rows]
        total = sum(ns) or 1
        amp_mean = sum((_float(r.get("mean_amp_cm_s")) or 0) * n
                       for r, n in zip(rows, ns)) / total
        se_pooled = float(np.sqrt(
            sum(((_float(r.get("se_amp_cm_s")) or 0) ** 2) * n
                for r, n in zip(rows, ns)) / total
        ))
        row = {
            "n_cycles":     str(int(total)),
            "mean_amp_cm_s": f"{amp_mean:.6f}",
            "se_amp_cm_s":   f"{se_pooled:.6f}",
            "min_amp_cm_s":  str(min(_float(r.get("min_amp_cm_s")) or 0 for r in rows)),
            "max_amp_cm_s":  str(max(_float(r.get("max_amp_cm_s")) or 0 for r in rows)),
        }
    return {
        "n_cycles":      _float(row.get("n_cycles")),
        "mean_amp_cm_s": _float(row.get("mean_amp_cm_s")),
        "se_amp_cm_s":   _float(row.get("se_amp_cm_s")),
        "min_amp_cm_s":  _float(row.get("min_amp_cm_s")),
        "max_amp_cm_s":  _float(row.get("max_amp_cm_s")),
    }


def extract_qc_metrics(folder):
    """qc_metrics.csv → dict."""
    path = os.path.join(folder, "qc_metrics.csv")
    if not os.path.isfile(path):
        return {}
    result = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            metric = row.get("metric", "").strip()
            value  = row.get("value",  "").strip()
            if "BOLD SNR" in metric:
                result["bold_snr"] = _float(value)
            elif "Motion outliers" in metric:
                result["motion_pct"] = _float(value)
            elif "p1/p2" in metric or "p1p2" in metric.lower():
                result["p1p2_ratio"] = _float(value)
            elif "Breath rate" in metric:
                result["breath_rate_bpm"] = _float(value)
            elif "correlation" in metric.lower():
                result["vel_resp_corr"] = _float(value)
            elif "Velocity amplitude" in metric:
                result["qc_vel_amplitude"] = _float(value)
    return result


def extract_velocity_stats(folder):
    """velocity_stats.csv → summary statistics computed from the time series."""
    path = os.path.join(folder, "velocity_stats.csv")
    if not os.path.isfile(path):
        return {}
    try:
        data = np.genfromtxt(path, delimiter=",", names=True,
                             dtype=None, encoding=None)
        vel = data["velocity_cm_s"].astype(float)
        return {
            "mean_velocity_cm_s": float(np.mean(vel)),
            "sd_velocity_cm_s":   float(np.std(vel, ddof=1)),
            "p15_velocity_cm_s":  float(np.percentile(vel, 15)),
            "n_volumes":          int(len(vel)),
        }
    except Exception:
        return {}


def extract_bold_stats(folder):
    """csf_timeseries_stats.csv → BOLD summary statistics."""
    path = os.path.join(folder, "csf_timeseries_stats.csv")
    if not os.path.isfile(path):
        return {}
    try:
        data = np.genfromtxt(path, delimiter=",", names=True,
                             dtype=None, encoding=None)
        csf = data["csf_signal"].astype(float)
        return {
            "mean_bold_signal": float(np.mean(csf)),
            "sd_bold_signal":   float(np.std(csf, ddof=1)),
            "p15_bold_signal":  float(np.percentile(csf, 15)),
        }
    except Exception:
        return {}


def harvest(folder):
    """Combine all metrics for one subject/task output folder."""
    if not folder or not os.path.isdir(folder):
        return {}
    m = {}
    m.update(extract_amplitude_summary(folder))
    m.update(extract_qc_metrics(folder))
    m.update(extract_velocity_stats(folder))
    m.update(extract_bold_stats(folder))
    return m


# ── Column registry ───────────────────────────────────────────────────────────

TASKS = ["FreeBreath", "PacedBreath"]

# (internal_key, human_label)  — defines column order in output CSVs
TASK_COLUMNS = [
    ("n_cycles",           "N Breath Cycles"),
    ("mean_amp_cm_s",      "Mean Velocity Amplitude (cm/s)"),
    ("se_amp_cm_s",        "SE Velocity Amplitude (cm/s)"),
    ("min_amp_cm_s",       "Min Velocity Amplitude (cm/s)"),
    ("max_amp_cm_s",       "Max Velocity Amplitude (cm/s)"),
    ("mean_velocity_cm_s", "Mean Velocity (cm/s)"),
    ("sd_velocity_cm_s",   "SD Velocity (cm/s)"),
    ("p15_velocity_cm_s",  "P15 Velocity (cm/s)"),
    ("n_volumes",          "N MR Volumes"),
    ("bold_snr",           "BOLD SNR"),
    ("motion_pct",         "Motion Outliers (%)"),
    ("p1p2_ratio",         "p1/p2 Modulation Ratio"),
    ("breath_rate_bpm",    "Breath Rate (bpm)"),
    ("vel_resp_corr",      "|vel-resp Correlation|"),
    ("qc_vel_amplitude",   "QC Velocity Amplitude (cm/s)"),
    ("mean_bold_signal",   "Mean BOLD Signal (a.u.)"),
    ("sd_bold_signal",     "SD BOLD Signal"),
    ("p15_bold_signal",    "P15 BOLD Signal (a.u.)"),
]


def _fmt(val):
    """Format a metric value for CSV output."""
    if val is None:
        return ""
    if isinstance(val, float):
        return f"{val:.6f}"
    return str(val)


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    if len(sys.argv) < 3:
        print("Usage: aggregate.py <config.json> <output_dir>")
        sys.exit(1)

    config_path = sys.argv[1]
    output_dir  = sys.argv[2]
    os.makedirs(output_dir, exist_ok=True)

    with open(config_path) as f:
        config = json.load(f)

    subjects = config.get("subjects", [])
    print(f"Processing {len(subjects)} subject(s)…\n")

    rows_wide = []
    rows_long = []
    missing   = []

    for sub in subjects:
        sub_id  = sub["id"]
        group   = sub.get("group", "")
        session = sub.get("session", "")
        tasks   = sub.get("tasks", {})

        wide_row = {"subject_id": sub_id, "group": group, "session": session}

        for task in TASKS:
            folder  = tasks.get(task, "")
            metrics = harvest(folder)

            if not metrics and folder:
                missing.append(f"{sub_id} / {task}: no data in {folder}")

            # Wide: prefix metric key with task name
            for key, _ in TASK_COLUMNS:
                wide_row[f"{task}_{key}"] = _fmt(metrics.get(key))

            # Long: one row per subject×task
            long_row = {
                "subject_id": sub_id,
                "group":      group,
                "session":    session,
                "task":       task,
                "folder":     folder,
            }
            for key, _ in TASK_COLUMNS:
                long_row[key] = _fmt(metrics.get(key))
            rows_long.append(long_row)

            amp = metrics.get("mean_amp_cm_s")
            n   = metrics.get("n_cycles")
            if amp is not None:
                print(f"  {sub_id:<26} {group:<8} {task:<12} "
                      f"mean_amp={amp:.3f} cm/s  n_cycles={int(n or 0)}")
            else:
                print(f"  {sub_id:<26} {group:<8} {task:<12} — no data")

        rows_wide.append(wide_row)

    if missing:
        print("\nWARNINGS (folders with no recognised outputs):")
        for m in missing:
            print(f"  {m}")

    # ── Wide CSV ──────────────────────────────────────────────────────────────
    wide_header = ["subject_id", "group", "session"]
    for task in TASKS:
        for key, _ in TASK_COLUMNS:
            wide_header.append(f"{task}_{key}")

    wide_path = os.path.join(output_dir, "flow_groups_wide.csv")
    with open(wide_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=wide_header, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows_wide)
    print(f"\nWide-format CSV  → {wide_path}")

    # ── Long CSV ──────────────────────────────────────────────────────────────
    long_header = (["subject_id", "group", "session", "task", "folder"]
                   + [key for key, _ in TASK_COLUMNS])

    long_path = os.path.join(output_dir, "flow_groups_long.csv")
    with open(long_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=long_header, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows_long)
    print(f"Long-format CSV  → {long_path}")

    # ── Summary ───────────────────────────────────────────────────────────────
    n_subs   = len(subjects)
    groups   = sorted(set(s.get("group", "") for s in subjects if s.get("group")))
    n_groups = len(groups)

    print(f"\nSummary:")
    print(f"  {n_subs} subject(s)  |  {n_groups} group(s): {', '.join(groups)}")
    for task in TASKS:
        n_task = sum(
            1 for s in subjects
            if os.path.isdir(s.get("tasks", {}).get(task, ""))
        )
        print(f"  {task}: {n_task} subject(s) with data")

    # Key=value for GUI parsing
    print(f"WIDE_CSV={wide_path}")
    print(f"LONG_CSV={long_path}")
    print(f"N_SUBJECTS={n_subs}")
    print(f"N_GROUPS={n_groups}")
    print(f"GROUPS={','.join(groups)}")
    print("DONE")


if __name__ == "__main__":
    main()
