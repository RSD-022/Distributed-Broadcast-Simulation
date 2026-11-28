#!/usr/bin/env python3
"""Diffuse Lab - build, run and compare OMNeT++ broadcast algorithms.

Start it with:   py app.py        (best from the OMNeT++ shell, so make and opp_makemake are on PATH)
"""
from __future__ import annotations

import math
import queue
import re
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Callable, Optional

import engine as E
import widgets as W
from widgets import C

PAGE_COLORS = {"algorithm": C["blue"], "build": C["green"], "simulate": C["orange"],
               "draw": C["purple"], "results": C["pink"]}


class Page(tk.Frame):
    def __init__(self, master, app: "App"):
        super().__init__(master, bg=C["bg"])
        self.app = app

    def on_show(self) -> None:
        pass

    def refresh(self) -> None:
        """Called when the algorithm, the checks or the build state change."""


def make_tree(master, columns: list, height: int = 7) -> ttk.Treeview:
    tv = ttk.Treeview(master, columns=[c[0] for c in columns], show="headings", height=height, selectmode="browse")
    for key, title, width in columns:
        tv.heading(key, text=title, anchor="w")
        tv.column(key, width=width, anchor="w", stretch=True)
    return tv


# ===========================================================================
# 1. Algorithm
# ===========================================================================

class AlgorithmPage(Page):
    FIELDS = [("name", "Name"), ("root", "Project folder"), ("src_dir", "Source folder"),
              ("sim_dir", "Simulations folder"), ("binary", "Executable name"),
              ("node_module", "Node module"), ("link_channel", "Link channel"),
              ("submodule", "Node vector name"), ("gate_name", "Gate vector name"),
              ("initiator_param", "Initiator parameter")]

    def __init__(self, master, app: "App"):
        super().__init__(master, app)
        self.sf = W.ScrollFrame(self)
        self.sf.pack(fill="both", expand=True)
        root = self.sf.inner
        root.configure(padx=28, pady=22)
        W.title_block(root, "Algorithm", "Pick the algorithm to test, or add your own from a folder.",
                      PAGE_COLORS["algorithm"]).pack(anchor="w", pady=(0, 16))
        grid = tk.Frame(root, bg=C["bg"])
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)

        # --- list
        lc = W.Card(grid)
        lc.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        W.label(lc.body, "Algorithms", 13, "bold").pack(anchor="w")
        self.listbox = tk.Listbox(lc.body, height=7, width=26, font=W.font(11), relief="flat", bd=0,
                                  highlightthickness=1, highlightbackground=C["sep"], activestyle="none",
                                  selectbackground=C["blue"], selectforeground="#FFFFFF", exportselection=False)
        self.listbox.pack(fill="x", pady=(10, 10))
        self.listbox.bind("<<ListboxSelect>>", lambda e: self._select())
        row = tk.Frame(lc.body, bg=C["card"])
        row.pack(fill="x")
        W.RoundedButton(row, "Add algorithm…", self.add_algorithm, C["blue"]).pack(side="left")
        W.RoundedButton(row, "Remove", self.remove_algorithm, C["red"], outline=True).pack(side="left", padx=8)

        env = W.Card(grid)
        env.grid(row=1, column=0, sticky="nsew", padx=(0, 14), pady=(14, 0))
        W.label(env.body, "OMNeT++ folder", 13, "bold").pack(anchor="w")
        W.label(env.body, "Leave empty if you started the app from the OMNeT++ shell.", 9, color=C["text2"],
                wraplength=230, justify="left").pack(anchor="w", pady=(2, 8))
        self.omnet = tk.StringVar(value=app.settings.get("omnetpp_root", ""))
        W.entry(env.body, self.omnet, 28).pack(fill="x", ipady=4)
        row = tk.Frame(env.body, bg=C["card"])
        row.pack(fill="x", pady=(8, 0))
        W.RoundedButton(row, "Browse…", self.browse_omnet, C["blue"], outline=True, height=30).pack(side="left")
        W.RoundedButton(row, "Detect", self.detect_omnet, C["blue"], outline=True, height=30).pack(side="left", padx=8)

        # --- details
        dc = W.Card(grid)
        dc.grid(row=0, column=1, rowspan=2, sticky="nsew")
        W.label(dc.body, "Details", 13, "bold").pack(anchor="w")
        form = tk.Frame(dc.body, bg=C["card"])
        form.pack(fill="x", pady=(10, 0))
        form.columnconfigure(1, weight=1)
        self.vars: dict = {}
        for r, (key, text) in enumerate(self.FIELDS):
            W.label(form, text, 10, color=C["text2"]).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 14))
            v = tk.StringVar()
            self.vars[key] = v
            W.entry(form, v, 30).grid(row=r, column=1, sticky="ew", pady=4, ipady=3)
            if key == "root":
                W.RoundedButton(form, "Browse…", self.browse_root, C["blue"], outline=True, height=28).grid(row=r, column=2, padx=(8, 0))
        r = len(self.FIELDS)
        W.label(form, "Extra NED folders", 10, color=C["text2"]).grid(row=r, column=0, sticky="w", pady=4)
        self.extra_ned = tk.StringVar()
        W.entry(form, self.extra_ned, 30).grid(row=r, column=1, sticky="ew", pady=4, ipady=3)
        W.RoundedButton(form, "Add folder…", self.add_extra_folder, C["blue"], outline=True, height=28).grid(row=r, column=2, padx=(8, 0))
        W.label(form, "Extra INI lines", 10, color=C["text2"]).grid(row=r + 1, column=0, sticky="nw", pady=4)
        self.extra_ini = tk.Text(form, height=3, width=30, font=W.mono(10), relief="flat", bd=0, highlightthickness=1,
                                 highlightbackground=C["sep"], highlightcolor=C["blue"])
        self.extra_ini.grid(row=r + 1, column=1, sticky="ew", pady=4)
        row = tk.Frame(dc.body, bg=C["card"])
        row.pack(fill="x", pady=(14, 0))
        W.RoundedButton(row, "Save changes", self.save_details, C["blue"]).pack(side="left")
        W.RoundedButton(row, "Detect from folder", self.detect_from_folder, C["blue"], outline=True).pack(side="left", padx=8)

        # --- checks
        cc = W.Card(root)
        cc.pack(fill="x", pady=(14, 0))
        head = tk.Frame(cc.body, bg=C["card"])
        head.pack(fill="x")
        W.label(head, "Checks", 13, "bold").pack(side="left")
        self.pill = W.Pill(head, "Not checked", C["text3"])
        self.pill.pack(side="left", padx=12)
        W.RoundedButton(head, "Run checks", self.app.run_checks, C["green"]).pack(side="right")
        self.rows = tk.Frame(cc.body, bg=C["card"])
        self.rows.pack(fill="x", pady=(10, 0))

    # ---- list handling
    def refresh_list(self) -> None:
        self.listbox.delete(0, "end")
        for a in self.app.algorithms:
            self.listbox.insert("end", "  " + a.name)
        if self.app.current in self.app.algorithms:
            idx = self.app.algorithms.index(self.app.current)
            self.listbox.selection_set(idx)
        self.load_fields()

    def _select(self) -> None:
        sel = self.listbox.curselection()
        if sel:
            self.app.select_algorithm(self.app.algorithms[sel[0]])

    def load_fields(self) -> None:
        a = self.app.current
        for key, _t in self.FIELDS:
            self.vars[key].set(getattr(a, key) if a else "")
        self.extra_ned.set(";".join(a.extra_ned) if a else "")
        self.extra_ini.delete("1.0", "end")
        if a:
            self.extra_ini.insert("1.0", a.extra_ini)

    def refresh(self) -> None:
        for w in self.rows.winfo_children():
            w.destroy()
        colors = {"ok": C["green"], "warn": C["orange"], "fail": C["red"]}
        for chk in self.app.checks:
            row = tk.Frame(self.rows, bg=C["card"])
            row.pack(fill="x", pady=3)
            W.Dot(row, colors[chk.level]).pack(side="left", padx=(0, 10))
            W.label(row, chk.label, 10, "bold", width=20).pack(side="left")
            W.label(row, chk.detail, 10, color=C["text2"]).pack(side="left")
        fails = sum(1 for c in self.app.checks if c.level == "fail")
        warns = sum(1 for c in self.app.checks if c.level == "warn")
        if not self.app.checks:
            self.pill.set("Not checked", C["text3"])
        elif fails:
            self.pill.set(f"{fails} problem(s) to fix", C["red"])
        elif warns:
            self.pill.set("Ready, with notes", C["orange"])
        else:
            self.pill.set("All green", C["green"])

    # ---- actions
    def add_algorithm(self) -> None:
        folder = filedialog.askdirectory(title="Choose the project folder of the algorithm")
        if not folder:
            return
        alg = E.autodetect(folder)
        name = simpledialog.askstring("New algorithm", "Name of the algorithm:", initialvalue=alg.name, parent=self)
        if not name:
            return
        if any(a.name == name for a in self.app.algorithms):
            messagebox.showwarning("Name already used", f"There is already an algorithm called '{name}'.")
            return
        alg.name = name
        alg.binary = E.slug(name).lower()
        self.app.algorithms.append(alg)
        E.save_algorithms(self.app.algorithms)
        self.app.select_algorithm(alg)
        self.refresh_list()
        messagebox.showinfo("Algorithm added", "Check the details on the right (module names and folders), "
                            "then press Save changes and Run checks.")

    def remove_algorithm(self) -> None:
        a = self.app.current
        if a and messagebox.askyesno("Remove algorithm", f"Remove '{a.name}' from the list?\nYour files are not deleted."):
            self.app.algorithms.remove(a)
            E.save_algorithms(self.app.algorithms)
            self.app.select_algorithm(self.app.algorithms[0] if self.app.algorithms else None)
            self.refresh_list()

    def save_details(self) -> None:
        a = self.app.current
        if not a:
            return
        for key, _t in self.FIELDS:
            setattr(a, key, self.vars[key].get().strip())
        a.extra_ned = [p for p in self.extra_ned.get().split(";") if p.strip()]
        a.extra_ini = self.extra_ini.get("1.0", "end").strip()
        E.save_algorithms(self.app.algorithms)
        self.refresh_list()
        self.app.refresh_all()

    def detect_from_folder(self) -> None:
        root = self.vars["root"].get().strip()
        if not root or not Path(root).is_dir():
            messagebox.showwarning("Folder", "Choose a valid project folder first.")
            return
        det = E.autodetect(root)
        for key in ("src_dir", "sim_dir", "node_module", "link_channel", "gate_name"):
            self.vars[key].set(getattr(det, key))

    def browse_root(self) -> None:
        folder = filedialog.askdirectory(title="Project folder")
        if folder:
            self.vars["root"].set(folder)

    def add_extra_folder(self) -> None:
        folder = filedialog.askdirectory(title="Another folder that contains NED files")
        if folder:
            cur = [p for p in self.extra_ned.get().split(";") if p.strip()]
            cur.append(folder)
            self.extra_ned.set(";".join(cur))

    def browse_omnet(self) -> None:
        folder = filedialog.askdirectory(title="OMNeT++ folder (the one with bin and samples)")
        if folder:
            self.omnet.set(folder)
            self.app.set_omnetpp_root(folder)

    def detect_omnet(self) -> None:
        found = E.detect_omnetpp_root()
        if found:
            self.omnet.set(found)
            self.app.set_omnetpp_root(found)
        else:
            messagebox.showinfo("OMNeT++", "OMNeT++ was not found automatically. Use Browse, "
                                "or start this app from the OMNeT++ shell.")


