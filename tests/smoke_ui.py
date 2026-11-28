#!/usr/bin/env python3
"""Runs the real app code against a stub tkinter (no window), to catch typos and wrong calls.
It cannot check how the window looks. Run:  py tests/smoke_ui.py
"""
import os, sys, types, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent)); sys.path.insert(0, str(HERE))
os.environ["HOME"] = os.environ["USERPROFILE"] = tempfile.mkdtemp()


class Var:
    def __init__(self, master=None, value=None, **k):
        self.v = value if value is not None else ("" if type(self) is not BVar else False)
    def get(self): return self.v
    def set(self, v): self.v = v
    def trace_add(self, *a): pass


class BVar(Var):
    pass


class Stub:
    def __init__(self, *a, **k):
        self._kw = k
        self.children = []
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name in ("winfo_width", "winfo_height", "winfo_reqwidth", "winfo_reqheight"):
            return lambda *a, **k: 400
        if name in ("curselection", "winfo_children", "get_children", "selection"):
            return lambda *a, **k: ()
        if name in ("cget",):
            return lambda *a, **k: "#FFFFFF"
        if name in ("current",):
            return lambda *a, **k: -1
        if name in ("measure",):
            return lambda text, *a, **k: 7 * len(text)
        return lambda *a, **k: Stub()
    def __getitem__(self, k): return 0
    def __setitem__(self, k, v): pass
    def __iter__(self): return iter(())


class Entry(Stub):
    pass


class Tk(Stub):
    pass


tk = types.ModuleType("tkinter")
for n in ("Frame", "Canvas", "Label", "Entry", "Listbox", "Text", "Radiobutton", "Scrollbar", "Misc", "Widget", "Toplevel"):
    setattr(tk, n, type(n, (Stub,), {}))
tk.Tk = Tk
tk.StringVar, tk.BooleanVar, tk.Variable, tk.IntVar = Var, BVar, Var, Var
tk.Event = Stub
fontm = types.ModuleType("tkinter.font")
fontm.Font = Stub
fontm.families = lambda *a, **k: ["Arial"]
fontm.nametofont = lambda *a, **k: Stub()
tk.TclError = type("TclError", (Exception,), {})
tk.font = fontm
ttk = types.ModuleType("tkinter.ttk")
for n in ("Treeview", "Progressbar", "Combobox", "Style", "Frame", "Scrollbar", "Label"):
    setattr(ttk, n, type(n, (Stub,), {}))
log = []
for name in ("filedialog", "messagebox", "simpledialog"):
    m = types.ModuleType("tkinter." + name)
    setattr(tk, name, m)
    sys.modules["tkinter." + name] = m
tk.filedialog.askdirectory = lambda **k: ""
tk.filedialog.asksaveasfilename = lambda **k: ""
for n in ("showinfo", "showwarning", "showerror"):
    setattr(tk.messagebox, n, lambda *a, _n=n, **k: log.append((_n, a)))
tk.messagebox.askyesno = lambda *a, **k: True
tk.simpledialog.askstring = lambda *a, **k: None
tk.simpledialog.askfloat = lambda *a, **k: None
tk.ttk = ttk
sys.modules.update({"tkinter": tk, "tkinter.font": fontm, "tkinter.ttk": ttk})

import engine as E  # noqa: E402
import test_engine as T  # noqa: E402
import app as A  # noqa: E402

failed = 0
def check(c, m):
    global failed
    print(("PASS  " if c else "FAIL  ") + m)
    failed += (not c)

# fake project with fake executable
proj = Path(tempfile.mkdtemp())
alg = T.make_project(proj); alg.binary = "fakebin"; alg.name = "Diffuse-v3"
E.save_algorithms([alg])

app = A.App()
check(app.current is not None and app.current.name == "Diffuse-v3", "app starts with the algorithm")
check(set(app.pages) == {"algorithm", "build", "simulate", "draw", "results"}, "five pages created")
for k in app.pages:
    app.show(k)
check(not app.ready and app.built, "checks fail without OMNeT++ tools; executable found")
app.pages["algorithm"].refresh()

# fake OMNeT++ being ready, so we can drive the run
app.env = os.environ.copy(); app.ready = True; app.built = True

# Draw page
d = app.pages["draw"]
class Ev:  # fake mouse event
    def __init__(s, x, y): s.x, s.y = x, y
d.set_tool("node")
for p in ((50, 50), (200, 60), (120, 200), (300, 200)): d.on_click(Ev(*p))
d.set_tool("link"); d.delay.set("4")
for a, b in ((0, 1), (1, 2), (2, 3)):
    d.on_click(Ev(*d.nodes[a])); d.on_click(Ev(*d.nodes[b]))
check(len(d.nodes) == 4 and len(d.edges) == 3, "draw: 4 nodes, 3 links")
d.set_tool("select"); d.on_click(Ev(125, 130)); d.apply_delay()
d.set_tool("delete"); d.on_click(Ev(300, 200))
check(len(d.nodes) == 3 and len(d.edges) == 2, "draw: delete a node removes its links")
d.set_tool("node"); d.on_click(Ev(300, 200)); d.set_tool("link")
d.on_click(Ev(*d.nodes[2])); d.on_click(Ev(*d.nodes[3]))
d.name.set("MyNet"); d.save()
check("MyNet" in E.list_custom(), "draw: topology saved")
d.combo.get = lambda: "MyNet"; d.load()
check(len(d.nodes) == 4, "draw: topology loaded back")

# Simulate page
s = app.pages["simulate"]
s.on_show()
s.sizes.set("6, 10"); s.reps.set("2")
for f, v in s.fam_vars.items(): v.set(f in ("line", "ring"))
s.custom_box.curselection = lambda: (0,)
s.declared_box.curselection = lambda: (0,)
s.update_summary()
got = s.collect()
check(got is not None and len(got[0]) == 6, f"simulate: collected {len(got[0]) if got else None} topologies")
done = []
s.app.after = lambda ms, fn: None  # we pump the queue by hand below
s.start()
t = s.task
deadline = time.time() + 60
while time.time() < deadline:
    try:
        item = t.q.get(timeout=0.5)
    except Exception:
        continue
    if item[0] == "line": s.term.write(item[1], item[2])
    elif item[0] == "progress": s._progress(item[1], item[2])
    elif item[0] == "done":
        s._done(item[1]); break
check(bool(s.last_dir) and (Path(s.last_dir) / "summary_runs.csv").is_file(), f"simulate: results saved in {s.last_dir}")

# Results page
r = app.pages["results"]
check(r.data is not None and len(r.data["rows"]) == 12, f"results: loaded {len(r.data['rows']) if r.data else 0} runs")
r.metric_combo.current = lambda: 0
for mode in ("bars", "lines"):
    r._set_mode(mode)
r.update_view()
out = Path(tempfile.mkdtemp()) / "x.pdf"
tk.filedialog.asksaveasfilename = lambda **k: str(out)
r.export_pdf()
check(out.is_file() and out.stat().st_size > 5000, "results: PDF exported")
out2 = Path(tempfile.mkdtemp()) / "x.csv"
tk.filedialog.asksaveasfilename = lambda **k: str(out2)
r.export_csv()
check(out2.is_file() and out2.with_name("x_best_by_size.csv").is_file(), "results: CSV exported")
errs = [l for l in log if l[0] == "showerror"]
check(not errs, f"no error dialogs {errs[:2]}")
print("\nFAILED: %d" % failed if failed else "\nALL UI SMOKE CHECKS PASSED")
sys.exit(1 if failed else 0)
