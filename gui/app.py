#!/usr/bin/env python3
"""
Flow Groups GUI

Aggregates csf_velocity pipeline outputs across subjects, assigns groups,
and exports wide-format and long-format spreadsheets for Prism / statistical
analysis.

Run via:  bash run.sh [conda_env_name]
"""

import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

SCRIPTS_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).parent))
from runner import ScriptRunner

TASKS = ["FreeBreath", "PacedBreath"]

# ── Reusable widgets ───────────────────────────────────────────────────────────

class PathRow(ttk.Frame):
    def __init__(self, parent, label="", mode="file", filetypes=None,
                 on_change=None, label_width=20, **kwargs):
        super().__init__(parent, **kwargs)
        self._mode      = mode
        self._filetypes = filetypes or [("All", "*.*")]
        self._on_change = on_change
        if label:
            ttk.Label(self, text=label, width=label_width,
                      anchor="w").pack(side="left")
        self.var = tk.StringVar()
        self.var.trace_add("write", self._changed)
        ttk.Entry(self, textvariable=self.var).pack(
            side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(self, text="Browse…", width=9,
                   command=self._browse).pack(side="left")

    def _browse(self):
        if self._mode == "dir":
            p = filedialog.askdirectory()
        else:
            p = filedialog.askopenfilename(filetypes=self._filetypes)
        if p:
            self.var.set(p)

    def _changed(self, *_):
        if self._on_change:
            self._on_change(self.var.get())

    def get(self):  return self.var.get().strip()
    def set(self, v): self.var.set(str(v))


class Console(ttk.Frame):
    _TAGS = {"error": "#f44747", "warn": "#dcdcaa",
             "ok": "#4ec9b0", "info": "#9cdcfe", "dim": "#6a6a6a"}

    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        self._text = tk.Text(self, bg="#1e1e1e", fg="#d4d4d4",
                             font=("Menlo", 11), wrap="word",
                             state="disabled", relief="flat")
        sb = ttk.Scrollbar(self, command=self._text.yview)
        self._text["yscrollcommand"] = sb.set
        sb.pack(side="right", fill="y")
        self._text.pack(side="left", fill="both", expand=True)
        for name, colour in self._TAGS.items():
            self._text.tag_config(name, foreground=colour)

    def append(self, line, tag=None):
        if tag is None:
            low = line.lower()
            if any(w in low for w in ("error", "traceback", "failed")):
                tag = "error"
            elif "warning" in low:
                tag = "warn"
            elif any(w in low for w in ("✓", "done", "→", "complete")):
                tag = "ok"
            elif line.startswith("["):
                tag = "info"
        self._text.config(state="normal")
        self._text.insert("end", line + "\n", tag or "")
        self._text.see("end")
        self._text.config(state="disabled")

    def clear(self):
        self._text.config(state="normal")
        self._text.delete("1.0", "end")
        self._text.config(state="disabled")

    def separator(self):
        self.append("─" * 68, "dim")


# ── Subject row ────────────────────────────────────────────────────────────────

class SubjectRow(ttk.Frame):
    """
    One row in the subject table:
      [Subject ID] [Group ▼] [Session] [FreeBreath folder][…] [PacedBreath folder][…] [✕]
    """

    def __init__(self, parent, on_remove, group_names, **kwargs):
        super().__init__(parent, **kwargs)
        self._on_remove  = on_remove
        self._group_names = group_names

        # Subject ID
        self.id_var = tk.StringVar()
        ttk.Entry(self, textvariable=self.id_var,
                  width=22).pack(side="left", padx=(0, 4))

        # Group combobox
        self.group_var = tk.StringVar()
        self._group_cb = ttk.Combobox(self, textvariable=self.group_var,
                                      width=12, state="normal")
        self._group_cb["values"] = group_names
        if group_names:
            self.group_var.set(group_names[0])
        self._group_cb.pack(side="left", padx=(0, 4))

        # Session
        self.session_var = tk.StringVar()
        ttk.Entry(self, textvariable=self.session_var,
                  width=8).pack(side="left", padx=(0, 6))

        # Task folders
        self._task_vars = {}
        for task in TASKS:
            v = tk.StringVar()
            self._task_vars[task] = v
            ttk.Entry(self, textvariable=v, width=28).pack(
                side="left", padx=(0, 2))
            ttk.Button(self, text="…", width=2,
                       command=lambda t=task: self._browse(t)).pack(
                side="left", padx=(0, 6))

        # Remove
        ttk.Button(self, text="✕", width=2,
                   command=lambda: on_remove(self)).pack(side="left")

    def _browse(self, task):
        p = filedialog.askdirectory(title=f"Select {task} output folder")
        if p:
            self._task_vars[task].set(p)
            # Auto-fill subject ID from path if empty
            if not self.id_var.get():
                parts = Path(p).parts
                for part in reversed(parts):
                    if re.match(r"sub-", part, re.IGNORECASE):
                        self.id_var.set(part)
                        break

    def refresh_groups(self, group_names):
        self._group_cb["values"] = group_names

    def get(self):
        return {
            "id":      self.id_var.get().strip(),
            "group":   self.group_var.get().strip(),
            "session": self.session_var.get().strip(),
            "tasks":   {t: self._task_vars[t].get().strip() for t in TASKS},
        }

    def populate(self, sub_id="", group="", session="", tasks=None):
        if sub_id:   self.id_var.set(sub_id)
        if group:    self.group_var.set(group)
        if session:  self.session_var.set(session)
        for task, path in (tasks or {}).items():
            if task in self._task_vars and path:
                self._task_vars[task].set(path)


# ── Subject table ──────────────────────────────────────────────────────────────

class SubjectTable(ttk.Frame):
    """Scrollable table of SubjectRow widgets with a column header."""

    def __init__(self, parent, group_names_var, **kwargs):
        super().__init__(parent, **kwargs)
        self._group_names_var = group_names_var
        self._rows = []

        # Column header
        hdr = ttk.Frame(self)
        hdr.pack(fill="x", pady=(0, 2))
        for text, width in [("Subject ID", 22), ("Group", 12), ("Session", 8),
                             ("FreeBreath output folder", 30),
                             ("PacedBreath output folder", 30)]:
            ttk.Label(hdr, text=text, width=width, anchor="w",
                      font=("Helvetica", 10, "bold")).pack(side="left", padx=2)

        # Scrollable body
        canvas = tk.Canvas(self, borderwidth=0, highlightthickness=0, height=260)
        vsb    = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        self._body = ttk.Frame(canvas, padding=(0, 2))
        self._win  = canvas.create_window((0, 0), window=self._body, anchor="nw")
        self._body.bind("<Configure>",
                        lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",
                    lambda e: canvas.itemconfig(self._win, width=e.width))
        canvas.bind_all("<MouseWheel>",
                        lambda e: canvas.yview_scroll(-1 * (e.delta // 120), "units"))

    def _group_names(self):
        return [n.strip() for n in
                self._group_names_var.get().split(",") if n.strip()]

    def add_row(self, sub_id="", group="", session="", tasks=None):
        row = SubjectRow(self._body, self._remove_row, self._group_names())
        row.pack(fill="x", pady=2)
        if sub_id or group or session or tasks:
            row.populate(sub_id, group, session, tasks)
        self._rows.append(row)
        return row

    def _remove_row(self, row):
        row.destroy()
        self._rows.remove(row)

    def refresh_group_dropdowns(self):
        names = self._group_names()
        for row in self._rows:
            row.refresh_groups(names)

    def get_subjects(self):
        subs = []
        for row in self._rows:
            d = row.get()
            if d["id"]:
                subs.append(d)
        return subs

    def clear(self):
        for row in list(self._rows):
            row.destroy()
        self._rows.clear()


# ── Helpers ───────────────────────────────────────────────────────────────────

def _parse_kv(lines):
    data = {}
    for line in lines:
        m = re.match(r"^([A-Z][A-Z0-9_]+)=(.+)$", line)
        if m:
            data[m.group(1)] = m.group(2).strip()
    return data


def _find_task_folder(sub_folder, task):
    """
    Try common naming conventions for a task's csf_velocity output folder
    inside a subject directory.
    """
    tag = task.lower()
    candidates = [
        os.path.join(sub_folder, task),
        os.path.join(sub_folder, tag),
        os.path.join(sub_folder, f"csf_output_{task}"),
        os.path.join(sub_folder, f"csf_output_{tag}"),
        os.path.join(sub_folder, f"task-{task}_csf_output"),
        os.path.join(sub_folder, "csf_output"),   # single-task fallback
    ]
    for c in candidates:
        if os.path.isdir(c):
            return c
    return ""


# ── Main application ───────────────────────────────────────────────────────────

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Flow Groups — CSF Velocity Aggregator")
        self.geometry("1080x880")
        self.minsize(900, 700)
        self._out_lines = []
        self._build()

    def _build(self):
        # ── Header ────────────────────────────────────────────────────────────
        hdr = ttk.Frame(self, padding=(10, 8, 10, 0))
        hdr.pack(fill="x")
        ttk.Label(hdr, text="Flow Groups — CSF Velocity Aggregator",
                  font=("Helvetica", 16, "bold")).pack(side="left")
        ttk.Label(hdr, text="Python:", foreground="gray").pack(side="right",
                                                                padx=(8, 0))
        self._python_var = tk.StringVar(value=sys.executable)
        ttk.Entry(hdr, textvariable=self._python_var,
                  width=36).pack(side="right", padx=(4, 0))

        # Conda env shortcut
        env_row = ttk.Frame(self, padding=(10, 2, 10, 0))
        env_row.pack(fill="x")
        ttk.Label(env_row, text="Conda env:", foreground="gray").pack(side="left")
        self._conda_var = tk.StringVar()
        ttk.Entry(env_row, textvariable=self._conda_var, width=16).pack(
            side="left", padx=(4, 2))
        ttk.Button(env_row, text="Apply",
                   command=self._apply_conda).pack(side="left")

        ttk.Separator(self).pack(fill="x", padx=10, pady=6)

        # ── Quick Setup ───────────────────────────────────────────────────────
        qs = ttk.LabelFrame(self, text="Quick Setup", padding=(10, 6))
        qs.pack(fill="x", padx=10, pady=(0, 6))

        dr = ttk.Frame(qs)
        dr.pack(fill="x")
        ttk.Label(dr, text="Data root folder:", width=20,
                  anchor="w").pack(side="left")
        self._data_root_var = tk.StringVar()
        ttk.Entry(dr, textvariable=self._data_root_var).pack(
            side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(dr, text="Browse…", width=9,
                   command=self._browse_data_root).pack(side="left", padx=(0, 8))
        ttk.Button(dr, text="Scan subjects",
                   command=self._scan_subjects).pack(side="left")

        gr = ttk.Frame(qs)
        gr.pack(fill="x", pady=(6, 0))
        ttk.Label(gr, text="Group names (comma-separated):", width=30,
                  anchor="w").pack(side="left")
        self._group_names_var = tk.StringVar(value="HC, CI")
        ttk.Entry(gr, textvariable=self._group_names_var,
                  width=30).pack(side="left", padx=(0, 8))
        ttk.Button(gr, text="Update dropdowns",
                   command=self._refresh_groups).pack(side="left")
        ttk.Label(gr, text="  (e.g. HC, CI  or  Control, Patient)",
                  foreground="gray").pack(side="left")

        # ── Subject table ─────────────────────────────────────────────────────
        tbl_frame = ttk.LabelFrame(self, text="Subjects", padding=(8, 6))
        tbl_frame.pack(fill="both", expand=True, padx=10, pady=(0, 6))

        self._table = SubjectTable(tbl_frame, self._group_names_var)
        self._table.pack(fill="both", expand=True)

        add_row = ttk.Frame(tbl_frame)
        add_row.pack(fill="x", pady=(6, 0))
        ttk.Button(add_row, text="+ Add subject",
                   command=lambda: self._table.add_row()).pack(side="left")
        ttk.Button(add_row, text="Clear all",
                   command=self._table.clear).pack(side="left", padx=8)
        ttk.Label(add_row,
                  text="Tip: place each subject's csf_velocity output in "
                       "data/<subject_id>/FreeBreath/ and /PacedBreath/",
                  foreground="gray").pack(side="left", padx=8)

        # ── Output settings ───────────────────────────────────────────────────
        out_frame = ttk.Frame(self, padding=(10, 0))
        out_frame.pack(fill="x")
        ttk.Label(out_frame, text="Output folder:", width=20,
                  anchor="w").pack(side="left")
        self._output_dir_var = tk.StringVar(
            value=str(SCRIPTS_ROOT / "results"))
        ttk.Entry(out_frame, textvariable=self._output_dir_var).pack(
            side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(out_frame, text="Browse…", width=9,
                   command=lambda: self._output_dir_var.set(
                       filedialog.askdirectory() or self._output_dir_var.get())
                   ).pack(side="left")

        ttk.Separator(self).pack(fill="x", padx=10, pady=6)

        # ── Run row ───────────────────────────────────────────────────────────
        run_row = ttk.Frame(self, padding=(10, 0))
        run_row.pack(fill="x")
        self._status_var = tk.StringVar(value="Ready")
        self._runner     = ScriptRunner(self)
        self._run_btn    = ttk.Button(run_row, text="▶  Build Spreadsheet",
                                      command=self._run)
        self._run_btn.pack(side="left")
        self._progress = ttk.Progressbar(run_row, mode="indeterminate", length=200)
        self._progress.pack(side="left", padx=12)

        # ── Results ───────────────────────────────────────────────────────────
        self._results_frame = ttk.LabelFrame(self, text="Results", padding=(10, 6))
        self._results_frame.pack(fill="x", padx=10, pady=(6, 0))
        self._wide_lbl = ttk.Label(self._results_frame, text="Wide CSV: —")
        self._wide_lbl.pack(anchor="w")
        self._long_lbl = ttk.Label(self._results_frame, text="Long CSV: —")
        self._long_lbl.pack(anchor="w")
        self._summary_lbl = ttk.Label(self._results_frame, text="")
        self._summary_lbl.pack(anchor="w")
        ttk.Button(self._results_frame, text="Open results folder",
                   command=self._open_results).pack(anchor="w", pady=(4, 0))

        # ── Console ───────────────────────────────────────────────────────────
        con_frame = ttk.LabelFrame(self, text="Console", padding=(6, 4))
        con_frame.pack(fill="x", padx=10, pady=(6, 4))
        con_frame.configure(height=160)
        con_frame.pack_propagate(False)
        self._console = Console(con_frame)
        self._console.pack(fill="both", expand=True)
        ttk.Button(con_frame, text="Clear",
                   command=self._console.clear).pack(side="right", pady=(2, 0))

        # ── Status bar ────────────────────────────────────────────────────────
        ttk.Label(self, textvariable=self._status_var,
                  relief="sunken", anchor="w",
                  padding=(6, 2)).pack(fill="x", side="bottom")

        # Default: pre-populate data root if data/ folder exists
        default_data = SCRIPTS_ROOT / "data"
        if default_data.is_dir():
            self._data_root_var.set(str(default_data))

    # ── Conda ─────────────────────────────────────────────────────────────────

    def _apply_conda(self):
        env = self._conda_var.get().strip()
        if not env:
            return
        for base in [Path.home() / "anaconda3", Path.home() / "miniconda3",
                     Path("/opt/anaconda3"), Path("/opt/miniconda3")]:
            cand = base / "envs" / env / "bin" / "python"
            if cand.exists():
                self._python_var.set(str(cand))
                self._status_var.set(f"Python → {cand}")
                return
        messagebox.showwarning("Not found",
                               f"Conda env '{env}' not found. Browse manually.")

    # ── Data root / scanning ──────────────────────────────────────────────────

    def _browse_data_root(self):
        p = filedialog.askdirectory(title="Select data root folder")
        if p:
            self._data_root_var.set(p)

    def _scan_subjects(self):
        root = self._data_root_var.get().strip()
        if not os.path.isdir(root):
            messagebox.showerror("Error", "Set a valid data root folder first.")
            return

        sub_dirs = sorted(
            d for d in glob.glob(os.path.join(root, "sub-*"))
            if os.path.isdir(d)
        )
        if not sub_dirs:
            messagebox.showinfo("Scan", "No sub-* folders found in the data root.")
            return

        self._table.clear()
        groups = [n.strip() for n in
                  self._group_names_var.get().split(",") if n.strip()]
        default_group = groups[0] if groups else ""

        for sub_dir in sub_dirs:
            sub_id = os.path.basename(sub_dir)
            tasks  = {t: _find_task_folder(sub_dir, t) for t in TASKS}
            self._table.add_row(sub_id=sub_id, group=default_group, tasks=tasks)

        self._console.append(
            f"Found {len(sub_dirs)} subject folder(s) in {root}", "ok")

    def _refresh_groups(self):
        self._table.refresh_group_dropdowns()

    # ── Run ───────────────────────────────────────────────────────────────────

    def _run(self):
        subjects = self._table.get_subjects()
        if not subjects:
            messagebox.showerror("Error", "Add at least one subject.")
            return

        output_dir = self._output_dir_var.get().strip()
        if not output_dir:
            messagebox.showerror("Error", "Specify an output folder.")
            return

        script = SCRIPTS_ROOT / "aggregate.py"
        if not script.exists():
            messagebox.showerror("Error", f"Script not found:\n{script}")
            return

        # Write temp config JSON
        config = {"subjects": subjects}
        tmp    = tempfile.NamedTemporaryFile(mode="w", suffix=".json",
                                             delete=False, encoding="utf-8")
        json.dump(config, tmp, indent=2)
        tmp.close()
        self._tmp_config = tmp.name

        python_exe = self._python_var.get() or sys.executable
        cmd = [python_exe, str(script), tmp.name, output_dir]

        self._out_lines = []
        self._console.separator()
        self._console.append(
            f"[Aggregate]  {len(subjects)} subject(s)…", "info")
        self._console.separator()
        self._run_btn.config(state="disabled")
        self._progress.start(10)
        self._status_var.set("Building spreadsheet…")

        self._runner.run(cmd=cmd, cwd=str(SCRIPTS_ROOT),
                         on_line=self._on_line, on_done=self._done)

    def _on_line(self, line):
        self._console.append(line)
        self._out_lines.append(line)

    def _done(self, rc):
        self._progress.stop()
        self._run_btn.config(state="normal")
        try:
            os.unlink(self._tmp_config)
        except Exception:
            pass

        if rc == 0:
            self._status_var.set("Spreadsheet built ✓")
            self._console.append("[Aggregate] Done.", "ok")
            self._parse_results()
        else:
            self._status_var.set(f"Failed (exit {rc})")
            self._console.append(f"[Aggregate] Failed (exit {rc}).", "error")

    def _parse_results(self):
        kv = _parse_kv(self._out_lines)
        wide = kv.get("WIDE_CSV", "—")
        long = kv.get("LONG_CSV", "—")
        n    = kv.get("N_SUBJECTS", "?")
        ng   = kv.get("N_GROUPS",   "?")
        grps = kv.get("GROUPS",     "")
        self._wide_lbl.config(text=f"Wide CSV: {wide}")
        self._long_lbl.config(text=f"Long CSV: {long}")
        self._summary_lbl.config(
            text=f"{n} subjects  |  {ng} groups: {grps}")

    def _open_results(self):
        d = self._output_dir_var.get().strip()
        if d and os.path.isdir(d):
            subprocess.Popen(["open", d])


if __name__ == "__main__":
    App().mainloop()