# ===========================================================================
# 2. Build
# ===========================================================================

class BuildPage(Page):
    def __init__(self, master, app: "App"):
        super().__init__(master, app)
        self.task: Optional[E.Task] = None
        pad = tk.Frame(self, bg=C["bg"], padx=28, pady=22)
        pad.pack(fill="both", expand=True)
        W.title_block(pad, "Build", "Compile the algorithm. The Build button turns on when every check is green.",
                      PAGE_COLORS["build"]).pack(anchor="w", pady=(0, 16))
        card = W.Card(pad)
        card.pack(fill="x")
        row = tk.Frame(card.body, bg=C["card"])
        row.pack(fill="x")
        self.dot = W.Dot(row, C["text3"], 18)
        self.dot.pack(side="left", padx=(0, 12))
        col = tk.Frame(row, bg=C["card"])
        col.pack(side="left")
        self.status = W.label(col, "", 13, "bold")
        self.status.pack(anchor="w")
        self.sub = W.label(col, "", 10, color=C["text2"])
        self.sub.pack(anchor="w")
        self.stop_btn = W.RoundedButton(row, "Stop", self.stop, C["red"], outline=True)
        self.stop_btn.pack(side="right")
        self.clean_btn = W.RoundedButton(row, "Clean build", lambda: self.start(True), C["green"], outline=True)
        self.clean_btn.pack(side="right", padx=8)
        self.build_btn = W.RoundedButton(row, "Build", lambda: self.start(False), C["green"], width=120)
        self.build_btn.pack(side="right")
        self.term = W.Terminal(pad, height=20, title="Build output")
        self.term.pack(fill="both", expand=True, pady=(14, 0))

    def refresh(self) -> None:
        a, app = self.app.current, self.app
        busy = self.task is not None
        if a is None:
            self.dot.set(C["text3"])
            self.status.configure(text="No algorithm selected")
            self.sub.configure(text="Choose one on the Algorithm page.")
            can = False
        elif not app.ready:
            self.dot.set(C["red"])
            self.status.configure(text="Checks are not green yet")
            self.sub.configure(text="Fix the red items on the Algorithm page, then run the checks again.")
            can = False
        elif app.built:
            self.dot.set(C["green"])
            self.status.configure(text="Built")
            self.sub.configure(text=f"Executable found. You can build again, or go to Simulate.")
            can = True
        else:
            self.dot.set(C["green"])
            self.status.configure(text="All checks passed")
            self.sub.configure(text="Press Build to compile the algorithm.")
            can = True
        self.build_btn.set_enabled(can and not busy)
        self.clean_btn.set_enabled(can and not busy)
        self.stop_btn.set_enabled(busy)

    def start(self, clean: bool) -> None:
        a = self.app.current
        if a is None or not self.app.ready or self.task:
            return
        self.term.clear()
        self.task = E.Task(E.build_algorithm, a, self.app.env, clean)
        self.dot.set(C["orange"])
        self.status.configure(text="Building…")
        self.sub.configure(text="This can take a minute.")
        self.refresh()
        self.app.run_task(self.task, self.term.write, None, self._done)

    def _done(self, ok) -> None:
        self.task = None
        self.app.refresh_all()
        if ok:
            self.status.configure(text="Build succeeded")
            self.sub.configure(text="Go to Simulate to run experiments.")
        else:
            self.dot.set(C["red"])
            self.status.configure(text="Build failed")
            self.sub.configure(text="Read the red lines in the terminal below.")

    def stop(self) -> None:
        if self.task:
            self.task.stop()


