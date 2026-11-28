"""engine.py - everything that is not drawing.

Algorithms registry, pre-flight checks, build, topology generators, NED and
INI generation, running simulations, reading .sca result files, metrics and
statistics.  No GUI code here, so it can be tested without a display.
"""
from __future__ import annotations

import csv
import json
import math
import os
import queue
import random
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
import traceback
from collections import defaultdict
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Callable, Optional

NAN = float("nan")
DATA_DIR = Path(os.environ.get("DIFFUSE_LAB_HOME", str(Path.home() / ".diffuse_lab")))
CUSTOM_DIR = DATA_DIR / "custom"
ALGO_FILE = DATA_DIR / "algorithms.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
APP_DIR = Path(__file__).resolve().parent
IS_WIN = sys.platform.startswith("win")


def slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", text).strip("_")
    return s or "x"


def isnan(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


# --------------------------------------------------------------------------
# Algorithms registry
# --------------------------------------------------------------------------

@dataclass
class Algorithm:
    name: str
    root: str
    src_dir: str = "src"
    sim_dir: str = "simulations"
    binary: str = ""
    node_module: str = "Node3"
    link_channel: str = "Link"
    submodule: str = "node"
    gate_name: str = "gate"
    initiator_param: str = "initiator"
    extra_ini: str = ""
    extra_ned: list = field(default_factory=list)

    def resolve(self, rel: str) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else Path(self.root) / p

    @property
    def src_path(self) -> Path:
        return self.resolve(self.src_dir)

    @property
    def sim_path(self) -> Path:
        return self.resolve(self.sim_dir)

    @property
    def bin_name(self) -> str:
        return self.binary.strip() or slug(self.name).lower()

    @property
    def results_root(self) -> Path:
        return Path(self.root) / "app_results"

    @property
    def gen_dir(self) -> Path:
        return Path(self.root) / "app_generated"

    def binary_path(self) -> Optional[Path]:
        names = [self.bin_name + ".exe", self.bin_name] if IS_WIN else [self.bin_name]
        for base in (self.src_path, self.src_path / "out"):
            for n in names:
                p = base / n
                if p.is_file():
                    return p
        out = self.src_path / "out"
        if out.is_dir():
            for n in names:
                for p in out.rglob(n):
                    if p.is_file():
                        return p
        return None


def find_ned_files(folder: Path) -> list[Path]:
    skip = {"out", "app_generated", "app_results", ".git", "__pycache__"}
    files: list[Path] = []
    if not folder.is_dir():
        return files
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if d not in skip and not d.startswith(".")]
        for f in filenames:
            if f.endswith(".ned"):
                files.append(Path(dirpath) / f)
    return files


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _strip_comments(text: str) -> str:
    return re.sub(r"//[^\n]*", "", text)


def autodetect(root: str) -> Algorithm:
    """Guess the folder layout and module names of an OMNeT++ project."""
    rootp = Path(root)
    alg = Algorithm(name=rootp.name or "algorithm", root=str(rootp))
    for cand in ("src", "source", "sources"):
        if (rootp / cand).is_dir():
            alg.src_dir = cand
            break
    else:
        alg.src_dir = "."
    for cand in ("simulations", "simulation", "sim", "examples"):
        if (rootp / cand).is_dir():
            alg.sim_dir = cand
            break
    else:
        alg.sim_dir = "."
    alg.binary = slug(alg.name).lower()
    node = None
    chan = None
    for f in find_ned_files(rootp):
        text = _strip_comments(_read(f))
        if node is None:
            for m in re.finditer(r"\bsimple\s+(\w+)[^{]*\{(.*?)\n\}", text, re.S):
                if "inout" in m.group(2):
                    node = m.group(1)
                    gm = re.search(r"inout\s+(\w+)\s*\[", m.group(2))
                    if gm:
                        alg.gate_name = gm.group(1)
                    break
        if chan is None or chan != "Link":
            for m in re.finditer(r"\bchannel\s+(\w+)", text):
                if chan is None or m.group(1) == "Link":
                    chan = m.group(1)
    if node:
        alg.node_module = node
    if chan:
        alg.link_channel = chan
    return alg


def default_algorithms() -> list[Algorithm]:
    for cand in (APP_DIR.parent, APP_DIR.parent.parent, Path.cwd(), Path.cwd().parent):
        if (cand / "src" / "Node3.ned").is_file() or (cand / "src" / "Node3.cc").is_file():
            alg = Algorithm(name="Diffuse-v3", root=str(cand), binary="diffuse")
            return [alg]
    return []


def load_algorithms() -> list[Algorithm]:
    algs: list[Algorithm] = []
    try:
        data = json.loads(ALGO_FILE.read_text(encoding="utf-8"))
        for d in data:
            known = {k: v for k, v in d.items() if k in Algorithm.__dataclass_fields__}
            algs.append(Algorithm(**known))
    except (OSError, ValueError, TypeError):
        pass
    if not any(a.name == "Diffuse-v3" for a in algs):
        algs = default_algorithms() + algs
    return algs


