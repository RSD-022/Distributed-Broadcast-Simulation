#!/usr/bin/env python3
"""Checks the engine without OMNeT++ (uses tests/fake_sim.py).

Run:  py tests/test_engine.py
"""
import math
import os
import stat
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import engine as E  # noqa: E402


def check(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        check.failed += 1


check.failed = 0


def make_project(tmp: Path) -> E.Algorithm:
    (tmp / "src").mkdir()
    (tmp / "simulations").mkdir()
    (tmp / "src" / "Node3.ned").write_text("simple Node3\n{\n    parameters:\n        bool initiator = default(false);\n    gates:\n        inout gate[];\n}\n")
    (tmp / "src" / "Node3.cc").write_text("// stub\n")
    (tmp / "simulations" / "Link.ned").write_text("channel Link extends ned.DelayChannel\n{\n    delay = default(1ms);\n}\n")
    (tmp / "simulations" / "omnetpp.ini").write_text("[General]\n")
    (tmp / "simulations" / "Tiny.ned").write_text(
        "package real;\nimport Node3;\nimport Link;\nnetwork Tiny\n{\n    submodules:\n        node[4]: Node3;\n"
        "    connections:\n        node[0].gate++ <--> Link <--> node[1].gate++;\n"
        "        node[1].gate++ <--> Link <--> node[2].gate++;\n        node[2].gate++ <--> Link <--> node[3].gate++;\n"
        "        node[3].gate++ <--> Link <--> node[0].gate++;\n}\n")
    # fake executable named like the real one
    binp = tmp / "src" / "fakebin"
    binp.write_text(f"#!{sys.executable}\nimport sys\nsys.path.insert(0, r'{HERE}')\nimport fake_sim\nfake_sim.main(sys.argv[1:])\n")
    binp.chmod(binp.stat().st_mode | stat.S_IEXEC)
    return E.autodetect(str(tmp))


def main():
    tmp = Path(tempfile.mkdtemp())
    alg = make_project(tmp)
    alg.binary = "fakebin"

    check(alg.node_module == "Node3" and alg.link_channel == "Link", f"autodetect modules ({alg.node_module}, {alg.link_channel})")
    check(alg.gate_name == "gate", "autodetect gate name")

    # generators
    for fam, n, m in [("line", 10, 9), ("ring", 10, 10), ("star", 10, 9), ("tree", 20, 19),
                      ("grid", 50, 85), ("complete", 20, 190), ("random", 20, None)]:
        edges, _ = E.generate(fam, n, 1)
        check(E.is_connected(n, edges) and (m is None or len(edges) == m), f"{fam}{n}: {len(edges)} edges, connected")
    check(E.generate("random", 50, 3) == E.generate("random", 50, 3), "random graph is reproducible")
    gs = E.graph_stats(10, E.generate("ring", 10)[0])
    check(gs["diameter"] == 5, "ring10 diameter 5")

    # NED text and edge parsing round trip
    it = E.item_generated(alg, "ring", 6, 1)
    check(E.parse_ned_edges(it.ned, "node") == it.edges or sorted(E.parse_ned_edges(it.ned, "node")) == sorted(tuple(sorted(e)) for e in it.edges), "NED edges parse back")
    cu = E.item_custom(alg, {"name": "demo", "nodes": [[0, 0], [1, 1], [2, 2]], "edges": [[0, 1, 5], [1, 2, 7.5]]})
    check("delay = 5ms" in cu.ned and "delay = 7.5ms" in cu.ned, "custom NED has per-link delays")
    check(E.parse_ned_edges(cu.ned, "node") == [(0, 1), (1, 2)], "custom NED edges parse (inline braces)")

    nets = E.scan_networks(alg)
    check([x["qualified"] for x in nets] == ["real.Tiny"] and nets[0]["n"] == 4 and len(nets[0]["edges"]) == 4, "declared network scan")

    # run
    items = [E.item_generated(alg, f, n, 1) for f in ("line", "ring") for n in (6, 10)]
    items.append(E.item_declared(nets[0]))
    items.append(cu)
    st = E.SimSettings(repetitions=3, delay_ms=2, metrics=[m.key for m in E.METRICS], sum_all_scalars=True, run_name="unit test")
    task = E.Task(E.run_simulations, alg, os.environ.copy(), items, st)
    lines = []
    task.emit = lambda text, kind="out": lines.append((kind, text))  # type: ignore
    task.progress = lambda *a: None  # type: ignore
    res = E.run_simulations(task, alg, os.environ.copy(), items, st)
    for k, t in lines:
        if k == "err":
            print("   ", t)
    check(res is not None and res["topologies"] == 6, f"run finished: {res}")
    out = Path(res["out_dir"])
    for f in ("detailed_nodes.csv", "summary_runs.csv", "stats.csv", "best_by_size.csv", "best_overall.csv", "meta.json", "run.ini"):
        check((out / f).is_file(), f"saved {f}")

    data = E.load_result_dir(out)
    rows = {r["topology"]: r for r in data["rows"] if r["repetition"] == 0}
    check(rows["Line6"]["sent"] == 5 and rows["Line6"]["duplicates"] == 0, "Line6: 5 sent, 0 duplicates")
    check(abs(rows["Line6"]["time_ms"] - 10.0) < 1e-6, f"Line6 broadcast time = 5 hops x 2 ms ({rows['Line6']['time_ms']})")
    check(rows["Ring10"]["sent"] == 11 and rows["Ring10"]["duplicates"] == 2, "Ring10: 11 sent, 2 duplicates (as found earlier)")
    check(rows["Ring10"]["cov_all"] == 1.0 and rows["Ring10"]["cov_reach"] == 1.0, "Ring10 coverage 1")
    check(rows["real.Tiny"]["n"] == 4, "declared network n from results")
    check(rows["Line6"]["control_bytes"] > 0 and rows["Line6"]["diameter"] == 5, "control bytes and diameter present")
    check("sum:sent" in rows["Line6"], "optional raw scalar sums")

    best_n, overall = E.best_table(data["stats"])
    sent6 = [b for b in best_n if b["metric"] == "sent" and b["n"] == 6]
    check(sent6 and "Line6" in sent6[0]["best"], f"best topology for messages at n=6: {sent6[0]['best'] if sent6 else None}")
    check(any(o["metric"] == "sent" for o in overall), "overall winner by average rank")
    sd = [s for s in data["stats"] if s["topology"] == "Line6" and s["metric"] == "sent"][0]
    check(sd["runs"] == 3 and sd["sd"] == 0 and sd["mean"] == 5, "stats: 3 runs, sd 0, mean 5")

    # preflight (opp_makemake is not installed here, so it must fail clearly)
    checks = E.preflight(alg, E.build_env(""))
    labels = {c.label: c.level for c in checks}
    check(labels.get("Node module") == "ok" and labels.get("Executable") == "ok", "preflight reads project")
    check(labels.get("opp_makemake") == "fail" and not E.checks_ready(checks), "preflight blocks build without OMNeT++ tools")

    # NED path and INI
    gd = E.pick_gen_dir(alg)
    check(E.ned_path(alg, gd).count(os.pathsep) == 2, f"NED path: {E.ned_path(alg, gd)}")

    print("\nFAILED: %d" % check.failed if check.failed else "\nALL CHECKS PASSED")
    return 1 if check.failed else 0


if __name__ == "__main__":
    sys.exit(main())