# ===========================================================================
# 3. Simulate
# ===========================================================================

def parse_sizes(text: str) -> list:
    out: list = []
    for part in re.split(r"[,\s;]+", text.strip()):
        if not part:
            continue
        n = int(part)
        if not 1 <= n <= 1000:
            raise ValueError(f"{n} is outside 1 to 1000")
        if n not in out:
            out.append(n)
    if not out:
        raise ValueError("Enter at least one number of nodes")
    return out


class SimulatePage(Page):
    DEFAULT_FAMILIES = ("line", "ring", "tree", "grid", "complete", "random")

    def __init__(self, master, app: "App"):
        super().__init__(master, app)
        self.task: Optional[E.Task] = None
        self.declared: list = []
        self.customs: list = []
        self.last_dir = ""
        self.sf = W.ScrollFrame(self)
        self.sf.pack(fill="both", expand=True)
        root = self.sf.inner
        root.configure(padx=28, pady=22)
        W.title_block(root, "Simulate", "Choose topologies, sizes, runs and metrics. Results are saved as CSV.",
                      PAGE_COLORS["simulate"]).pack(anchor="w", pady=(0, 16))

        # topologies
        tc = W.Card(root)
        tc.pack(fill="x")
        W.label(tc.body, "Topologies", 13, "bold").pack(anchor="w")
        W.label(tc.body, "Generated families", 10, color=C["text2"]).pack(anchor="w", pady=(10, 4))
        fr = tk.Frame(tc.body, bg=C["card"])
        fr.pack(fill="x")
        self.fam_vars: dict = {}
        fam_colors = [C["blue"], C["orange"], C["green"], C["purple"], C["pink"], C["teal"], C["indigo"]]
        for i, fam in enumerate(E.FAMILIES):
            v = tk.BooleanVar(value=fam in self.DEFAULT_FAMILIES)
            self.fam_vars[fam] = v
            W.Chip(fr, E.FAMILY_TITLES[fam], v, fam_colors[i % len(fam_colors)], self.update_summary).pack(side="left", padx=(0, 8))
        row = tk.Frame(tc.body, bg=C["card"])
        row.pack(fill="x", pady=(12, 0))
        W.label(row, "Number of nodes", 10, color=C["text2"]).pack(side="left")
        self.sizes = tk.StringVar(value="10, 20, 50")
        W.entry(row, self.sizes, 24).pack(side="left", padx=10, ipady=3)
        W.label(row, "separate with commas", 9, color=C["text3"]).pack(side="left")
        W.label(row, "Random seed", 10, color=C["text2"]).pack(side="left", padx=(24, 8))
        self.seed = tk.StringVar(value="1")
        W.entry(row, self.seed, 6).pack(side="left", ipady=3)
        self.sizes.trace_add("write", lambda *a: self.update_summary())

        lists = tk.Frame(tc.body, bg=C["card"])
        lists.pack(fill="x", pady=(14, 0))
        lists.columnconfigure(0, weight=1)
        lists.columnconfigure(1, weight=1)
        left = tk.Frame(lists, bg=C["card"])
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        head = tk.Frame(left, bg=C["card"])
        head.pack(fill="x")
        W.label(head, "Declared in the project", 10, color=C["text2"]).pack(side="left")
        W.RoundedButton(head, "Refresh", self.refresh_lists, C["orange"], outline=True, height=24, size=9).pack(side="right")
        self.declared_box = self._listbox(left)
        right = tk.Frame(lists, bg=C["card"])
        right.grid(row=0, column=1, sticky="nsew")
        W.label(right, "Drawn in the Draw page", 10, color=C["text2"]).pack(anchor="w")
        self.custom_box = self._listbox(right)

        # parameters
        pc = W.Card(root)
        pc.pack(fill="x", pady=(14, 0))
        W.label(pc.body, "Parameters", 13, "bold").pack(anchor="w")
        form = tk.Frame(pc.body, bg=C["card"])
        form.pack(fill="x", pady=(10, 0))
        self.reps = tk.StringVar(value="5")
        self.mode = tk.StringVar(value="constant")
        self.delay = tk.StringVar(value="1")
        self.dmin = tk.StringVar(value="1")
        self.dmax = tk.StringVar(value="10")
        self.init = tk.StringVar(value="0")
        self.tlimit = tk.StringVar(value="100s")
        self.runname = tk.StringVar(value="")
        r1 = tk.Frame(form, bg=C["card"])
        r1.pack(fill="x", pady=4)
        W.label(r1, "Simulations per topology", 10, color=C["text2"], width=24).pack(side="left")
        W.entry(r1, self.reps, 6).pack(side="left", ipady=3)
        W.label(r1, "Initiator node", 10, color=C["text2"]).pack(side="left", padx=(24, 8))
        W.entry(r1, self.init, 6).pack(side="left", ipady=3)
        W.label(r1, "Time limit", 10, color=C["text2"]).pack(side="left", padx=(24, 8))
        W.entry(r1, self.tlimit, 8).pack(side="left", ipady=3)
        r2 = tk.Frame(form, bg=C["card"])
        r2.pack(fill="x", pady=4)
        W.label(r2, "Link delay", 10, color=C["text2"], width=24).pack(side="left")
        for text, val in (("Constant", "constant"), ("Random", "random")):
            tk.Radiobutton(r2, text=text, variable=self.mode, value=val, bg=C["card"], activebackground=C["card"],
                           font=W.font(10), fg=C["text"], highlightthickness=0, bd=0,
                           command=self.update_summary).pack(side="left", padx=(0, 10))
        W.entry(r2, self.delay, 6).pack(side="left", ipady=3)
        W.label(r2, "ms    or random between", 10, color=C["text2"]).pack(side="left", padx=8)
        W.entry(r2, self.dmin, 5).pack(side="left", ipady=3)
        W.label(r2, "and", 10, color=C["text2"]).pack(side="left", padx=6)
        W.entry(r2, self.dmax, 5).pack(side="left", ipady=3)
        W.label(r2, "ms", 10, color=C["text2"]).pack(side="left", padx=6)
        r3 = tk.Frame(form, bg=C["card"])
        r3.pack(fill="x", pady=4)
        W.label(r3, "Name of this run (optional)", 10, color=C["text2"], width=24).pack(side="left")
        W.entry(r3, self.runname, 30).pack(side="left", ipady=3)
        self.reps.trace_add("write", lambda *a: self.update_summary())

        # metrics
        mc = W.Card(root)
        mc.pack(fill="x", pady=(14, 0))
        W.label(mc.body, "Metrics to save and compare", 13, "bold").pack(anchor="w")
        W.label(mc.body, "The detailed CSV always keeps every number of every node.", 9, color=C["text2"]).pack(anchor="w", pady=(2, 8))
        mrow = tk.Frame(mc.body, bg=C["card"])
        mrow.pack(fill="x")
        self.metric_vars: dict = {}
        for i, m in enumerate(E.METRICS):
            v = tk.BooleanVar(value=m.default)
            self.metric_vars[m.key] = v
            W.Chip(mrow, m.title, v, C["orange"]).grid(row=i // 3, column=i % 3, sticky="w", padx=(0, 8), pady=4)
        self.sum_all = tk.BooleanVar(value=False)
        W.Chip(mrow, "Also sum every raw scalar", self.sum_all, C["indigo"]).grid(row=(len(E.METRICS)) // 3 + 1, column=0, columnspan=2, sticky="w", pady=4)

        # run
        rc = W.Card(root)
        rc.pack(fill="x", pady=(14, 0))
        top = tk.Frame(rc.body, bg=C["card"])
        top.pack(fill="x")
        col = tk.Frame(top, bg=C["card"])
        col.pack(side="left")
        W.label(col, "Run", 13, "bold").pack(anchor="w")
        self.summary = W.label(col, "", 10, color=C["text2"])
        self.summary.pack(anchor="w")
        self.open_btn = W.RoundedButton(top, "Show results", self.show_results, C["pink"], outline=True)
        self.open_btn.pack(side="right")
        self.stop_btn = W.RoundedButton(top, "Stop", self.stop, C["red"], outline=True)
        self.stop_btn.pack(side="right", padx=8)
        self.run_btn = W.RoundedButton(top, "Run simulations", self.start, C["orange"], width=170)
        self.run_btn.pack(side="right")
        self.bar = ttk.Progressbar(rc.body, style="Orange.Horizontal.TProgressbar", maximum=100)
        self.bar.pack(fill="x", pady=(12, 4))
        self.bar_label = W.label(rc.body, "", 9, color=C["text2"])
        self.bar_label.pack(anchor="w")
        self.term = W.Terminal(rc.body, height=12, title="Simulation output")
        self.term.pack(fill="x", pady=(8, 0))
        self.refresh()

    def _listbox(self, master) -> tk.Listbox:
        box = tk.Listbox(master, height=5, selectmode="extended", font=W.font(10), relief="flat", bd=0,
                         highlightthickness=1, highlightbackground=C["sep"], activestyle="none",
                         selectbackground=C["orange"], selectforeground="#FFFFFF", exportselection=False)
        box.pack(fill="x", pady=(6, 0))
        box.bind("<<ListboxSelect>>", lambda e: self.update_summary())
        return box

    def refresh_lists(self) -> None:
        a = self.app.current
        self.declared = E.scan_networks(a) if a else []
        self.declared_box.delete(0, "end")
        for net in self.declared:
            extra = f"  ({net['n']} nodes)" if net["n"] else ""
            self.declared_box.insert("end", net["qualified"] + extra)
        self.customs = E.list_custom()
        self.custom_box.delete(0, "end")
        for name in self.customs:
            self.custom_box.insert("end", name)
        self.update_summary()

    def on_show(self) -> None:
        self.refresh_lists()

    def refresh(self) -> None:
        busy = self.task is not None
        self.run_btn.set_enabled(bool(self.app.built and self.app.current) and not busy)
        self.stop_btn.set_enabled(busy)
        self.open_btn.set_enabled(bool(self.last_dir))
        self.update_summary()

    def update_summary(self) -> None:
        try:
            sizes = parse_sizes(self.sizes.get())
            fams = sum(1 for v in self.fam_vars.values() if v.get())
            total = fams * len(sizes) + len(self.declared_box.curselection()) + len(self.custom_box.curselection())
            reps = int(self.reps.get())
            text = f"{total} topologies × {reps} simulations = {total * reps} runs"
        except ValueError:
            text = "Check the numbers above"
        if not self.app.built:
            text += "   •   Build the algorithm first"
        self.summary.configure(text=text)

    def collect(self) -> Optional[tuple]:
        a = self.app.current
        try:
            sizes = parse_sizes(self.sizes.get())
            seed = int(self.seed.get())
            reps = int(self.reps.get())
            init = int(self.init.get())
            if not 1 <= reps <= 1000:
                raise ValueError("Simulations per topology must be between 1 and 1000")
            if init < 0:
                raise ValueError("The initiator node cannot be negative")
            delay = float(self.delay.get())
            dmin, dmax = float(self.dmin.get()), float(self.dmax.get())
            if delay <= 0 or dmin <= 0 or dmax < dmin:
                raise ValueError("Delays must be positive, and the random maximum must not be below the minimum")
        except ValueError as exc:
            messagebox.showwarning("Check the parameters", str(exc))
            return None
        assert a is not None
        items: list = []
        for fam in E.FAMILIES:
            if self.fam_vars[fam].get():
                for n in sizes:
                    items.append(E.item_generated(a, fam, n, seed))
        for i in self.declared_box.curselection():
            items.append(E.item_declared(self.declared[i]))
        for i in self.custom_box.curselection():
            items.append(E.item_custom(a, E.load_custom(self.customs[i])))
        if not items:
            messagebox.showwarning("Nothing selected", "Select at least one topology.")
            return None
        metrics = [m.key for m in E.METRICS if self.metric_vars[m.key].get()]
        if not metrics:
            messagebox.showwarning("Metrics", "Select at least one metric.")
            return None
        big = [it for it in items if it.family == "complete" and it.n > 150]
        if big and not messagebox.askyesno("Large complete graph", "A complete graph with more than 150 nodes has "
                                           "a very large number of links and can be slow. Continue?"):
            return None
        st = E.SimSettings(repetitions=reps, delay_mode=self.mode.get(), delay_ms=delay, delay_min_ms=dmin,
                           delay_max_ms=dmax, initiator=init, time_limit=self.tlimit.get().strip() or "100s",
                           seed=seed, run_name=self.runname.get(), metrics=metrics, sum_all_scalars=self.sum_all.get())
        return items, st

    def start(self) -> None:
        a = self.app.current
        if a is None or not self.app.built or self.task:
            return
        got = self.collect()
        if not got:
            return
        items, st = got
        self.term.clear()
        self.bar["value"] = 0
        self.task = E.Task(E.run_simulations, a, self.app.env, items, st)
        self.refresh()
        self.app.run_task(self.task, self.term.write, self._progress, self._done)

    def _progress(self, frac: float, label: str) -> None:
        self.bar["value"] = frac * 100
        self.bar_label.configure(text=label)

    def _done(self, result) -> None:
        self.task = None
        if result:
            self.last_dir = result["out_dir"]
            self.bar_label.configure(text=f"Finished: {result['runs']} runs saved")
            self.refresh()
            self.app.pages["results"].load_dir(Path(self.last_dir))
        else:
            self.bar_label.configure(text="Finished with errors. Read the terminal.")
            self.refresh()

    def stop(self) -> None:
        if self.task:
            self.task.stop()

    def show_results(self) -> None:
        if self.last_dir:
            self.app.pages["results"].load_dir(Path(self.last_dir))
            self.app.show("results")


# ===========================================================================
# 4. Draw
# ===========================================================================

class DrawPage(Page):
    NODE_R = 16

    def __init__(self, master, app: "App"):
        super().__init__(master, app)
        self.nodes: list = []          # [x, y]
        self.edges: list = []          # [u, v, delay_ms]
        self.tool = "node"
        self.sel_node: Optional[int] = None
        self.sel_edge: Optional[int] = None
        self.link_start: Optional[int] = None
        self.drag: Optional[int] = None
        pad = tk.Frame(self, bg=C["bg"], padx=28, pady=22)
        pad.pack(fill="both", expand=True)
        W.title_block(pad, "Draw", "Draw your own network and set the delay of each link, then simulate it.",
                      PAGE_COLORS["draw"]).pack(anchor="w", pady=(0, 14))
        bar = W.Card(pad, pad=12)
        bar.pack(fill="x")
        row = tk.Frame(bar.body, bg=C["card"])
        row.pack(fill="x")
        self.tool_btns: dict = {}
        for key, text in (("select", "Move"), ("node", "Add node"), ("link", "Add link"), ("delete", "Delete")):
            b = W.RoundedButton(row, text, lambda k=key: self.set_tool(k), C["purple"], outline=True, height=32)
            b.pack(side="left", padx=(0, 8))
            self.tool_btns[key] = b
        W.label(row, "New link delay (ms)", 10, color=C["text2"]).pack(side="left", padx=(16, 6))
        self.delay = tk.StringVar(value="1")
        W.entry(row, self.delay, 6).pack(side="left", ipady=3)
        W.RoundedButton(row, "Apply to selected link", self.apply_delay, C["purple"], outline=True, height=30).pack(side="left", padx=10)
        row2 = tk.Frame(bar.body, bg=C["card"])
        row2.pack(fill="x", pady=(10, 0))
        W.label(row2, "Name", 10, color=C["text2"]).pack(side="left", padx=(0, 6))
        self.name = tk.StringVar()
        W.entry(row2, self.name, 18).pack(side="left", ipady=3)
        W.RoundedButton(row2, "Save topology", self.save, C["purple"], height=32).pack(side="left", padx=10)
        W.label(row2, "Open", 10, color=C["text2"]).pack(side="left", padx=(16, 6))
        self.combo = ttk.Combobox(row2, state="readonly", width=18, values=[])
        self.combo.pack(side="left")
        W.RoundedButton(row2, "Load", self.load, C["purple"], outline=True, height=30).pack(side="left", padx=8)
        W.RoundedButton(row2, "Delete saved", self.delete_saved, C["red"], outline=True, height=30).pack(side="left")
        W.RoundedButton(row2, "Clear canvas", self.clear, C["text2"], outline=True, height=30).pack(side="right")
        self.canvas = tk.Canvas(pad, bg="#FFFFFF", highlightthickness=1, highlightbackground=C["sep"], cursor="crosshair")
        self.canvas.pack(fill="both", expand=True, pady=(12, 6))
        self.info = W.label(pad, "", 10, color=C["text2"], bg=C["bg"])
        self.info.pack(anchor="w")
        self.canvas.bind("<Button-1>", self.on_click)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", lambda e: setattr(self, "drag", None))
        self.canvas.bind("<Double-Button-1>", self.on_double)
        self.canvas.bind("<Configure>", lambda e: self.redraw())
        self.set_tool("node")
        self.refresh_saved()

    # ---- tools
    def set_tool(self, tool: str) -> None:
        self.tool = tool
        self.link_start = None
        for key, b in self.tool_btns.items():
            b.outline = key != tool
            b._draw()
        hints = {"select": "Drag nodes to move them. Click a link to select it. Double-click a link to set its delay.",
                 "node": "Click on the canvas to add a node.", "link": "Click one node, then another, to link them.",
                 "delete": "Click a node or a link to delete it."}
        self.hint = hints[tool]
        self.redraw()

    def node_at(self, x: float, y: float) -> Optional[int]:
        for i in range(len(self.nodes) - 1, -1, -1):
            nx, ny = self.nodes[i]
            if (nx - x) ** 2 + (ny - y) ** 2 <= (self.NODE_R + 3) ** 2:
                return i
        return None

    def edge_at(self, x: float, y: float) -> Optional[int]:
        best, best_d = None, 8.0
        for i, (u, v, _d) in enumerate(self.edges):
            x1, y1 = self.nodes[u]
            x2, y2 = self.nodes[v]
            dx, dy = x2 - x1, y2 - y1
            ln = dx * dx + dy * dy
            t = 0.0 if ln == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / ln))
            d = math.hypot(x - (x1 + t * dx), y - (y1 + t * dy))
            if d < best_d:
                best, best_d = i, d
        return best

    def get_delay(self) -> Optional[float]:
        try:
            d = float(self.delay.get())
            if d <= 0:
                raise ValueError
            return d
        except ValueError:
            messagebox.showwarning("Delay", "Enter a positive delay in milliseconds, for example 5.")
            return None

    def on_click(self, e) -> None:
        hit = self.node_at(e.x, e.y)
        if self.tool == "node":
            if hit is None:
                self.nodes.append([float(e.x), float(e.y)])
        elif self.tool == "link":
            if hit is None:
                self.link_start = None
            elif self.link_start is None:
                self.link_start = hit
            elif hit != self.link_start:
                u, v = sorted((self.link_start, hit))
                if not any(a == u and b == v for a, b, _ in self.edges):
                    d = self.get_delay()
                    if d is not None:
                        self.edges.append([u, v, d])
                self.link_start = None
        elif self.tool == "select":
            self.sel_node, self.sel_edge = hit, None
            if hit is not None:
                self.drag = hit
            else:
                ed = self.edge_at(e.x, e.y)
                self.sel_edge = ed
                if ed is not None:
                    self.delay.set(f"{self.edges[ed][2]:g}")
        elif self.tool == "delete":
            if hit is not None:
                self.remove_node(hit)
            else:
                ed = self.edge_at(e.x, e.y)
                if ed is not None:
                    self.edges.pop(ed)
        self.redraw()

    def on_drag(self, e) -> None:
        if self.drag is not None and self.tool == "select":
            self.nodes[self.drag] = [float(max(10, e.x)), float(max(10, e.y))]
            self.redraw()

    def on_double(self, e) -> None:
        if self.tool != "select":
            return
        ed = self.edge_at(e.x, e.y)
        if ed is not None and self.node_at(e.x, e.y) is None:
            val = simpledialog.askfloat("Link delay", "Delay of this link in ms:", initialvalue=self.edges[ed][2],
                                        minvalue=0.001, parent=self)
            if val:
                self.edges[ed][2] = val
                self.sel_edge = ed
                self.redraw()

    def apply_delay(self) -> None:
        if self.sel_edge is None:
            messagebox.showinfo("Link", "Select a link first (Move tool, then click the link).")
            return
        d = self.get_delay()
        if d is not None:
            self.edges[self.sel_edge][2] = d
            self.redraw()

    def remove_node(self, idx: int) -> None:
        self.nodes.pop(idx)
        new_edges = []
        for u, v, d in self.edges:
            if u == idx or v == idx:
                continue
            new_edges.append([u - 1 if u > idx else u, v - 1 if v > idx else v, d])
        self.edges = new_edges
        self.sel_node = self.sel_edge = self.link_start = None

    def clear(self) -> None:
        self.nodes, self.edges = [], []
        self.sel_node = self.sel_edge = self.link_start = None
        self.redraw()

    # ---- drawing
    def redraw(self) -> None:
        cv = self.canvas
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        for gx in range(0, max(w, 1), 40):
            for gy in range(0, max(h, 1), 40):
                cv.create_oval(gx - 1, gy - 1, gx + 1, gy + 1, fill="#E5E5EA", outline="#E5E5EA")
        for i, (u, v, d) in enumerate(self.edges):
            x1, y1 = self.nodes[u]
            x2, y2 = self.nodes[v]
            sel = i == self.sel_edge
            cv.create_line(x1, y1, x2, y2, fill=C["purple"] if sel else "#AEAEB2", width=3 if sel else 2)
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            txt = f"{d:g} ms"
            cv.create_rectangle(mx - 22, my - 9, mx + 22, my + 9, fill="#FFFFFF", outline=C["sep"])
            cv.create_text(mx, my, text=txt, font=W.font(9, "bold"), fill=C["purple"] if sel else C["text2"])
        for i, (x, y) in enumerate(self.nodes):
            ring = C["orange"] if i == self.link_start else (C["pink"] if i == self.sel_node else C["purple"])
            cv.create_oval(x - self.NODE_R - 3, y - self.NODE_R - 3, x + self.NODE_R + 3, y + self.NODE_R + 3,
                           outline=ring, width=2 if ring != C["purple"] else 0)
            cv.create_oval(x - self.NODE_R, y - self.NODE_R, x + self.NODE_R, y + self.NODE_R,
                           fill=C["purple"], outline=C["purple"])
            cv.create_text(x, y, text=str(i), fill="#FFFFFF", font=W.font(10, "bold"))
        if not self.nodes:
            cv.create_text(w / 2, h / 2, text="Select “Add node” and click here to start drawing",
                           fill=C["text3"], font=W.font(13))
        n, m = len(self.nodes), len(self.edges)
        link = [(u, v) for u, v, _d in self.edges]
        if n:
            gs = E.graph_stats(n, link)
            conn = "connected" if gs["connected"] else "NOT connected"
            diam = f", diameter {int(gs['diameter'])}" if gs["connected"] and not math.isnan(gs["diameter"]) else ""
            self.info.configure(text=f"{self.hint}     •     {n} nodes, {m} links, {conn}{diam}")
        else:
            self.info.configure(text=self.hint)

    # ---- storage
    def refresh_saved(self) -> None:
        names = E.list_custom()
        self.combo.configure(values=names)
        if names and not self.combo.get():
            self.combo.set(names[0])

    def save(self) -> None:
        name = self.name.get().strip()
        if not name:
            messagebox.showwarning("Name", "Give the topology a name first.")
            return
        if len(self.nodes) < 2:
            messagebox.showwarning("Topology", "Draw at least two nodes.")
            return
        if not E.is_connected(len(self.nodes), [(u, v) for u, v, _ in self.edges]):
            messagebox.showwarning("Topology", "The network must be connected: every node must be reachable.")
            return
        E.save_custom(name, [[round(x), round(y)] for x, y in self.nodes], self.edges)
        self.refresh_saved()
        self.combo.set(name)
        messagebox.showinfo("Saved", f"'{name}' is saved. You can select it on the Simulate page.")

    def load(self) -> None:
        name = self.combo.get()
        if not name:
            return
        data = E.load_custom(name)
        self.nodes = [[float(x), float(y)] for x, y in data["nodes"]]
        self.edges = [[int(e[0]), int(e[1]), float(e[2]) if len(e) > 2 else 1.0] for e in data["edges"]]
        self.name.set(data.get("name", name))
        self.sel_node = self.sel_edge = self.link_start = None
        self.redraw()

    def delete_saved(self) -> None:
        name = self.combo.get()
        if name and messagebox.askyesno("Delete", f"Delete the saved topology '{name}'?"):
            E.delete_custom(name)
            self.combo.set("")
            self.refresh_saved()

    def on_show(self) -> None:
        self.refresh_saved()
        self.redraw()


