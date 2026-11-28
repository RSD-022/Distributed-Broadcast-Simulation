"""charts.py - matplotlib charts and the PDF export (imported lazily by the GUI)."""
from __future__ import annotations

import math
import time
from typing import Optional

import engine as E

PALETTE = ["#007AFF", "#FF9500", "#34C759", "#AF52DE", "#FF2D55", "#5AC8FA", "#5856D6", "#FFCC00"]
INK = "#1C1C1E"
MUTED = "#6E6E73"
GRID = "#E5E5EA"


def family_colors(stats_rows: list[dict]) -> dict:
    fams: list[str] = []
    for s in stats_rows:
        if s["family"] not in fams:
            fams.append(s["family"])
    return {f: PALETTE[i % len(PALETTE)] for i, f in enumerate(fams)}


def style_axes(ax) -> None:
    ax.set_facecolor("#FFFFFF")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=8, length=0)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def _rows(stats_rows: list[dict], metric: str) -> list[dict]:
    return [s for s in stats_rows if s["metric"] == metric and not E.isnan(s["mean"])]


def draw_bars(ax, stats_rows: list[dict], metric: str, colors: Optional[dict] = None) -> bool:
    rows = _rows(stats_rows, metric)
    style_axes(ax)
    ax.set_title(E.metric_title(metric), loc="left", fontsize=11, color=INK, fontweight="bold")
    if not rows:
        ax.text(0.5, 0.5, "No data for this metric", ha="center", va="center", color=MUTED, transform=ax.transAxes)
        return False
    colors = colors or family_colors(stats_rows)
    xs = list(range(len(rows)))
    ax.bar(xs, [r["mean"] for r in rows], color=[colors[r["family"]] for r in rows], width=0.68, zorder=2)
    err = [0 if E.isnan(r["ci95"]) else r["ci95"] for r in rows]
    if any(err):
        ax.errorbar(xs, [r["mean"] for r in rows], yerr=err, fmt="none", ecolor=INK, elinewidth=1, capsize=3, zorder=3)
    ax.set_xticks(xs)
    ax.set_xticklabels([r["topology"] for r in rows], rotation=35 if len(rows) > 5 else 0,
                       ha="right" if len(rows) > 5 else "center")
    return True


def draw_lines(ax, stats_rows: list[dict], metric: str, colors: Optional[dict] = None) -> bool:
    rows = _rows(stats_rows, metric)
    style_axes(ax)
    ax.set_title(E.metric_title(metric) + " by number of nodes", loc="left", fontsize=11, color=INK, fontweight="bold")
    colors = colors or family_colors(stats_rows)
    fams: dict[str, list[dict]] = {}
    for r in rows:
        fams.setdefault(r["family"], []).append(r)
    drawn = 0
    for fam, lst in fams.items():
        lst = sorted(lst, key=lambda r: r["n"])
        if len(lst) < 2:
            continue
        xs = [r["n"] for r in lst]
        ys = [r["mean"] for r in lst]
        err = [0 if E.isnan(r["ci95"]) else r["ci95"] for r in lst]
        label = fam.replace("custom:", "Custom:")
        label = E.FAMILY_TITLES.get(fam, label)
        ax.errorbar(xs, ys, yerr=err if any(err) else None, marker="o", markersize=5, linewidth=2,
                    color=colors[fam], label=label, capsize=3, zorder=3)
        drawn += 1
    if not drawn:
        ax.text(0.5, 0.5, "Needs two or more sizes\nfor the same topology", ha="center", va="center",
                color=MUTED, transform=ax.transAxes)
        return False
    ax.set_xlabel("Number of nodes", color=MUTED, fontsize=9)
    ax.legend(frameon=False, fontsize=8, labelcolor=INK)
    return True


def can_draw_lines(stats_rows: list[dict], metric: str) -> bool:
    count: dict[str, int] = {}
    for r in _rows(stats_rows, metric):
        count[r["family"]] = count.get(r["family"], 0) + 1
    return any(v >= 2 for v in count.values())


def make_figure(stats_rows: list[dict], metric: str, mode: str, size=(7.2, 3.6)):
    from matplotlib.figure import Figure
    fig = Figure(figsize=size, dpi=100, facecolor="#FFFFFF")
    ax = fig.add_subplot(111)
    if mode == "lines":
        draw_lines(ax, stats_rows, metric)
    else:
        draw_bars(ax, stats_rows, metric)
    fig.tight_layout()
    return fig


