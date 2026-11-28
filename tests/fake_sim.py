#!/usr/bin/env python3
"""Stand-in for the OMNeT++ executable, used only by test_engine.py.

It understands the same command line as the real simulator, reads the
generated INI and NED files, simulates Diffuse-v3 and writes .sca files.
"""
import heapq
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine  # noqa: E402


def main(argv):
    opts = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-n", "-f", "-c", "-u"):
            opts[a] = argv[i + 1]
            i += 2
        else:
            if a.startswith("--result-dir="):
                opts["result"] = a.split("=", 1)[1]
            i += 1
    cfg = opts["-c"]
    ini = Path(opts["-f"]).read_text()
    block = re.search(r"\[Config " + re.escape(cfg) + r"\](.*?)(?=\n\[|\Z)", ini, re.S).group(1)
    network = re.search(r"network = (\S+)", block).group(1)
    repeat = int(re.search(r"repeat = (\d+)", block).group(1))
    init = int(re.search(r"index == (\d+)", block).group(1))
    dm = re.search(r"channel\.delay = (\d+(?:\.\d+)?)ms", block)
    delay = float(dm.group(1)) / 1000 if dm else 0.001
    text = None
    short = network.split(".")[-1]
    for root in opts["-n"].split(os.pathsep):
        for f in Path(root).rglob("*.ned"):
            t = f.read_text()
            if re.search(r"^\s*network\s+" + short + r"\b", t, re.M):
                text = t
    n = int(re.search(r"node\[(\d+)\]\s*:", text).group(1))
    edges = engine.parse_ned_edges(text, "node") or []
    adj = {i: set() for i in range(n)}
    for u, v in edges:
        adj[u].add(v)
        adj[v].add(u)
    for rep in range(repeat):
        sent = [0] * n
        recv = [0] * n
        dup = [0] * n
        zent = [0] * n
        first = {init: 0.0}
        done = {init}
        q = []
        c = 0
        Z0 = {init} | adj[init]
        for y in sorted(adj[init]):
            sent[init] += 1
            zent[init] += len(Z0)
            heapq.heappush(q, (delay, c, y, frozenset(Z0)))
            c += 1
        while q:
            t, _, v, Z = heapq.heappop(q)
            recv[v] += 1
            if v in done:
                dup[v] += 1
                continue
            done.add(v)
            first[v] = t
            Y = sorted(adj[v] - Z)
            Zn = set(Z) | set(Y)
            for y in Y:
                sent[v] += 1
                zent[v] += len(Zn)
                heapq.heappush(q, (t + delay, c, y, frozenset(Zn)))
                c += 1
        res = Path(opts["result"])
        res.mkdir(parents=True, exist_ok=True)
        with open(res / f"{cfg}-#{rep}.sca", "w") as f:
            f.write("version 3\n")
            f.write(f"run {cfg}-{rep}-20261128-12:00:00-1\n")
            f.write(f"attr configname {cfg}\nattr repetition {rep}\n")
            f.write('attr iterationvars ""\n')
            f.write("param *.node[*].initiator \"(index == %d)\"\n\n" % init)
            for k in range(n):
                m = f"{short}.node[{k}]"
                f.write(f"scalar {m} sent {sent[k]}\nscalar {m} received {recv[k]}\n")
                f.write(f"scalar {m} duplicates {dup[k]}\nscalar {m} zEntriesSent {zent[k]}\n")
                f.write(f"scalar {m} informed {1 if k in done else 0}\n")
                tv = repr(first[k]) if k in first else "-nan(ind)"
                f.write(f"scalar {m} firstReceptionTime {tv}\nattr unit s\n")
                f.write(f"scalar {m} crashed 0\nscalar {m} lost 0\n")
    print("<!> No more events, simulation completed")
    print("End.")


if __name__ == "__main__":
    main(sys.argv[1:])