# ===========================================================================
# 5. Results
# ===========================================================================

class ResultsPage(Page):
    def __init__(self, master, app: "App"):
        super().__init__(master, app)
        self.data: Optional[dict] = None
        self.dirs: list = []
        self.fc = None
        self.sf = W.ScrollFrame(self)
        self.sf.pack(fill="both", expand=True)
        root = self.sf.inner
        root.configure(padx=28, pady=22)
        W.title_block(root, "Results", "Charts, statistics and the best topology for every network size.",
                      PAGE_COLORS["results"]).pack(anchor="w", pady=(0, 16))
        bar = W.Card(root, pad=14)
        bar.pack(fill="x")
        row = tk.Frame(bar.body, bg=C["card"])
        row.pack(fill="x")
        W.label(row, "Run", 10, color=C["text2"]).pack(side="left", padx=(0, 6))
        self.run_combo = ttk.Combobox(row, state="readonly", width=34)
        self.run_combo.pack(side="left")
        self.run_combo.bind("<<ComboboxSelected>>", lambda e: self._pick_run())
        W.RoundedButton(row, "Open folder…", self.open_other, C["pink"], outline=True, height=30).pack(side="left", padx=8)
        W.RoundedButton(row, "Export PDF", self.export_pdf, C["pink"], height=32).pack(side="right")
        W.RoundedButton(row, "Export CSV", self.export_csv, C["pink"], outline=True, height=32).pack(side="right", padx=8)
        W.RoundedButton(row, "Show files", self.show_files, C["text2"], outline=True, height=32).pack(side="right")
        row2 = tk.Frame(bar.body, bg=C["card"])
        row2.pack(fill="x", pady=(10, 0))
        W.label(row2, "Metric", 10, color=C["text2"]).pack(side="left", padx=(0, 6))
        self.metric_combo = ttk.Combobox(row2, state="readonly", width=34)
        self.metric_combo.pack(side="left")
        self.metric_combo.bind("<<ComboboxSelected>>", lambda e: self.update_view())
        self.mode = tk.StringVar(value="bars")
        self.bars_var, self.lines_var = tk.BooleanVar(value=True), tk.BooleanVar(value=False)
        W.Chip(row2, "Compare topologies", self.bars_var, C["pink"], lambda: self._set_mode("bars")).pack(side="left", padx=(16, 8))
        W.Chip(row2, "By number of nodes", self.lines_var, C["pink"], lambda: self._set_mode("lines")).pack(side="left")

        cc = W.Card(root)
        cc.pack(fill="x", pady=(14, 0))
        self.headline = W.label(cc.body, "No results yet. Run a simulation first, or open a results folder.", 12, "bold")
        self.headline.pack(anchor="w")
        self.chart_host = tk.Frame(cc.body, bg=C["card"], height=360)
        self.chart_host.pack(fill="x", pady=(10, 0))

        sc = W.Card(root)
        sc.pack(fill="x", pady=(14, 0))
        W.label(sc.body, "Statistics for the selected metric", 13, "bold").pack(anchor="w", pady=(0, 8))
        self.stats_tree = make_tree(sc.body, [("topology", "Topology", 160), ("n", "Nodes", 70), ("runs", "Runs", 60),
                                              ("mean", "Mean", 90), ("sd", "Std dev", 90), ("ci", "95% CI", 90),
                                              ("min", "Min", 80), ("max", "Max", 80)], 8)
        self.stats_tree.pack(fill="x")

        bc = W.Card(root)
        bc.pack(fill="x", pady=(14, 0))
        W.label(bc.body, "Best topology", 13, "bold").pack(anchor="w")
        W.label(bc.body, "Winner of each metric, first by the average rank over all sizes, then for each number of nodes.",
                9, color=C["text2"]).pack(anchor="w", pady=(2, 8))
        self.over_tree = make_tree(bc.body, [("metric", "Metric", 220), ("winner", "Best overall", 220), ("rank", "Average rank", 100)], 6)
        self.over_tree.pack(fill="x")
        W.label(bc.body, "For each number of nodes", 10, "bold").pack(anchor="w", pady=(14, 6))
        self.best_tree = make_tree(bc.body, [("metric", "Metric", 220), ("n", "Nodes", 70), ("best", "Best topology", 200),
                                             ("value", "Mean value", 100), ("cmp", "Compared", 80)], 8)
        self.best_tree.pack(fill="x")

    # ---- loading
    def on_show(self) -> None:
        self.refresh_runs()

    def refresh(self) -> None:
        self.refresh_runs()

    def refresh_runs(self) -> None:
        a = self.app.current
        self.dirs = E.list_result_dirs(a) if a else []
        self.run_combo.configure(values=[d.name for d in self.dirs])

    def _pick_run(self) -> None:
        i = self.run_combo.current()
        if 0 <= i < len(self.dirs):
            self.load_dir(self.dirs[i])

    def open_other(self) -> None:
        folder = filedialog.askdirectory(title="Choose a results folder (it contains summary_runs.csv)")
        if folder:
            self.load_dir(Path(folder))

    def load_dir(self, path: Path) -> None:
        try:
            self.data = E.load_result_dir(path)
        except (OSError, KeyError, ValueError) as exc:
            messagebox.showerror("Results", f"Could not read this folder:\n{exc}")
            return
        self.refresh_runs()
        self.run_combo.set(path.name)
        titles = [E.metric_title(k) for k in self.data["metrics"]]
        self.metric_combo.configure(values=titles)
        if titles:
            self.metric_combo.set(titles[0])
        self.update_view()

    def _set_mode(self, mode: str) -> None:
        self.mode.set(mode)
        self.bars_var.set(mode == "bars")
        self.lines_var.set(mode == "lines")
        self.update_view()

    def current_metric(self) -> Optional[str]:
        if not self.data:
            return None
        i = self.metric_combo.current()
        keys = self.data["metrics"]
        return keys[i] if 0 <= i < len(keys) else (keys[0] if keys else None)

    def update_view(self) -> None:
        d = self.data
        mk = self.current_metric()
        if not d or not mk:
            return
        meta = d.get("meta", {})
        self.headline.configure(text=f"{meta.get('algorithm', '')}  •  {len(d['rows'])} runs  •  {E.metric_title(mk)}")
        self._draw_chart(mk)
        for tree in (self.stats_tree, self.over_tree, self.best_tree):
            tree.delete(*tree.get_children())
        for s in d["stats"]:
            if s["metric"] == mk:
                self.stats_tree.insert("", "end", values=(s["topology"], s["n"], s["runs"], E.fmt_num(s["mean"]),
                                                          E.fmt_num(s["sd"]), E.fmt_num(s["ci95"]),
                                                          E.fmt_num(s["min"]), E.fmt_num(s["max"])))
        for o in d["best_overall"]:
            self.over_tree.insert("", "end", values=(E.metric_title(o["metric"]), o["winner"], f"{o['avg_rank']:.2f}"))
        for b in d["best_by_n"]:
            self.best_tree.insert("", "end", values=(E.metric_title(b["metric"]), b["n"], b["best"],
                                                     E.fmt_num(b["value"]), b["compared"]))

    def _draw_chart(self, mk: str) -> None:
        for w in self.chart_host.winfo_children():
            w.destroy()
        self.fc = None
        try:
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
            import charts
        except Exception as exc:  # matplotlib missing
            W.label(self.chart_host, f"Charts need matplotlib.  Install it with:  pip install matplotlib\n({exc})", 10,
                    color=C["red"]).pack(anchor="w")
            return
        assert self.data is not None
        fig = charts.make_figure(self.data["stats"], mk, self.mode.get(), size=(9.4, 3.7))
        self.fc = FigureCanvasTkAgg(fig, master=self.chart_host)
        self.fc.draw()
        self.fc.get_tk_widget().pack(fill="both", expand=True)

    # ---- export
    def export_pdf(self) -> None:
        if not self.data:
            messagebox.showinfo("Export", "Load some results first.")
            return
        path = filedialog.asksaveasfilename(title="Save PDF report", defaultextension=".pdf",
                                            filetypes=[("PDF", "*.pdf")], initialfile="simulation_report.pdf")
        if not path:
            return
        try:
            import charts
            charts.export_pdf(path, self.data, self.data["metrics"], self.app.current.name if self.app.current else "")
        except Exception as exc:
            messagebox.showerror("Export PDF", f"Could not create the PDF:\n{exc}")
            return
        messagebox.showinfo("Export PDF", f"Saved:\n{path}")

    def export_csv(self) -> None:
        if not self.data:
            messagebox.showinfo("Export", "Load some results first.")
            return
        path = filedialog.asksaveasfilename(title="Save statistics CSV", defaultextension=".csv",
                                            filetypes=[("CSV", "*.csv")], initialfile="statistics.csv")
        if not path:
            return
        p = Path(path)
        E.write_csv(p, ["topology", "family", "n", "metric", "runs", "mean", "sd", "ci95", "min", "max"], self.data["stats"])
        E.write_csv(p.with_name(p.stem + "_best_by_size.csv"), ["metric", "n", "best", "value", "compared"], self.data["best_by_n"])
        E.write_csv(p.with_name(p.stem + "_best_overall.csv"), ["metric", "winner", "avg_rank", "sizes"], self.data["best_overall"])
        messagebox.showinfo("Export CSV", f"Saved:\n{p.name}\n{p.stem}_best_by_size.csv\n{p.stem}_best_overall.csv\n\nin {p.parent}")

    def show_files(self) -> None:
        if self.data:
            E.open_folder(self.data["dir"])