def _table(fig, ax, header: list[str], rows: list[list[str]], title: str) -> None:
    ax.axis("off")
    ax.set_title(title, loc="left", fontsize=13, color=INK, fontweight="bold")
    if not rows:
        ax.text(0, 0.9, "Nothing to show", color=MUTED)
        return
    tab = ax.table(cellText=rows, colLabels=header, loc="upper left", cellLoc="left", colLoc="left")
    tab.auto_set_font_size(False)
    tab.set_fontsize(8)
    tab.scale(1, 1.35)
    for (r, c), cell in tab.get_celld().items():
        cell.set_edgecolor(GRID)
        if r == 0:
            cell.set_facecolor("#F2F2F7")
            cell.set_text_props(fontweight="bold", color=INK)


def export_pdf(path: str, data: dict, metric_keys: list[str], alg_name: str = "") -> None:
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure
    stats = data["stats"]
    meta = data.get("meta", {})
    colors = family_colors(stats)
    landscape = (11.69, 8.27)
    with PdfPages(path) as pdf:
        # cover
        fig = Figure(figsize=landscape, facecolor="#FFFFFF")
        fig.text(0.06, 0.88, "Simulation report", fontsize=26, fontweight="bold", color=INK)
        fig.text(0.06, 0.83, alg_name or meta.get("algorithm", ""), fontsize=14, color="#007AFF")
        topo = sorted({r["topology"] for r in data["rows"]}, key=lambda t: t)
        lines = [f"Created: {meta.get('created', time.strftime('%Y-%m-%d %H:%M'))}",
                 f"Topologies: {len(topo)}", f"Runs: {len(data['rows'])}",
                 "Metrics: " + ", ".join(E.metric_title(k) for k in metric_keys)]
        st = meta.get("settings", {})
        if st:
            d = (f"{st.get('delay_ms')} ms" if st.get("delay_mode") == "constant"
                 else f"random {st.get('delay_min_ms')} to {st.get('delay_max_ms')} ms")
            lines += [f"Runs per topology: {st.get('repetitions')}", f"Link delay: {d}",
                      f"Initiator: node {st.get('initiator')}"]
        for i, ln in enumerate(lines):
            fig.text(0.06, 0.74 - i * 0.045, ln, fontsize=11, color=INK, wrap=True)
        pdf.savefig(fig)
        # best topology summary
        header = ["Metric", "Winner (average rank)", "Average rank"]
        rows = [[E.metric_title(o["metric"]), o["winner"], f"{o['avg_rank']:.2f}"] for o in data["best_overall"]]
        fig = Figure(figsize=landscape, facecolor="#FFFFFF")
        _table(fig, fig.add_subplot(211), header, rows, "Best topology overall (lowest average rank across sizes)")
        header2 = ["Metric", "Nodes", "Best topology", "Mean value", "Compared"]
        rows2 = [[E.metric_title(b["metric"]), str(b["n"]), b["best"], E.fmt_num(b["value"]), str(b["compared"])]
                 for b in data["best_by_n"]]
        _table(fig, fig.add_subplot(212), header2, rows2[:14], "Best topology for each number of nodes")
        pdf.savefig(fig)
        if len(rows2) > 14:
            for start in range(14, len(rows2), 24):
                fig = Figure(figsize=landscape, facecolor="#FFFFFF")
                _table(fig, fig.add_subplot(111), header2, rows2[start:start + 24], "Best topology for each number of nodes (continued)")
                pdf.savefig(fig)
        # charts, one page per metric
        for mk in metric_keys:
            fig = Figure(figsize=landscape, facecolor="#FFFFFF")
            ax1 = fig.add_subplot(121)
            draw_bars(ax1, stats, mk, colors)
            ax2 = fig.add_subplot(122)
            draw_lines(ax2, stats, mk, colors)
            fig.tight_layout(pad=2.5)
            pdf.savefig(fig)
        # statistics tables
        header3 = ["Topology", "Nodes", "Metric", "Runs", "Mean", "Std dev", "95% CI", "Min", "Max"]
        rows3 = [[s["topology"], str(s["n"]), E.metric_title(s["metric"]), str(s["runs"]), E.fmt_num(s["mean"]),
                  E.fmt_num(s["sd"]), E.fmt_num(s["ci95"]), E.fmt_num(s["min"]), E.fmt_num(s["max"])] for s in stats]
        for start in range(0, len(rows3), 28):
            fig = Figure(figsize=landscape, facecolor="#FFFFFF")
            _table(fig, fig.add_subplot(111), header3, rows3[start:start + 28], "Statistics")
            pdf.savefig(fig)
        info = pdf.infodict()
        info["Title"] = "Simulation report"
        info["Creator"] = "Diffuse Lab"