def save_algorithms(algs: list[Algorithm]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ALGO_FILE.write_text(json.dumps([asdict(a) for a in algs], indent=2), encoding="utf-8")


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(settings: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(settings, indent=2), encoding="utf-8")


# --------------------------------------------------------------------------
# Environment, tasks and processes
# --------------------------------------------------------------------------

def build_env(omnetpp_root: str = "") -> dict:
    env = dict(os.environ)
    if omnetpp_root:
        root = Path(omnetpp_root)
        extra: list[str] = []
        patterns = ["bin", "tools/*/usr/bin", "tools/*/mingw64/bin", "tools/*/clang64/bin",
                    "tools/*/ucrt64/bin", "tools/*/mingw32/bin"]
        for pat in patterns:
            for p in sorted(root.glob(pat)):
                if p.is_dir():
                    extra.append(str(p))
        env["PATH"] = os.pathsep.join(extra + [env.get("PATH", "")])
        env["OMNETPP_ROOT"] = str(root).replace("\\", "/")
        lib = str(root / "lib")
        if sys.platform.startswith("linux"):
            env["LD_LIBRARY_PATH"] = lib + os.pathsep + env.get("LD_LIBRARY_PATH", "")
        elif sys.platform == "darwin":
            env["DYLD_LIBRARY_PATH"] = lib + os.pathsep + env.get("DYLD_LIBRARY_PATH", "")
    return env


def detect_omnetpp_root() -> str:
    """Look for an OMNeT++ folder next to the usual places."""
    exe = shutil.which("opp_makemake")
    if exe:
        return str(Path(exe).resolve().parent.parent)
    home = Path.home()
    for base in (home, home / "Desktop", home / "Downloads", Path("C:/"), Path("/opt")):
        try:
            for p in sorted(base.glob("omnetpp-*")):
                for q in (p, *p.glob("omnetpp-*")):
                    if (q / "bin").is_dir() and (q / "samples").is_dir():
                        return str(q)
        except OSError:
            continue
    return ""


class Task:
    """Runs a function in a thread and passes its output to the GUI through a queue."""

    def __init__(self, fn: Callable, *args):
        self.fn = fn
        self.args = args
        self.q: "queue.Queue[tuple]" = queue.Queue()
        self.cancel = threading.Event()
        self.proc: Optional[subprocess.Popen] = None
        self.result = None
        self.thread: Optional[threading.Thread] = None

    def emit(self, text: str, kind: str = "out") -> None:
        self.q.put(("line", text, kind))

    def progress(self, frac: float, label: str = "") -> None:
        self.q.put(("progress", frac, label))

    def start(self) -> None:
        def target():
            try:
                self.result = self.fn(self, *self.args)
            except Exception:
                self.emit(traceback.format_exc(), "err")
                self.result = None
            finally:
                self.q.put(("done", self.result))
        self.thread = threading.Thread(target=target, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.cancel.set()
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                if IS_WIN:
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                   capture_output=True)
                else:
                    proc.terminate()
            except OSError:
                pass


_ERR = re.compile(r"error|undefined reference|fatal|cannot find|no such file|not found|failed", re.I)
_WARN = re.compile(r"warning", re.I)


def classify(line: str) -> str:
    if line.startswith("\u2713"):
        return "ok"
    if line.startswith("\u2717"):
        return "err"
    if line.startswith("$ "):
        return "cmd"
    if _ERR.search(line):
        return "err"
    if _WARN.search(line):
        return "warn"
    return "out"


def run_cmd(task: Task, cmd: list[str], cwd: Path, env: dict,
            show: Optional[Callable[[str], bool]] = None) -> int:
    shown = " ".join(f'"{c}"' if " " in c else c for c in cmd)
    task.emit("$ " + shown, "cmd")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WIN else 0
    try:
        proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace", bufsize=1, creationflags=flags)
    except FileNotFoundError:
        task.emit(f"\u2717 Command not found: {cmd[0]}. Start the app from the OMNeT++ shell "
                  f"or set the OMNeT++ folder in the Algorithm page.", "err")
        return 127
    except OSError as exc:
        task.emit(f"\u2717 Could not start {cmd[0]}: {exc}", "err")
        return 126
    task.proc = proc
    assert proc.stdout is not None
    for raw in proc.stdout:
        line = raw.rstrip("\r\n")
        if show is None or show(line):
            task.emit(line, classify(line))
    proc.wait()
    task.proc = None
    if task.cancel.is_set():
        task.emit("\u2717 Stopped", "err")
        return -1
    return proc.returncode


# --------------------------------------------------------------------------
# Pre-flight checks and build
# --------------------------------------------------------------------------

@dataclass
class Check:
    label: str
    level: str      # "ok" | "warn" | "fail"
    detail: str = ""


def preflight(alg: Algorithm, env: dict) -> list[Check]:
    out: list[Check] = []
    root = Path(alg.root)
    if root.is_dir():
        out.append(Check("Project folder", "ok", str(root)))
    else:
        out.append(Check("Project folder", "fail", f"Folder not found: {root}"))
        return out
    src, sim = alg.src_path, alg.sim_path
    if src.is_dir():
        neds = find_ned_files(src)
        srcs = [p for p in src.rglob("*") if p.suffix in (".cc", ".cpp", ".msg")] if src.is_dir() else []
        if neds and srcs:
            out.append(Check("Source folder", "ok", f"{len(neds)} .ned and {len(srcs)} .cc/.msg files in {alg.src_dir}"))
        elif neds or srcs:
            out.append(Check("Source folder", "warn", "Only NED or only C++ files found"))
        else:
            out.append(Check("Source folder", "fail", f"No .ned or .cc files in {src}"))
    else:
        out.append(Check("Source folder", "fail", f"Folder not found: {src}"))
    if sim.is_dir():
        inis = list(sim.glob("*.ini"))
        out.append(Check("Simulations folder", "ok" if inis else "warn",
                         f"{len(inis)} .ini file(s) in {alg.sim_dir}" if inis else "No .ini file (not required)"))
    else:
        out.append(Check("Simulations folder", "fail", f"Folder not found: {sim}"))
    all_ned = find_ned_files(src) + find_ned_files(sim) + [f for e in alg.extra_ned for f in find_ned_files(alg.resolve(e))]
    texts = "\n".join(_strip_comments(_read(f)) for f in all_ned)
    if re.search(r"\bsimple\s+" + re.escape(alg.node_module) + r"\b", texts):
        out.append(Check("Node module", "ok", f"'{alg.node_module}' is declared"))
    else:
        out.append(Check("Node module", "fail", f"No 'simple {alg.node_module}' found in the NED files"))
    if re.search(r"\bchannel\s+" + re.escape(alg.link_channel) + r"\b", texts):
        out.append(Check("Link channel", "ok", f"'{alg.link_channel}' is declared"))
    else:
        out.append(Check("Link channel", "warn", f"No 'channel {alg.link_channel}' found: generated topologies need one"))
    path = env.get("PATH", "")
    for tool, level in (("opp_makemake", "fail"), ("make", "fail"), ("g++", "warn"), ("clang++", "warn")):
        found = shutil.which(tool, path=path)
        if tool in ("g++", "clang++"):
            continue
        out.append(Check(tool, "ok" if found else level, found or "Not found on PATH"))
    comp = shutil.which("g++", path=path) or shutil.which("clang++", path=path)
    out.append(Check("C++ compiler", "ok" if comp else "warn", comp or "g++ / clang++ not found on PATH"))
    binp = alg.binary_path()
    out.append(Check("Executable", "ok" if binp else "warn",
                     str(binp) if binp else "Not built yet (use the Build page)"))
    return out


def checks_ready(checks: list[Check]) -> bool:
    return bool(checks) and not any(c.level == "fail" for c in checks)


def build_algorithm(task: Task, alg: Algorithm, env: dict, clean: bool = False) -> bool:
    src = alg.src_path
    task.emit(f"Building {alg.name} in {src}", "dim")
    if run_cmd(task, ["opp_makemake", "-f", "--deep", "-o", alg.bin_name], src, env) != 0:
        task.emit("\u2717 opp_makemake failed", "err")
        return False
    if clean and run_cmd(task, ["make", "clean"], src, env) != 0:
        task.emit("\u2717 make clean failed", "err")
        return False
    jobs = str(max(1, (os.cpu_count() or 2) - 0))
    rc = run_cmd(task, ["make", "-j" + jobs], src, env)
    binp = alg.binary_path()
    if rc == 0 and binp:
        task.emit(f"\u2713 Build finished: {binp}", "ok")
        return True
    task.emit(f"\u2717 Build failed (exit code {rc})", "err")
    return False


# --------------------------------------------------------------------------
# Graphs and topology generators
# --------------------------------------------------------------------------

def adjacency(n: int, edges) -> list[list[int]]:
    adj: list[list[int]] = [[] for _ in range(n)]
    for u, v in edges:
        adj[u].append(v)
        adj[v].append(u)
    return adj


def bfs(adj: list[list[int]], start: int, blocked: Optional[set] = None) -> list[int]:
    dist = [-1] * len(adj)
    if blocked and start in blocked:
        return dist
    dist[start] = 0
    dq = [start]
    for u in dq:
        for v in adj[u]:
            if dist[v] < 0 and not (blocked and v in blocked):
                dist[v] = dist[u] + 1
                dq.append(v)
    return dist


def is_connected(n: int, edges) -> bool:
    if n <= 1:
        return True
    return all(d >= 0 for d in bfs(adjacency(n, edges), 0))


def graph_stats(n: int, edges) -> dict:
    m = len(edges)
    stats = {"n": n, "m": m, "avg_degree": (2 * m / n) if n else NAN,
             "connected": is_connected(n, edges), "diameter": NAN}
    if stats["connected"] and n * (n + m) <= 60_000_000:
        adj = adjacency(n, edges)
        stats["diameter"] = float(max(max(bfs(adj, s)) for s in range(n))) if n else 0.0
    return stats


FAMILIES = ["line", "ring", "star", "tree", "grid", "complete", "random"]
FAMILY_TITLES = {"line": "Line", "ring": "Ring", "star": "Star", "tree": "Tree",
                 "grid": "Grid", "complete": "Complete", "random": "Random"}


def grid_shape(n: int) -> tuple[int, int]:
    r = int(math.isqrt(n))
    while r > 1 and n % r:
        r -= 1
    return r, n // r


def generate(family: str, n: int, seed: int = 1) -> tuple[list[tuple[int, int]], str]:
    if n < 1:
        raise ValueError("n must be at least 1")
    if family == "line":
        return [(i, i + 1) for i in range(n - 1)], "path"
    if family == "ring":
        if n < 3:
            return [(i, i + 1) for i in range(n - 1)], "path (ring needs n >= 3)"
        return sorted({tuple(sorted((i, (i + 1) % n))) for i in range(n)}), "cycle"
    if family == "star":
        return [(0, i) for i in range(1, n)], "star"
    if family == "tree":
        return [((i - 1) // 2, i) for i in range(1, n)], "complete binary tree"
    if family == "grid":
        r, c = grid_shape(n)
        edges = []
        for i in range(r):
            for j in range(c):
                u = i * c + j
                if j + 1 < c:
                    edges.append((u, u + 1))
                if i + 1 < r:
                    edges.append((u, u + c))
        return edges, f"grid {r}x{c}"
    if family == "complete":
        return [(u, v) for u in range(n) for v in range(u + 1, n)], "complete"
    if family == "random":
        if n <= 2:
            return [(u, v) for u in range(n) for v in range(u + 1, n)], "complete"
        p = min(1.0, 2 * math.log(n) / n)
        for attempt in range(1, 2001):
            rng = random.Random(seed * 1_000_003 + attempt)
            edges = [(u, v) for u in range(n) for v in range(u + 1, n) if rng.random() < p]
            if is_connected(n, edges):
                return edges, f"G(n,p) p={p:.3f} attempts={attempt}"
        raise ValueError("no connected random graph found")
    raise ValueError(f"unknown family {family}")


def ned_text(alg: Algorithm, name: str, n: int, edges, delays: Optional[dict] = None,
             note: str = "") -> str:
    sub, gate, chan = alg.submodule, alg.gate_name, alg.link_channel
    lines = ["package appgen;", "", f"import {alg.node_module};", f"import {chan};", "",
             f"// Generated by Diffuse Lab. {note}".rstrip(), f"network {name}", "{",
             "    submodules:", f"        {sub}[{n}]: {alg.node_module};", "    connections:"]
    for u, v in edges:
        if delays is not None:
            d = delays.get((u, v), delays.get((v, u), 1))
            body = f"{chan} {{ delay = {fmt_ms(d)}ms; }}"
        else:
            body = chan
        lines.append(f"        {sub}[{u}].{gate}++ <--> {body} <--> {sub}[{v}].{gate}++;")
    lines += ["}", ""]
    return "\n".join(lines)


def fmt_ms(x: float) -> str:
    return f"{x:g}"


# ---- custom (drawn) topologies --------------------------------------------

def list_custom() -> list[str]:
    if not CUSTOM_DIR.is_dir():
        return []
    return sorted(p.stem for p in CUSTOM_DIR.glob("*.json"))


def save_custom(name: str, nodes: list, edges: list) -> Path:
    CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
    path = CUSTOM_DIR / (slug(name) + ".json")
    path.write_text(json.dumps({"name": name, "nodes": nodes, "edges": edges}, indent=1), encoding="utf-8")
    return path


def load_custom(name: str) -> dict:
    return json.loads((CUSTOM_DIR / (slug(name) + ".json")).read_text(encoding="utf-8"))


def delete_custom(name: str) -> None:
    p = CUSTOM_DIR / (slug(name) + ".json")
    if p.exists():
        p.unlink()


# --------------------------------------------------------------------------
# Declared networks (already in the project's NED files)
# --------------------------------------------------------------------------

def scan_networks(alg: Algorithm) -> list[dict]:
    found: dict[str, dict] = {}
    roots = [alg.src_path, alg.sim_path] + [alg.resolve(e) for e in alg.extra_ned]
    for root in roots:
        for f in find_ned_files(root):
            text = _strip_comments(_read(f))
            pm = re.search(r"^\s*package\s+([\w.]+)\s*;", text, re.M)
            pkg = pm.group(1) if pm else ""
            for m in re.finditer(r"^\s*network\s+(\w+)", text, re.M):
                qual = f"{pkg}.{m.group(1)}" if pkg else m.group(1)
                if qual in found:
                    continue
                nm = re.search(r"\b" + re.escape(alg.submodule) + r"\s*\[\s*(\d+)\s*\]\s*:", text)
                found[qual] = {"qualified": qual, "name": m.group(1), "file": str(f),
                               "n": int(nm.group(1)) if nm else 0,
                               "edges": parse_ned_edges(text, alg.submodule)}
    return [found[k] for k in sorted(found)]


def parse_ned_edges(text: str, sub: str) -> Optional[list[tuple[int, int]]]:
    """Read edges from a NED network that lists its connections one by one.
    Returns None when the connections use loops or other things we cannot read."""
    m = re.search(r"\bconnections\b[^:{]*:(.*)", text, re.S)
    if not m:
        return None
    body = m.group(1)
    body = re.sub(r"\{[^{}]*\}", "", body)          # inline channel parameters
    if re.search(r"\b(for|if)\b", body):
        return None
    edges = set()
    pat = re.compile(re.escape(sub) + r"\[(\d+)\][^;<>]*<-->(?:[^;]*<-->)?\s*" + re.escape(sub) + r"\[(\d+)\]")
    for a, b in pat.findall(body):
        u, v = int(a), int(b)
        if u != v:
            edges.add((min(u, v), max(u, v)))
    return sorted(edges) if edges else None


# --------------------------------------------------------------------------
# Simulation plan
# --------------------------------------------------------------------------

@dataclass
class TopoItem:
    label: str
    family: str
    kind: str                    # generated | custom | declared
    network: str                 # qualified NED name
    n: int
    edges: Optional[list] = None
    ned: Optional[str] = None    # NED text to write (generated, custom)
    ned_name: str = ""
    note: str = ""

    @property
    def cfg(self) -> str:
        return "cfg_" + slug(self.label)


def item_generated(alg: Algorithm, family: str, n: int, seed: int) -> TopoItem:
    edges, note = generate(family, n, seed)
    name = f"{FAMILY_TITLES[family]}{n}"
    return TopoItem(label=name, family=family, kind="generated", network="appgen." + name, n=n,
                    edges=edges, ned=ned_text(alg, name, n, edges, note=note), ned_name=name, note=note)


def item_custom(alg: Algorithm, data: dict) -> TopoItem:
    nodes, raw = data["nodes"], data["edges"]
    edges = [(int(e[0]), int(e[1])) for e in raw]
    delays = {(int(e[0]), int(e[1])): float(e[2]) if len(e) > 2 else 1.0 for e in raw}
    name = "Custom_" + slug(data["name"])
    return TopoItem(label="Custom:" + data["name"], family="custom:" + data["name"], kind="custom",
                    network="appgen." + name, n=len(nodes), edges=edges,
                    ned=ned_text(alg, name, len(nodes), edges, delays=delays, note="Drawn in the app."),
                    ned_name=name)


def item_declared(net: dict) -> TopoItem:
    return TopoItem(label=net["qualified"], family=net["qualified"], kind="declared",
                    network=net["qualified"], n=net["n"], edges=net.get("edges"))


@dataclass
class SimSettings:
    repetitions: int = 5
    delay_mode: str = "constant"     # constant | random
    delay_ms: float = 1.0
    delay_min_ms: float = 1.0
    delay_max_ms: float = 10.0
    initiator: int = 0
    time_limit: str = "100s"
    seed: int = 1
    run_name: str = ""
    metrics: list = field(default_factory=list)
    sum_all_scalars: bool = False


def ned_path(alg: Algorithm, gen_dir: Path) -> str:
    sim = alg.sim_path
    roots = [alg.src_path, sim, gen_dir] + [alg.resolve(e) for e in alg.extra_ned]
    uniq: list[Path] = []
    for r in roots:
        r = r.resolve()
        if r not in uniq:
            uniq.append(r)
    pruned = [r for r in uniq if not any(o != r and o in r.parents for o in uniq)]
    parts = []
    for r in pruned:
        try:
            parts.append(os.path.relpath(r, sim.resolve()))
        except ValueError:
            parts.append(str(r))
    return os.pathsep.join(parts)


def pick_gen_dir(alg: Algorithm) -> Path:
    gen = alg.gen_dir
    others = [alg.src_path, alg.sim_path] + [alg.resolve(e) for e in alg.extra_ned]
    gres = gen.resolve()
    if any(o.resolve() in gres.parents or o.resolve() == gres for o in others):
        return DATA_DIR / "generated" / slug(alg.name)
    return gen


def build_ini(alg: Algorithm, items: list[TopoItem], st: SimSettings) -> str:
    lines = ["# Generated by Diffuse Lab", "[General]", f"sim-time-limit = {st.time_limit}",
             "**.vector-recording = false", "**.scalar-recording = true"]
    for extra in (alg.extra_ini, ):
        for ln in extra.splitlines():
            if ln.strip():
                lines.append(ln.rstrip())
    lines.append("")
    for it in items:
        lines.append(f"[Config {it.cfg}]")
        lines.append(f"network = {it.network}")
        if it.kind != "custom":
            if st.delay_mode == "random":
                lines.append(f"**.channel.delay = uniform({fmt_ms(st.delay_min_ms)}ms, {fmt_ms(st.delay_max_ms)}ms)")
            else:
                lines.append(f"**.channel.delay = {fmt_ms(st.delay_ms)}ms")
        init = st.initiator
        if it.n > 0:
            init = max(0, min(init, it.n - 1))
        lines.append(f"*.{alg.submodule}[*].{alg.initiator_param} = (index == {init})")
        lines.append(f"repeat = {max(1, st.repetitions)}")
        lines.append("seed-set = ${repetition}")
        lines.append("")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Reading .sca files
# --------------------------------------------------------------------------

_TOK = re.compile(r'"((?:[^"\\]|\\.)*)"|(\S+)')


def _tokens(line: str) -> list[str]:
    out = []
    for m in _TOK.finditer(line):
        out.append(m.group(1) if m.group(1) is not None else m.group(2))
    return out


def _to_float(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        low = text.lower()
        if "nan" in low:
            return NAN
        if "inf" in low:
            return float("-inf") if low.startswith("-") else float("inf")
        return NAN


def parse_sca(path: Path) -> dict:
    run = {"id": "", "attrs": {}, "scalars": []}
    last = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            t = _tokens(line)
            kind = t[0]
            if kind == "run" and len(t) >= 2:
                run["id"] = t[1]
                last = None
            elif kind == "attr":
                if last is None and len(t) >= 3:
                    run["attrs"][t[1]] = t[2]
            elif kind == "scalar" and len(t) >= 4:
                run["scalars"].append((t[1], t[2], _to_float(t[3])))
                last = "scalar"
            else:
                last = kind
    return run


def collect_runs(alg: Algorithm, folder: Path) -> list[dict]:
    """Return one dict per run: {"rep": int, "nodes": {index: {scalar: value}}, "others": {...}}."""
    runs = []
    pat = re.compile(r"(?:^|\.)" + re.escape(alg.submodule) + r"\[(\d+)\]$")
    for i, f in enumerate(sorted(folder.glob("*.sca"))):
        data = parse_sca(f)
        nodes: dict[int, dict[str, float]] = defaultdict(dict)
        for module, name, value in data["scalars"]:
            m = pat.search(module)
            if m:
                nodes[int(m.group(1))][name] = value
        try:
            rep = int(data["attrs"].get("repetition", i))
        except ValueError:
            rep = i
        runs.append({"rep": rep, "run_id": data["id"], "nodes": dict(nodes)})
    runs.sort(key=lambda r: r["rep"])
    return runs


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    unit: str
    better: str          # lower | higher | ""
    default: bool = True

    @property
    def title(self) -> str:
        return f"{self.label} ({self.unit})" if self.unit else self.label


METRICS = [
    Metric("sent", "Messages sent", "", "lower"),
    Metric("received", "Messages received", "", "lower", False),
    Metric("duplicates", "Duplicate arrivals", "", "lower"),
    Metric("lost", "Messages lost", "", "lower", False),
    Metric("control_bytes", "Control data", "bytes", "lower"),
    Metric("overhead", "Messages per other node", "", "lower", False),
    Metric("time_ms", "Broadcast time", "ms", "lower"),
    Metric("last_ms", "Last first-arrival", "ms", "lower", False),
    Metric("cov_all", "Coverage, all nodes", "", "higher"),
    Metric("cov_alive", "Coverage, alive nodes", "", "higher", False),
    Metric("cov_reach", "Coverage, reachable nodes", "", "higher", False),
]
METRIC_BY_KEY = {m.key: m for m in METRICS}
ID_BYTES = 4


def metric_title(key: str) -> str:
    if key in METRIC_BY_KEY:
        return METRIC_BY_KEY[key].title
    return key


def metric_better(key: str) -> str:
    return METRIC_BY_KEY[key].better if key in METRIC_BY_KEY else ""


class RunCtx:
    def __init__(self, nodes: dict, n: int, edges):
        self.nodes, self.n, self.edges = nodes, n, edges

    def total(self, name: str) -> float:
        vals = [d[name] for d in self.nodes.values() if name in d and not isnan(d[name])]
        return float(sum(vals)) if vals else NAN

    def informed(self, i: int) -> bool:
        d = self.nodes.get(i)
        if d is None:
            return False
        if "informed" in d:
            return d["informed"] > 0.5
        t = d.get("firstReceptionTime")
        return t is not None and not isnan(t)

    def crashed(self, i: int) -> bool:
        d = self.nodes.get(i, {})
        return d.get("crashed", 0) > 0.5

    def time(self, i: int) -> float:
        return self.nodes.get(i, {}).get("firstReceptionTime", NAN)


def compute_metrics(ctx: RunCtx) -> dict:
    n = ctx.n
    out = {m.key: NAN for m in METRICS}
    out["sent"] = ctx.total("sent")
    out["received"] = ctx.total("received")
    out["duplicates"] = ctx.total("duplicates")
    out["lost"] = ctx.total("lost")
    z = ctx.total("zEntriesSent")
    out["control_bytes"] = z * ID_BYTES if not isnan(z) else NAN
    if n > 1 and not isnan(out["sent"]):
        out["overhead"] = out["sent"] / (n - 1)
    inf = [i for i in range(n) if ctx.informed(i)]
    times = [ctx.time(i) for i in inf if not isnan(ctx.time(i))]
    if times:
        out["last_ms"] = max(times) * 1000.0
        if len(inf) == n:
            out["time_ms"] = max(times) * 1000.0
    if n > 0 and any("informed" in d or "firstReceptionTime" in d for d in ctx.nodes.values()):
        out["cov_all"] = len(inf) / n
        alive = [i for i in range(n) if not ctx.crashed(i)]
        if alive:
            out["cov_alive"] = sum(1 for i in alive if ctx.informed(i)) / len(alive)
        if ctx.edges is not None and times:
            t0 = min(times)
            starters = [i for i in inf if ctx.time(i) == t0]
            if starters and t0 == 0:
                adj = adjacency(n, ctx.edges)
                dead = {i for i in range(n) if ctx.crashed(i)}
                dist = bfs(adj, starters[0], dead)
                reach = [i for i in range(n) if dist[i] >= 0]
                if reach:
                    out["cov_reach"] = sum(1 for i in reach if ctx.informed(i)) / len(reach)
    return out


# --------------------------------------------------------------------------
# Running a plan
# --------------------------------------------------------------------------

NOISE = re.compile(r"^\s*(Speed:|Messages:|\*\* Event|Elapsed)")


def run_simulations(task: Task, alg: Algorithm, env: dict, items: list[TopoItem],
                    st: SimSettings) -> Optional[dict]:
    binp = alg.binary_path()
    if binp is None:
        task.emit("\u2717 The executable does not exist. Build the algorithm first.", "err")
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = slug(st.run_name) if st.run_name.strip() else "run"
    out_dir = alg.results_root / f"{stamp}_{name}"
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    gen_dir = pick_gen_dir(alg)
    (gen_dir / "appgen").mkdir(parents=True, exist_ok=True)
    for it in items:
        if it.ned:
            (gen_dir / "appgen" / f"{it.ned_name}.ned").write_text(it.ned, encoding="utf-8")
    ini_path = out_dir / "run.ini"
    ini_path.write_text(build_ini(alg, items, st), encoding="utf-8")
    nedp = ned_path(alg, gen_dir)

    node_rows: list[dict] = []
    run_rows: list[dict] = []
    ok_items = 0
    total = len(items)
    task.emit(f"Output folder: {out_dir}", "dim")
    for k, it in enumerate(items):
        if task.cancel.is_set():
            break
        task.progress(k / max(1, total), f"{it.label}  ({k + 1}/{total})")
        res_dir = raw_dir / it.cfg
        res_dir.mkdir(parents=True, exist_ok=True)
        cmd = [str(binp), "-u", "Cmdenv", "-n", nedp, "-f", str(ini_path), "-c", it.cfg,
               "--cmdenv-express-mode=true", f"--result-dir={res_dir}"]
        rc = run_cmd(task, cmd, alg.sim_path, env, show=lambda ln: not NOISE.match(ln) and bool(ln.strip()))
        if rc != 0:
            task.emit(f"\u2717 {it.label}: simulator exited with code {rc}", "err")
            continue
        runs = collect_runs(alg, res_dir)
        if not runs:
            task.emit(f"\u2717 {it.label}: no result (.sca) files. Does the algorithm record scalars?", "err")
            continue
        n_nodes = max([it.n] + [max(r["nodes"]) + 1 for r in runs if r["nodes"]])
        it.n = n_nodes
        gs = graph_stats(n_nodes, it.edges) if it.edges is not None else {"m": NAN, "avg_degree": NAN, "diameter": NAN}
        for r in runs:
            for idx, scal in sorted(r["nodes"].items()):
                row = {"config": it.cfg, "topology": it.label, "family": it.family, "n": n_nodes,
                       "repetition": r["rep"], "node": idx}
                row.update(scal)
                node_rows.append(row)
            met = compute_metrics(RunCtx(r["nodes"], n_nodes, it.edges))
            row = {"config": it.cfg, "topology": it.label, "family": it.family, "kind": it.kind,
                   "n": n_nodes, "m": gs["m"], "avg_degree": gs["avg_degree"], "diameter": gs["diameter"],
                   "repetition": r["rep"]}
            row.update(met)
            if st.sum_all_scalars:
                names = sorted({s for d in r["nodes"].values() for s in d})
                for s in names:
                    vals = [d[s] for d in r["nodes"].values() if s in d and not isnan(d[s])]
                    row["sum:" + s] = float(sum(vals)) if vals else NAN
            run_rows.append(row)
        ok_items += 1
        first = [r for r in run_rows if r["config"] == it.cfg]
        sent = first[0].get("sent", NAN) if first else NAN
        task.emit(f"\u2713 {it.label}: {len(runs)} run(s), n={n_nodes}, messages sent={fmt_num(sent)}", "ok")
    task.progress(1.0, "Done")
    if not run_rows:
        task.emit("\u2717 Nothing to save.", "err")
        return None
    meta = {"algorithm": alg.name, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "settings": asdict(st), "metrics": st.metrics,
            "topologies": [{"label": i.label, "family": i.family, "kind": i.kind, "n": i.n,
                            "m": len(i.edges) if i.edges is not None else None} for i in items]}
    save_results(out_dir, node_rows, run_rows, st.metrics, meta)
    task.emit(f"\u2713 Saved {len(run_rows)} run(s) to {out_dir}", "ok")
    return {"out_dir": str(out_dir), "runs": len(run_rows), "topologies": ok_items}


def fmt_num(x) -> str:
    if isnan(x):
        return "n/a"
    if abs(x - round(x)) < 1e-9 and abs(x) < 1e12:
        return str(int(round(x)))
    return f"{x:.4g}"


# --------------------------------------------------------------------------
# Statistics, best topology, saving and loading
# --------------------------------------------------------------------------

T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262,
       10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110,
       18: 2.101, 19: 2.093, 20: 2.086, 21: 2.080, 22: 2.074, 23: 2.069, 24: 2.064, 25: 2.060,
       26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045, 30: 2.042}


def t_crit(df: int) -> float:
    return T95.get(df, 1.96 if df > 30 else NAN)


def group_stats(run_rows: list[dict], metric_keys: list[str]) -> list[dict]:
    order: list[str] = []
    groups: dict[str, list[dict]] = {}
    for r in run_rows:
        lab = r["topology"]
        if lab not in groups:
            groups[lab] = []
            order.append(lab)
        groups[lab].append(r)
    out = []
    for lab in order:
        rows = groups[lab]
        for mk in metric_keys:
            vals = [r[mk] for r in rows if mk in r and not isnan(r[mk])]
            cnt = len(vals)
            mean = statistics.fmean(vals) if vals else NAN
            sd = statistics.stdev(vals) if cnt > 1 else (0.0 if cnt == 1 else NAN)
            ci = t_crit(cnt - 1) * sd / math.sqrt(cnt) if cnt > 1 else 0.0 if cnt == 1 else NAN
            out.append({"topology": lab, "family": rows[0]["family"], "n": int(rows[0]["n"]),
                        "metric": mk, "runs": cnt, "mean": mean, "sd": sd, "ci95": ci,
                        "min": min(vals) if vals else NAN, "max": max(vals) if vals else NAN})
    return out


def best_table(stats_rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Winners per size, and winners by average rank across sizes."""
    by_n_rows: list[dict] = []
    overall: list[dict] = []
    metrics: list[str] = []
    for s in stats_rows:
        if s["metric"] not in metrics:
            metrics.append(s["metric"])
    for mk in metrics:
        better = metric_better(mk)
        if not better:
            continue
        sign = 1 if better == "lower" else -1
        by_n: dict[int, list[dict]] = defaultdict(list)
        for s in stats_rows:
            if s["metric"] == mk and not isnan(s["mean"]):
                by_n[s["n"]].append(s)
        ranks: dict[str, list[int]] = defaultdict(list)
        for n, lst in sorted(by_n.items()):
            best_val = min(sign * s["mean"] for s in lst)
            winners = [s for s in lst if abs(sign * s["mean"] - best_val) <= 1e-9 * max(1.0, abs(best_val))]
            tied_all = len(lst) > 1 and len(winners) == len(lst)
            by_n_rows.append({"metric": mk, "n": n,
                              "best": "all equal" if tied_all else " = ".join(w["topology"] for w in winners),
                              "value": winners[0]["mean"], "compared": len(lst)})
            if len(lst) >= 2:
                for s in lst:
                    ranks[s["family"]].append(1 + sum(1 for o in lst if sign * o["mean"] < sign * s["mean"] - 1e-12))
        if ranks:
            avg = {f: sum(r) / len(r) for f, r in ranks.items()}
            top = min(avg.values())
            win = [f for f, v in avg.items() if abs(v - top) < 1e-12]
            overall.append({"metric": mk, "winner": "all equal" if len(win) == len(avg) and len(avg) > 1 else " = ".join(win),
                            "avg_rank": top,
                            "sizes": max(len(r) for r in ranks.values())})
    return by_n_rows, overall


BASE_COLS = ["config", "topology", "family", "kind", "n", "m", "avg_degree", "diameter", "repetition"]


def _csv_val(v):
    if isinstance(v, float):
        return "" if math.isnan(v) else repr(v) if not v.is_integer() else str(int(v))
    return v


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(columns)
        for r in rows:
            w.writerow([_csv_val(r.get(c, "")) for c in columns])


def save_results(out_dir: Path, node_rows: list[dict], run_rows: list[dict],
                 metrics: list[str], meta: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    scalar_cols = sorted({k for r in node_rows for k in r if k not in ("config", "topology", "family", "n", "repetition", "node")})
    write_csv(out_dir / "detailed_nodes.csv", ["config", "topology", "family", "n", "repetition", "node"] + scalar_cols, node_rows)
    extra = sorted({k for r in run_rows for k in r if k.startswith("sum:")})
    cols = BASE_COLS + [m for m in metrics] + extra
    write_csv(out_dir / "summary_runs.csv", cols, run_rows)
    keys = list(metrics) + extra
    stats_rows = group_stats(run_rows, keys)
    write_csv(out_dir / "stats.csv", ["topology", "family", "n", "metric", "runs", "mean", "sd", "ci95", "min", "max"], stats_rows)
    by_n, overall = best_table(stats_rows)
    write_csv(out_dir / "best_by_size.csv", ["metric", "n", "best", "value", "compared"], by_n)
    write_csv(out_dir / "best_overall.csv", ["metric", "winner", "avg_rank", "sizes"], overall)
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")


def list_result_dirs(alg: Algorithm) -> list[Path]:
    root = alg.results_root
    if not root.is_dir():
        return []
    return sorted([p for p in root.iterdir() if (p / "summary_runs.csv").is_file()], reverse=True)


def load_result_dir(path: Path) -> dict:
    meta = {}
    try:
        meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    rows: list[dict] = []
    text_cols = {"config", "topology", "family", "kind"}
    with open(path / "summary_runs.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            row: dict = {}
            for k, v in r.items():
                if k in text_cols:
                    row[k] = v
                else:
                    row[k] = _to_float(v) if v not in ("", None) else NAN
            row["n"] = int(row["n"]) if not isnan(row.get("n")) else 0
            rows.append(row)
    cols = [c for c in (rows[0].keys() if rows else []) if c not in BASE_COLS]
    stats_rows = group_stats(rows, cols)
    by_n, overall = best_table(stats_rows)
    return {"meta": meta, "rows": rows, "metrics": cols, "stats": stats_rows,
            "best_by_n": by_n, "best_overall": overall, "dir": str(path)}


def open_folder(path: str) -> None:
    try:
        if IS_WIN:
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except OSError:
        pass
