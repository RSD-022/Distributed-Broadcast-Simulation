#!/usr/bin/env python3
"""Step 8: data normalization, checks, summary tables, and figures F1-F8.

Reads  results/processed/C*.csv           (CSV-S exports, one scalar per row)
       data/topologies/manifest.csv       (n, m per topology)
       data/topologies/{synthetic,real}/<Topo>.edges and <Topo>_nodes.csv
Writes results/processed/nodes.csv        one row per (run, node)
       results/processed/runs.csv         one row per run
       results/processed/summary.csv      mean / std / 95% CI across repetitions
       results/figures/F1.png ... F5.png

Usage (from anywhere):
  python3 scripts/analyze_results.py

The script stops with an error as soon as a sanity check fails.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import networkx as nx  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "results" / "processed"
FIG_DIR = ROOT / "results" / "figures"
TOPO_DIR = ROOT / "data" / "topologies"
MANIFEST = TOPO_DIR / "manifest.csv"

BYTES_PER_ID = 4
SCALARS = [
    "sent",
    "received",
    "duplicates",
    "lost",
    "zEntriesSent",
    "informed",
    "firstReceptionTime",
    "crashed",
]
# Step 7b adds these to every new export; older exports do not contain them.
OPTIONAL_SCALARS = ["late", "wrong", "byzantine"]
ATOL_MS = 1e-6
# Bounds of the uniform link delay of C2_RandomDelay, in ms (see campaigns.ini).
# Change them with --random-delay LO HI; the default is the reference batch.
RANDOM_DELAY = [1.0, 10.0]


def uniform_label() -> str:
    lo, hi = RANDOM_DELAY
    return f"uniform({lo:g},{hi:g})"

# Okabe-Ito colour-blind-safe palette
FAMILY_COLORS = {
    "line": "#0072B2",
    "ring": "#E69F00",
    "tree": "#009E73",
    "grid": "#CC79A7",
    "complete": "#D55E00",
    "random": "#56B4E9",
    "real": "#000000",
}
FAMILY_ORDER = ["line", "ring", "tree", "grid", "complete", "random"]
REAL_COLORS = {"Abilene": "#0072B2", "Geant": "#D55E00", "Germany50": "#009E73"}
REAL_MARKERS = {"Abilene": "o", "Geant": "s", "Germany50": "^"}

# Two-sided 95% Student t critical values for df = 1..30
T975 = [
    12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
    2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
    2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042,
]


class CheckError(RuntimeError):
    """Raised when a sanity check fails."""


def check(condition: bool, message: str, details: list | None = None) -> None:
    if not condition:
        shown = "" if not details else "\n  " + "\n  ".join(map(str, details[:8]))
        raise CheckError(message + shown)


# --------------------------------------------------------------------------
# 1-3. Loading and pivoting
# --------------------------------------------------------------------------
def load_manifest() -> pd.DataFrame:
    return pd.read_csv(MANIFEST).set_index("name")


def load_campaign(path: Path) -> pd.DataFrame:
    """Load one CSV-S export and return one row per (run, node)."""
    raw = pd.read_csv(path)
    campaign = path.stem

    prefix = raw["module"].str.split(".").str[0]
    if "net" in raw.columns:
        net = raw["net"].fillna(prefix).str.split(".").str[-1]
        check((net == prefix).all(), f"{campaign}: `net` disagrees with module prefix")
        raw["topology"] = net
    else:
        raw["topology"] = prefix
    raw["node"] = raw["module"].str.extract(r"node\[(\d+)\]", expand=False).astype(int)

    unknown = set(raw["name"]) - set(SCALARS) - set(OPTIONAL_SCALARS)
    check(not unknown, f"{campaign}: unexpected scalar names {sorted(unknown)}")
    dup = raw.duplicated(["run", "node", "name"])
    check(
        not dup.any(),
        f"{campaign}: duplicate (run, node, name) rows",
        raw[dup].head().to_dict("records"),
    )

    wide = raw.set_index(["run", "node", "name"])["value"].unstack("name")
    missing = set(SCALARS) - set(wide.columns)
    check(not missing, f"{campaign}: missing scalars {sorted(missing)}")
    for name in OPTIONAL_SCALARS:
        if name not in wide.columns:
            wide[name] = 0.0
    wide = wide[SCALARS + OPTIONAL_SCALARS].reset_index()

    meta_cols = ["run", "topology", "repetition"] + [
        c for c in ("d", "p", "q", "l", "w", "b", "src") if c in raw.columns
    ]
    meta = raw[meta_cols].drop_duplicates("run")
    check(meta["run"].is_unique, f"{campaign}: a run has several parameter sets")
    df = wide.merge(meta, on="run", how="left", validate="m:1")

    df.insert(0, "campaign", campaign)
    df["initiator"] = df["src"].astype(int) if "src" in df else 0
    if "d" in df:
        df["delay_ms"] = df["d"].astype(float)
        df["delay_model"] = "constant"
    elif campaign == "C2_RandomDelay":
        df["delay_ms"] = np.nan
        df["delay_model"] = uniform_label()
    else:
        df["delay_ms"] = 1.0
        df["delay_model"] = "constant"
    df["crash_prob"] = df["p"].astype(float) if "p" in df else 0.0
    df["loss_prob"] = df["q"].astype(float) if "q" in df else 0.0
    df["late_prob"] = df["l"].astype(float) if "l" in df else 0.0
    df["wrong_prob"] = df["w"].astype(float) if "w" in df else 0.0
    df["byz_prob"] = df["b"].astype(float) if "b" in df else 0.0
    return df.drop(columns=[c for c in ("d", "p", "q", "l", "w", "b", "src") if c in df])


# --------------------------------------------------------------------------
# 4-5. Graphs and eccentricity
# --------------------------------------------------------------------------
def load_graphs(manifest: pd.DataFrame, topologies: set[str]):
    """Return {topology: (graph, nodes_table)}; verify (n, m) and eccentricity."""
    out = {}
    for topo in sorted(topologies):
        check(topo in manifest.index, f"{topo} is not in manifest.csv")
        row = manifest.loc[topo]
        folder = TOPO_DIR / ("real" if row["family"] == "real" else "synthetic")
        edges_file, nodes_file = folder / f"{topo}.edges", folder / f"{topo}_nodes.csv"
        check(edges_file.exists() and nodes_file.exists(), f"missing files for {topo}")

        G = nx.Graph()
        G.add_nodes_from(range(int(row["n"])))
        for line in edges_file.read_text().splitlines():
            if line.strip() and not line.startswith("#"):
                u, v = map(int, line.split()[:2])
                G.add_edge(u, v)
        check(
            (G.number_of_nodes(), G.number_of_edges()) == (row["n"], row["m"]),
            f"{topo}: edge list gives (n, m) = ({G.number_of_nodes()}, "
            f"{G.number_of_edges()}), manifest says ({row['n']}, {row['m']})",
        )
        check(nx.is_connected(G), f"{topo}: graph is not connected")

        nodes = pd.read_csv(nodes_file).set_index("id")
        check(len(nodes) == row["n"], f"{topo}: _nodes.csv has {len(nodes)} rows")
        ecc = pd.Series(nx.eccentricity(G)).sort_index()
        check(
            (nodes["eccentricity"].sort_index() == ecc).all(),
            f"{topo}: _nodes.csv eccentricity differs from BFS on the edge list",
        )
        check(
            (nodes["degree"].sort_index() == pd.Series(dict(G.degree())).sort_index()).all(),
            f"{topo}: _nodes.csv degree differs from the edge list",
        )
        out[topo] = (G, nodes)
    return out


# --------------------------------------------------------------------------
# 6-7. Per-run metrics and checks
# --------------------------------------------------------------------------
def enrich_nodes(nodes: pd.DataFrame, graphs, manifest: pd.DataFrame) -> pd.DataFrame:
    """Add family, degree, eccentricity and hop distance from the initiator."""
    nodes = nodes.copy()
    nodes["family"] = nodes["topology"].map(manifest["family"])
    nodes["degree"] = [graphs[t][1].at[i, "degree"] for t, i in zip(nodes.topology, nodes.node)]
    nodes["eccentricity"] = [
        graphs[t][1].at[i, "eccentricity"] for t, i in zip(nodes.topology, nodes.node)
    ]
    hops = {}
    dist = []
    for t, s, i in zip(nodes.topology, nodes.initiator, nodes.node):
        if (t, s) not in hops:
            hops[(t, s)] = nx.single_source_shortest_path_length(graphs[t][0], s)
        dist.append(hops[(t, s)][i])
    nodes["hops_from_initiator"] = dist
    nodes["firstReceptionMs"] = nodes["firstReceptionTime"] * 1000.0
    return nodes


def compute_runs(nodes: pd.DataFrame, graphs, manifest: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for run, g in nodes.groupby("run", sort=False):
        first = g.iloc[0]
        topo, init = first["topology"], int(first["initiator"])
        G, ntab = graphs[topo]
        n, m = int(manifest.at[topo, "n"]), int(manifest.at[topo, "m"])
        check(len(g) == n, f"{run}: {len(g)} nodes in results, {n} in the graph")
        g = g.set_index("node")
        check(
            g.at[init, "informed"] == 1 and g.at[init, "firstReceptionTime"] == 0,
            f"{run}: initiator {init} is not informed at t = 0",
        )

        informed = g["informed"] == 1
        alive = g["crashed"] == 0
        survivors = G.subgraph(g.index[alive])
        reach = nx.node_connected_component(survivors, init)
        informed_alive = int((informed & alive).sum())
        informed_reach = int(informed[list(reach)].sum())
        last_ms = g.loc[informed, "firstReceptionTime"].max() * 1000.0
        complete = int(informed.sum()) == n

        r = {
            "campaign": first["campaign"],
            "run": run,
            "repetition": int(first["repetition"]),
            "topology": topo,
            "family": first["family"],
            "n": n,
            "m": m,
            "initiator": init,
            "initiator_ecc": int(ntab.at[init, "eccentricity"]),
            "delay_ms": first["delay_ms"],
            "delay_model": first["delay_model"],
            "crash_prob": first["crash_prob"],
            "loss_prob": first["loss_prob"],
            "late_prob": first["late_prob"],
            "wrong_prob": first["wrong_prob"],
            "byz_prob": first["byz_prob"],
            "messages": g["sent"].sum(),
            "received": g["received"].sum(),
            "duplicates": g["duplicates"].sum(),
            "lost": g["lost"].sum(),
            "late": g["late"].sum(),
            "wrong": g["wrong"].sum(),
            "byzantine": g["byzantine"].sum(),
            "zEntriesSent": g["zEntriesSent"].sum(),
            "informed": int(informed.sum()),
            "crashed": int((~alive).sum()),
            "reachable_size": len(reach),
            "coverageAll": informed.sum() / n,
            "coverageAlive": informed_alive / int(alive.sum()),
            "coverageReachable": informed_reach / len(reach),
            "lastReceptionMs": last_ms,
            "complete": complete,
            "broadcastTimeMs": last_ms if complete else np.nan,
            "maxMessages": 2 * m - (n - 1),
        }
        r["controlBytes"] = r["zEntriesSent"] * BYTES_PER_ID
        r["bytesPerMessage"] = r["controlBytes"] / r["messages"] if r["messages"] else np.nan
        rows.append(r)
    return pd.DataFrame(rows)


def sanity_checks(runs: pd.DataFrame, nodes: pd.DataFrame) -> None:
    """Fail-fast consistency checks across run and node metrics."""
    bad = runs[runs["messages"] != runs["received"] + runs["lost"]]
    check(
        bad.empty,
        "sent != received + lost",
        bad[["run", "messages", "received", "lost"]].to_dict("records"),
    )

    reliable = (
        (runs["crash_prob"] == 0)
        & (runs["loss_prob"] == 0)
        & (runs["late_prob"] == 0)
        & (runs["wrong_prob"] == 0)
        & (runs["byz_prob"] == 0)
    )
    bad = runs[reliable & (runs["informed"] != runs["n"])]
    check(bad.empty, "informed != n in a reliable run", bad[["run", "informed", "n"]].to_dict("records"))
    check((runs.loc[reliable, "lost"] == 0).all(), "lost > 0 in a reliable run")
    check((runs.loc[runs["crash_prob"] == 0, "crashed"] == 0).all(), "crash without crash_prob")

    r = runs[reliable]
    bad = r[r["duplicates"] != r["messages"] - (r["n"] - 1)]
    check(
        bad.empty,
        "duplicates != M - (n - 1) in a reliable run",
        bad[["run", "duplicates", "messages", "n"]].to_dict("records"),
    )
    bad = r[(r["messages"] < r["n"] - 1) | (r["messages"] > r["maxMessages"])]
    check(
        bad.empty,
        "M outside [n - 1, 2m - (n - 1)]",
        bad[["run", "messages", "n", "m"]].to_dict("records"),
    )

    c = runs[reliable & (runs["delay_model"] == "constant")]
    bad = c[
        ~np.isclose(
            c["broadcastTimeMs"], c["initiator_ecc"] * c["delay_ms"], rtol=0, atol=ATOL_MS
        )
    ]
    check(
        bad.empty,
        "T != ecc x d in a constant-delay reliable run",
        bad[["run", "broadcastTimeMs", "initiator_ecc", "delay_ms"]].to_dict("records"),
    )
    nn = nodes[nodes["run"].isin(c["run"])].merge(
        c[["run", "delay_ms"]].rename(columns={"delay_ms": "d"}), on="run"
    )
    bad = nn[
        ~np.isclose(nn["firstReceptionMs"], nn["hops_from_initiator"] * nn["d"], rtol=0, atol=ATOL_MS)
    ]
    check(
        bad.empty,
        "a node was first reached at a time other than hops x d",
        bad[["run", "node", "firstReceptionMs", "hops_from_initiator", "d"]].to_dict("records"),
    )

    rd = runs[reliable & (runs["delay_model"] != "constant")]
    bad = rd[
        (rd["broadcastTimeMs"] < rd["initiator_ecc"] * RANDOM_DELAY[0] - ATOL_MS)
        | (rd["broadcastTimeMs"] > rd["initiator_ecc"] * RANDOM_DELAY[1] + ATOL_MS)
    ]
    check(
        bad.empty,
        f"random-delay T outside [ecc x {RANDOM_DELAY[0]:g} ms, ecc x {RANDOM_DELAY[1]:g} ms]",
        bad[["run", "broadcastTimeMs", "initiator_ecc"]].to_dict("records"),
    )

    check(((nodes["crashed"] == 1) <= (nodes["informed"] == 0)).all(), "a crashed node is informed")


# --------------------------------------------------------------------------
# 7. Aggregation
# --------------------------------------------------------------------------
def parameter_of(r: pd.Series) -> tuple[str, float, str]:
    c = r["campaign"]
    if c == "C1_Size":
        return "n", r["n"], f"n={r['n']}"
    if c == "C2_Delay":
        return "delay_ms", r["delay_ms"], f"d={r['delay_ms']:g} ms"
    if c == "C2_RandomDelay":
        return "delay_ms", np.nan, uniform_label() + " ms"
    if c.startswith("C3_"):
        return "initiator_ecc", r["initiator_ecc"], f"ecc={r['initiator_ecc']}"
    if c == "C4_Crash":
        return "p", r["crash_prob"], f"p={r['crash_prob']:g}"
    if c == "C4_Loss":
        return "q", r["loss_prob"], f"q={r['loss_prob']:g}"
    if c == "C4_Late":
        return "l", r["late_prob"], f"l={r['late_prob']:g}"
    if c == "C4_Wrong":
        return "w", r["wrong_prob"], f"w={r['wrong_prob']:g}"
    if c == "C4_Byzantine":
        return "b", r["byz_prob"], f"b={r['byz_prob']:g}"
    raise CheckError(f"no parameter rule for campaign {c}")


AGG_METRICS = [
    "messages",
    "received",
    "duplicates",
    "lost",
    "late",
    "wrong",
    "byzantine",
    "zEntriesSent",
    "controlBytes",
    "bytesPerMessage",
    "coverageAll",
    "coverageAlive",
    "coverageReachable",
    "lastReceptionMs",
    "broadcastTimeMs",
]


def t_crit(df_: int) -> float:
    if df_ < 1:
        return float("nan")
    if df_ <= 30:
        return T975[df_ - 1]
    return 2.000 if df_ <= 60 else 1.960


def summarize(runs: pd.DataFrame) -> pd.DataFrame:
    p = runs.apply(parameter_of, axis=1, result_type="expand")
    p.columns = ["param_name", "param_value", "param_label"]
    runs = pd.concat([runs, p], axis=1)
    keys = ["campaign", "topology", "family", "param_name", "param_label"]
    out = []
    for key, g in runs.groupby(keys, sort=False):
        for metric in AGG_METRICS:
            x = g[metric].dropna()
            k = len(x)
            sd = x.std(ddof=1) if k > 1 else np.nan
            out.append(
                dict(zip(keys, key))
                | {
                    "param_value": g["param_value"].iloc[0],
                    "metric": metric,
                    "k": k,
                    "mean": x.mean() if k else np.nan,
                    "std": sd,
                    "ci95": t_crit(k - 1) * sd / math.sqrt(k) if k > 1 else np.nan,
                }
            )
    return pd.DataFrame(out)


def get(summary: pd.DataFrame, campaign: str, metric: str, topology: str | None = None):
    s = summary[(summary["campaign"].str.startswith(campaign)) & (summary["metric"] == metric)]
    if topology is not None:
        s = s[s["topology"] == topology]
    return s.sort_values("param_value")


def reps(summary: pd.DataFrame, campaign: str) -> int:
    """Largest number of runs behind one point of a campaign (k in the titles)."""
    return int(get(summary, campaign, "coverageAll")["k"].max())


# --------------------------------------------------------------------------
# 8. Figures F1-F8
# --------------------------------------------------------------------------
def style() -> None:
    plt.rcParams.update(
        {
            "figure.dpi": 100,
            "savefig.dpi": 200,
            "font.size": 10,
            "axes.grid": True,
            "grid.alpha": 0.3,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "legend.frameon": False,
            "axes.titlesize": 11,
            "axes.labelsize": 10,
        }
    )


def save(fig, name: str) -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(FIG_DIR / name, bbox_inches="tight")
    plt.close(fig)


def fig1(summary: pd.DataFrame) -> None:
    """F1 (C1): messages vs n, one line per synthetic family."""
    fig, ax = plt.subplots(figsize=(6.2, 4.2))
    s = get(summary, "C1_Size", "messages")
    look = {
        "line": ("o", 11, "-"),
        "ring": ("D", 6, "-"),
        "tree": ("s", 8, "--"),
        "grid": ("v", 7, "-"),
        "complete": ("x", 7, ":"),
        "random": ("^", 7, "-"),
    }
    for fam in FAMILY_ORDER:
        f = s[s["family"] == fam]
        mk, ms, ls = look[fam]
        ax.plot(
            f["param_value"],
            f["mean"],
            marker=mk,
            ms=ms,
            ls=ls,
            color=FAMILY_COLORS[fam],
            mfc="none" if fam in ("line", "tree") else None,
            mew=1.5,
            label=fam,
        )
    ax.annotate(
        "line, tree and complete\noverlap: $M=n-1$",
        xy=(50, 49),
        xytext=(38, 1.3e1),
        fontsize=8,
        arrowprops={"arrowstyle": "-", "color": "0.4", "lw": 0.8},
    )
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xticks([10, 20, 50, 100])
    ax.set_xticklabels(["10", "20", "50", "100"])
    ax.set_xlabel("number of nodes $n$")
    ax.set_ylabel("messages sent $M$")
    ax.set_title("F1. Messages vs network size (synthetic, initiator 0, 1 ms)")
    ax.legend(title="family", ncol=2)
    save(fig, "F1.png")


def fig2(summary: pd.DataFrame, runs: pd.DataFrame) -> None:
    """F2: left, C2_Delay (constant delays); right, C2_RandomDelay."""
    fig, (a, b) = plt.subplots(1, 2, figsize=(10, 4.2), gridspec_kw={"width_ratios": [1.15, 1]})
    s = get(summary, "C2_Delay", "broadcastTimeMs")
    for net in REAL_COLORS:
        f = s[s["topology"] == net]
        a.plot(f["param_value"], f["mean"], marker=REAL_MARKERS[net], color=REAL_COLORS[net], label=net)
    delays = sorted(s["param_value"].unique())
    if len(delays) <= 10:
        a.set_xticks(delays)
    else:
        a.set_xscale("log")
        a.set_yscale("log")
    a.set_xlabel("constant link delay $d$ (ms)")
    a.set_ylabel("broadcast time $T$ (ms)")
    a.set_title("F2a. Constant delay (initiator 0)")
    a.legend()

    r = get(summary, "C2_RandomDelay", "broadcastTimeMs")
    for i, net in enumerate(REAL_COLORS):
        f = r[r["topology"] == net].iloc[0]
        ecc = runs[(runs["campaign"] == "C2_RandomDelay") & (runs["topology"] == net)][
            "initiator_ecc"
        ].iloc[0]
        b.plot(
            [i, i],
            [ecc * RANDOM_DELAY[0], ecc * RANDOM_DELAY[1]],
            color="0.65",
            lw=6,
            alpha=0.5,
            solid_capstyle="butt",
            label=f"possible range $[\\mathrm{{ecc}}\\cdot {RANDOM_DELAY[0]:g}, \\mathrm{{ecc}}\\cdot {RANDOM_DELAY[1]:g}]$ ms"
            if i == 0
            else None,
        )
        b.errorbar(
            i,
            f["mean"],
            yerr=f["ci95"],
            marker=REAL_MARKERS[net],
            color=REAL_COLORS[net],
            capsize=4,
            ms=7,
        )
    b.set_xticks(range(3))
    b.set_xticklabels(list(REAL_COLORS))
    b.set_ylabel("broadcast time $T$ (ms)")
    lo, hi = RANDOM_DELAY
    b.set_title(f"F2b. Random delay U({lo:g},{hi:g}) ms ($k={reps(summary, 'C2_RandomDelay')}$)")
    b.legend(loc="upper left")
    save(fig, "F2.png")


def fig3(summary: pd.DataFrame, runs: pd.DataFrame) -> None:
    """F3 (C3): T vs initiator eccentricity, one line per real network."""
    fig, ax = plt.subplots(figsize=(6.2, 4.4))
    c3 = runs[runs["campaign"].str.startswith("C3_")]
    top = c3["initiator_ecc"].max()
    ax.plot([0, top], [0, top], color="0.6", ls="--", lw=1, label="$T=\\mathrm{ecc}\\cdot d$, $d=1$ ms")
    look = {"Abilene": (5, "-", None), "Geant": (9, "--", "none"), "Germany50": (13, ":", "none")}
    for net in REAL_COLORS:
        pts = c3[c3["topology"] == net]
        ms, ls, mfc = look[net]
        f = get(summary, "C3_Initiator", "broadcastTimeMs", net)
        ax.plot(
            f["param_value"],
            f["mean"],
            color=REAL_COLORS[net],
            marker=REAL_MARKERS[net],
            ms=ms,
            ls=ls,
            mfc=mfc,
            mew=1.5,
            label=f"{net} ({len(pts)} initiators, ecc {pts['initiator_ecc'].min()}-"
            f"{pts['initiator_ecc'].max()})",
        )
    ax.annotate(
        "all initiators lie on $T=\\mathrm{ecc}\\cdot d$",
        xy=(7, 7),
        xytext=(5.6, 2.2),
        fontsize=8,
        arrowprops={"arrowstyle": "-", "color": "0.4", "lw": 0.8},
    )
    ax.set_xlabel("initiator eccentricity (hops)")
    ax.set_ylabel("broadcast time $T$ (ms)")
    ax.set_title("F3. Broadcast time vs initiator position (1 ms links)")
    ax.legend()
    save(fig, "F3.png")


def fig4(summary: pd.DataFrame) -> None:
    """F4 (C4): coverage vs crash probability p and loss probability q, on Geant."""
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.2), sharey=True)
    styles = {
        "coverageAll": ("coverageAll", "#D55E00", "o", "-"),
        "coverageAlive": ("coverageAlive", "#0072B2", "s", "--"),
        "coverageReachable": ("coverageReachable", "#009E73", "^", ":"),
    }
    for ax, camp, xl, title in [
        (axes[0], "C4_Crash", "crash probability $p$", "F4a. Node crashes"),
        (axes[1], "C4_Loss", "loss probability $q$", "F4b. Message loss"),
    ]:
        for metric, (lab, col, mk, ls) in styles.items():
            f = get(summary, camp, metric)
            x, y, e = (
                f["param_value"].to_numpy(),
                f["mean"].to_numpy(),
                f["ci95"].fillna(0).to_numpy(),
            )
            ax.plot(x, y, color=col, marker=mk, ls=ls, label=lab)
            ax.fill_between(x, y - e, y + e, color=col, alpha=0.15, lw=0)
        if camp == "C4_Crash":
            xs = np.linspace(0, f["param_value"].max(), 50)
            ax.plot(xs, 1 - xs, color="0.5", lw=0.8, ls="-.", label="$1-p$ (expected survivors)")
        if camp == "C4_Loss":
            ax.text(
                0.5,
                0.35,
                "the three measures coincide:\nno node crashes in this campaign",
                transform=ax.transAxes,
                ha="center",
                fontsize=8,
                color="0.3",
            )
        ax.set_xlabel(xl)
        ax.set_title(title + f" (Geant, $k={reps(summary, camp)}$)")
        ax.set_ylim(0, 1.05)
    axes[0].set_ylabel("fraction of nodes informed")
    axes[0].legend(loc="lower left")
    save(fig, "F4.png")


def fig5(runs: pd.DataFrame) -> None:
    """F5: messages and control bytes vs m, C1 plus real networks (d = 1 ms, initiator 0)."""
    pts = runs[
        (runs["campaign"] == "C1_Size")
        | ((runs["campaign"] == "C2_Delay") & (runs["delay_ms"] == 1))
    ]
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.2))
    for ax, col, yl in [
        (axes[0], "messages", "messages sent $M$"),
        (axes[1], "controlBytes", "control data $4\\sum z$ (bytes)"),
    ]:
        for fam in FAMILY_ORDER + ["real"]:
            f = pts[pts["family"] == fam]
            ax.scatter(
                f["m"],
                f[col],
                s=45,
                color=FAMILY_COLORS[fam],
                label=fam,
                marker="s" if fam == "real" else "o",
                edgecolors="white",
                linewidths=0.5,
            )
        for _, r in pts[pts["family"] == "real"].iterrows():
            ax.annotate(
                r["topology"],
                (r["m"], r[col]),
                textcoords="offset points",
                xytext=(5, -9),
                fontsize=8,
            )
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlabel("number of edges $m$")
        ax.set_ylabel(yl)
    axes[0].set_title("F5a. Transmission count")
    axes[1].set_title("F5b. Control data carried")
    axes[0].legend(title="family", ncol=2, loc="upper left")
    save(fig, "F5.png")


def fig6(summary: pd.DataFrame) -> None:
    """F6 (C4_Late): timing failure delays dissemination but keeps coverage."""
    fig, (a, b) = plt.subplots(1, 2, figsize=(10, 4.2))
    t = get(summary, "C4_Late", "broadcastTimeMs")
    a.errorbar(
        t["param_value"],
        t["mean"],
        yerr=t["ci95"].fillna(0),
        marker="o",
        color="#D55E00",
        capsize=4,
        label="mean $\\pm$ 95% CI",
    )
    a.set_xlabel("late-copy probability $l$")
    a.set_ylabel("broadcast time $T$ (ms)")
    a.set_title(f"F6a. Dissemination time (Geant, $k={reps(summary, 'C4_Late')}$)")
    a.set_xticks([0, 0.1, 0.2, 0.3])
    a.legend()

    f = get(summary, "C4_Late", "coverageAll")
    b.errorbar(
        f["param_value"],
        f["mean"],
        yerr=f["ci95"].fillna(0),
        color="#D55E00",
        marker="o",
        capsize=4,
        label="coverageAll (= Alive = Reachable)",
    )
    b.set_xlabel("late-copy probability $l$")
    b.set_ylabel("fraction of nodes informed")
    b.set_title("F6b. Coverage (no copies lost)")
    b.set_ylim(0.9, 1.01)
    b.set_xticks([0, 0.1, 0.2, 0.3])
    b.legend(loc="lower left")
    save(fig, "F6.png")


def fig7(summary: pd.DataFrame) -> None:
    """F7 (C4_Wrong): response failure vs coverage and message count."""
    fig, (a, b) = plt.subplots(1, 2, figsize=(10, 4.2))
    f = get(summary, "C4_Wrong", "coverageAll")
    a.errorbar(
        f["param_value"],
        f["mean"],
        yerr=f["ci95"].fillna(0),
        color="#D55E00",
        marker="o",
        capsize=4,
        label="coverageAll (= Alive = Reachable)",
    )
    a.set_xlabel("forget-neighbour probability $w$")
    a.set_ylabel("fraction of nodes informed")
    a.set_title(f"F7a. Coverage (Geant, $k={reps(summary, 'C4_Wrong')}$)")
    a.set_ylim(0.9, 1.01)
    a.set_xticks([0, 0.1, 0.2, 0.3])
    a.legend(loc="lower left")

    for metric, lab, col, mk in [
        ("messages", "messages $M$", "#0072B2", "s"),
        ("wrong", "forgotten neighbours", "#D55E00", "o"),
    ]:
        f = get(summary, "C4_Wrong", metric)
        b.errorbar(
            f["param_value"],
            f["mean"],
            yerr=f["ci95"].fillna(0),
            marker=mk,
            color=col,
            capsize=4,
            label=lab,
        )
    b.set_xlabel("forget-neighbour probability $w$")
    b.set_ylabel("count per run")
    b.set_title("F7b. Transmission count")
    b.set_xticks([0, 0.1, 0.2, 0.3])
    b.legend()
    save(fig, "F7.png")


def fig8(summary: pd.DataFrame) -> None:
    """F8 (C4_Byzantine): Byzantine failure vs coverage and message count."""
    fig, (a, b) = plt.subplots(1, 2, figsize=(10, 4.2))
    f = get(summary, "C4_Byzantine", "coverageAll")
    a.errorbar(
        f["param_value"],
        f["mean"],
        yerr=f["ci95"].fillna(0),
        color="#D55E00",
        marker="o",
        capsize=4,
        label="coverageAll (= Alive = Reachable)",
    )
    a.set_xlabel("Byzantine probability $b$")
    a.set_ylabel("fraction of nodes informed")
    a.set_title(f"F8a. Coverage (Geant, $k={reps(summary, 'C4_Byzantine')}$)")
    a.set_ylim(0.9, 1.01)
    a.set_xticks([0, 0.05, 0.1, 0.2])
    a.legend(loc="lower left")

    for metric, lab, col, mk in [
        ("messages", "messages $M$", "#0072B2", "s"),
        ("byzantine", "Byzantine nodes", "#D55E00", "o"),
    ]:
        f = get(summary, "C4_Byzantine", metric)
        b.errorbar(
            f["param_value"],
            f["mean"],
            yerr=f["ci95"].fillna(0),
            marker=mk,
            color=col,
            capsize=4,
            label=lab,
        )
    b.set_xlabel("Byzantine probability $b$")
    b.set_ylabel("count per run")
    b.set_title("F8b. Transmission count")
    b.set_xticks([0, 0.05, 0.1, 0.2])
    b.legend()
    save(fig, "F8.png")


# --------------------------------------------------------------------------
# Main entry point
# --------------------------------------------------------------------------
def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Checks, tables and figures F1-F8 from results/processed/C*.csv")
    ap.add_argument(
        "--random-delay", nargs=2, type=float, metavar=("LO", "HI"), default=RANDOM_DELAY,
        help="bounds in ms of uniform(LO ms, HI ms) in C2_RandomDelay (default: 1 10)",
    )
    RANDOM_DELAY[:] = ap.parse_args().random_delay
    manifest = load_manifest()
    files = sorted(PROCESSED.glob("C*.csv"))
    check(bool(files), f"no C*.csv in {PROCESSED}")
    nodes = pd.concat([load_campaign(f) for f in files], ignore_index=True)
    graphs = load_graphs(manifest, set(nodes["topology"]))
    nodes = enrich_nodes(nodes, graphs, manifest)
    runs = compute_runs(nodes, graphs, manifest)
    sanity_checks(runs, nodes)
    summary = summarize(runs)

    PROCESSED.mkdir(parents=True, exist_ok=True)
    nodes.to_csv(PROCESSED / "nodes.csv", index=False)
    runs.to_csv(PROCESSED / "runs.csv", index=False)
    summary.to_csv(PROCESSED / "summary.csv", index=False)

    style()
    fig1(summary)
    fig2(summary, runs)
    fig3(summary, runs)
    fig4(summary)
    fig5(runs)
    fig6(summary)
    fig7(summary)
    fig8(summary)

    print(f"{len(files)} campaigns, {runs['run'].nunique()} runs, {len(nodes)} (run, node) rows")
    print("all sanity checks passed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except CheckError as exc:
        print(f"CHECK FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