# ===========================================================================
# Application window
# ===========================================================================

class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Diffuse Lab")
        self.geometry("1320x860")
        self.minsize(1120, 700)
        self.configure(bg=C["bg"])
        W.init_fonts(self)
        W.setup_ttk(self)
        self.settings = E.load_settings()
        self.algorithms = E.load_algorithms()
        name = self.settings.get("algorithm")
        self.current: Optional[E.Algorithm] = next((a for a in self.algorithms if a.name == name),
                                                   self.algorithms[0] if self.algorithms else None)
        root_dir = self.settings.get("omnetpp_root", "")
        if not root_dir and not E.shutil.which("opp_makemake"):
            root_dir = E.detect_omnetpp_root()
            self.settings["omnetpp_root"] = root_dir
        self.env = E.build_env(root_dir)
        self.checks: list = []
        self.ready = False
        self.built = False

        side = tk.Frame(self, bg=C["sidebar"], width=232)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Label(side, text="Diffuse Lab", font=W.font(17, "bold"), fg=C["text"], bg=C["sidebar"]).pack(anchor="w", padx=18, pady=(22, 0))
        tk.Label(side, text="Broadcast algorithms on OMNeT++", font=W.font(9), fg=C["text2"], bg=C["sidebar"]).pack(anchor="w", padx=18, pady=(0, 18))
        self.content = tk.Frame(self, bg=C["bg"])
        self.content.pack(side="left", fill="both", expand=True)

        self.pages: dict = {}
        self.items: dict = {}
        spec = [("algorithm", "Algorithm", AlgorithmPage), ("build", "Build", BuildPage),
                ("simulate", "Simulate", SimulatePage), ("draw", "Draw", DrawPage), ("results", "Results", ResultsPage)]
        for key, text, cls in spec:
            item = W.SidebarItem(side, text, key, PAGE_COLORS[key], lambda k=key: self.show(k))
            item.pack(fill="x", padx=8, pady=2)
            self.items[key] = item
            page = cls(self.content, self)
            page.place(x=0, y=0, relwidth=1, relheight=1)
            self.pages[key] = page

        foot = tk.Frame(side, bg=C["sidebar"])
        foot.pack(side="bottom", fill="x", padx=14, pady=16)
        self.foot_name = tk.Label(foot, text="", font=W.font(10, "bold"), fg=C["text"], bg=C["sidebar"], anchor="w")
        self.foot_name.pack(fill="x")
        self.foot_pill = W.Pill(foot, "", C["text3"])
        self.foot_pill.pack(anchor="w", pady=(4, 0))

        self.pages["algorithm"].refresh_list()  # type: ignore[attr-defined]
        self.run_checks()
        self.show("algorithm" if not self.ready or not self.built else "simulate")
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---- navigation
    def show(self, key: str) -> None:
        for k, item in self.items.items():
            item.select(k == key)
        page = self.pages[key]
        page.tkraise()
        page.on_show()

    # ---- state
    def select_algorithm(self, alg: Optional[E.Algorithm]) -> None:
        self.current = alg
        self.settings["algorithm"] = alg.name if alg else ""
        self.pages["algorithm"].load_fields()  # type: ignore[attr-defined]
        self.refresh_all()

    def set_omnetpp_root(self, path: str) -> None:
        self.settings["omnetpp_root"] = path
        E.save_settings(self.settings)
        self.env = E.build_env(path)
        self.refresh_all()

    def run_checks(self) -> None:
        a = self.current
        if a is None:
            self.checks = [E.Check("Algorithm", "fail", "No algorithm selected. Use Add algorithm.")]
        else:
            self.checks = E.preflight(a, self.env)
        self.ready = E.checks_ready(self.checks)
        self.built = bool(a and a.binary_path())
        self._update_footer()
        for page in self.pages.values():
            page.refresh()

    def refresh_all(self) -> None:
        self.run_checks()

    def _update_footer(self) -> None:
        self.foot_name.configure(text=self.current.name if self.current else "No algorithm")
        if not self.current:
            self.foot_pill.set("None", C["text3"])
        elif not self.ready:
            self.foot_pill.set("Checks failing", C["red"])
        elif self.built:
            self.foot_pill.set("Built", C["green"])
        else:
            self.foot_pill.set("Ready to build", C["orange"])

    # ---- background tasks
    def run_task(self, task: E.Task, on_line: Optional[Callable], on_progress: Optional[Callable],
                 on_done: Callable) -> None:
        task.start()

        def poll() -> None:
            for _ in range(400):
                try:
                    item = task.q.get_nowait()
                except queue.Empty:
                    break
                if item[0] == "line" and on_line:
                    on_line(item[1], item[2])
                elif item[0] == "progress" and on_progress:
                    on_progress(item[1], item[2])
                elif item[0] == "done":
                    on_done(item[1])
                    return
            self.after(60, poll)

        poll()

    def on_close(self) -> None:
        E.save_settings(self.settings)
        self.destroy()


def main() -> None:
    App().mainloop()


if __name__ == "__main__":
    main()
