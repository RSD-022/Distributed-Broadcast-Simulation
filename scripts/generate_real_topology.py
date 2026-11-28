#!/usr/bin/env python3
"""Import a real-world topology from an SNDlib-native text file.

For a given topology this script performs the three steps documented in
data/topologies/real/README.md, fully automatically:

  1. Sort node names alphabetically and assign stable integer IDs 0..n-1.
  2. Write one undirected NED connection per link:
     node[i].gate++ <--> Link <--> node[j].gate++;
  3. Compute per-node id, name, degree and eccentricity (via BFS) and write
     them to a _nodes.csv file.

It also writes:

  * simulations/real/<Name>.ned          OMNeT++ NED network
  * data/topologies/real/<Name>.edges    one "u v" per line, u < v
  * data/topologies/real/<Name>_nodes.csv per-node table
  and appends/updates one row in data/topologies/manifest.csv.

Raw text format (SNDlib native format, type: network):

    ?SNDlib native format; type: network; version: 1.0
    # network <name>

    NODES (
      <node_name> ( <longitude> <latitude> )
      ...
    )

    LINKS (
      <link_id> ( <source> <target> ) <capacity> ... ( {<module> <cost>}* )
      ...
    )

Only the NODES and LINKS sections are read. Coordinates, capacities, costs
and all other SNDlib attributes are ignored.

Usage (from anywhere):
    python3 scripts/generate_real_topology.py --name Abilene \
        --file data/topologies/real/raw/abilene.txt

    # Import a brand-new topology:
    python3 scripts/generate_real_topology.py --name MyNet \
        --file data/topologies/real/raw/mynet.txt
"""
import argparse
import csv
import hashlib
import re
import sys
from collections import defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NED_DIR = ROOT / "simulations" / "real"
EDGE_DIR = ROOT / "data" / "topologies" / "real"
NODES_DIR = ROOT / "data" / "topologies" / "real"
MANIFEST = ROOT / "data" / "topologies" / "manifest.csv"
MANIFEST_FIELDS = [
    "name", "family", "n", "m", "avg_degree", "diameter",
    "seed", "source", "sha256",
]


def parse_sndlib_network(text):
    """Parse an SNDlib-native network text file.

    Returns (names, edges) where names is the list of node names as they
    appear in the NODES section, and edges is a list of
    (source_name, target_name) tuples as they appear in the LINKS section.
    """
    names = []
    edges = []
    in_nodes = False
    in_links = False

    for raw_line in text.splitlines():
        line = raw_line.strip()

        # Skip blank lines and comments
        if not line or line.startswith("#"):
            continue

        if line.upper().startswith("NODES"):
            in_nodes = True
            in_links = False
            continue
        if line.upper().startswith("LINKS"):
            in_links = True
            in_nodes = False
            continue
        if line.startswith(")"):
            in_nodes = False
            in_links = False
            continue
        if line.upper().startswith("META"):
            in_nodes = False
            in_links = False
            continue

        if in_nodes:
            # <node_name> ( <longitude> <latitude> )
            m = re.match(r"^(\S+)\s*\(", line)
            if m:
                names.append(m.group(1))

        elif in_links:
            # <link_id> ( <source> <target> ) <capacity> ...
            m = re.match(r"^\S+\s*\(\s*(\S+)\s+(\S+)\s*\)", line)
            if m:
                edges.append((m.group(1), m.group(2)))

    return names, edges


def build_graph(names, edges):
    """Validate and build the graph structure.

    Returns (id_by_name, adjacency, undirected_edges, sorted_names).

    Raises ValueError on validation problems (unknown endpoint, self-loop,
    disconnected graph).
    """
    name_set = set(names)
    for u, v in edges:
        if u not in name_set:
            raise ValueError(
                f"link endpoint '{u}' not found in NODES section"
            )
        if v not in name_set:
            raise ValueError(
                f"link endpoint '{v}' not found in NODES section"
            )

    # Step 1: sort node names alphabetically, assign IDs 0..n-1.
    sorted_names = sorted(names)
    id_by_name = {name: i for i, name in enumerate(sorted_names)}
    n = len(sorted_names)

    # Step 2: build undirected edges with u < v, deduplicated.
    undirected = set()
    for u, v in edges:
        uid = id_by_name[u]
        vid = id_by_name[v]
        if uid == vid:
            raise ValueError(
                f"self-loop on node {uid} ('{u}')"
            )
        a, b = (uid, vid) if uid < vid else (vid, uid)
        undirected.add((a, b))

    # Adjacency lists.
    adjacency = defaultdict(set)
    for u, v in undirected:
        adjacency[u].add(v)
        adjacency[v].add(u)

    # Connectivity check.
    if n > 0:
        seen = {0}
        q = deque([0])
        while q:
            node = q.popleft()
            for nb in adjacency.get(node, ()):
                if nb not in seen:
                    seen.add(nb)
                    q.append(nb)
        if len(seen) != n:
            raise ValueError(
                f"graph is not connected: {len(seen)}/{n} nodes reachable "
                f"from node 0"
            )

    return id_by_name, adjacency, sorted(undirected), sorted_names


def bfs_from(adjacency, n, source):
    """BFS from source; returns (dist_dict, reached_count)."""
    dist = {source: 0}
    q = deque([source])
    while q:
        u = q.popleft()
        for v in adjacency.get(u, ()):
            if v not in dist:
                dist[v] = dist[u] + 1
                q.append(v)
    return dist, len(dist)


def compute_eccentricity(adjacency, n, source):
    dist, reached = bfs_from(adjacency, n, source)
    if reached != n:
        return None
    return max(dist.values())


def compute_diameter(adjacency, n):
    best = 0
    for s in range(n):
        dist, reached = bfs_from(adjacency, n, s)
        if reached != n:
            return None
        best = max(best, max(dist.values()))
    return best


def try_networkx(adjacency, n, undirected_edges):
    """Try networkx for eccentricity/diameter; fall back to built-in BFS."""
    try:
        import networkx as nx
    except ImportError:
        return None, None
    g = nx.Graph()
    g.add_nodes_from(range(n))
    for u, v in undirected_edges:
        g.add_edge(u, v)
    if not nx.is_connected(g):
        return None, None
    ecc = dict(nx.eccentricity(g))
    diameter = nx.diameter(g)
    return ecc, diameter


def write_ned(path, name, n, undirected_edges):
    lines = [
        f"// {name} topology from SNDlib",
        "// Converted to OMNeT++ NED by scripts/generate_real_topology.py",
        "//",
        "",
        "package real;",
        "",
        "import Node3;",
        "import Link;",
        "",
        f"network {name}",
        "{",
        "    submodules:",
        f"        node[{n}]: Node3;",
        "",
        "    connections allowunconnected:",
    ]
    for u, v in undirected_edges:
        lines.append(
            f"        node[{u}].gate++ <--> Link <--> node[{v}].gate++;"
        )
    lines += ["}", ""]
    path.write_text("\n".join(lines))


def write_edges(path, undirected_edges):
    lines = [f"{u} {v}" for u, v in undirected_edges]
    path.write_text("\n".join(lines) + ("\n" if lines else ""))


def write_nodes_csv(path, sorted_names, id_by_name, adjacency, n,
                    ecc_by_node):
    rows = []
    for name in sorted_names:
        nid = id_by_name[name]
        degree = len(adjacency.get(nid, ()))
        ecc = ecc_by_node.get(nid)
        rows.append({
            "id": nid,
            "name": name,
            "degree": degree,
            "eccentricity": "" if ecc is None else ecc,
        })
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["id", "name", "degree", "eccentricity"],
            lineterminator="\n",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def update_manifest(row):
    rows = {}
    if MANIFEST.exists():
        with MANIFEST.open(newline="") as f:
            for r in csv.DictReader(f):
                rows[r["name"]] = r
    rows[row["name"]] = {k: str(v) for k, v in row.items()}
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    with MANIFEST.open("w", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=MANIFEST_FIELDS, lineterminator="\n"
        )
        writer.writeheader()
        for name in sorted(rows):
            writer.writerow(rows[name])


def sha256_file(path):
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "--name", required=True,
        help="Topology name (e.g. Abilene). Used for NED network name and "
             "file names.",
    )
    ap.add_argument(
        "--file", required=True,
        help="Path to the raw SNDlib-native topology text file.",
    )
    ap.add_argument(
        "--package", default="real",
        help="NED package name (default: real).",
    )
    ap.add_argument(
        "--source", default="https://sndlib.put.poznan.pl",
        help="Source URL recorded in manifest.csv (default: SNDlib).",
    )
    args = ap.parse_args()

    src_path = Path(args.file)
    if not src_path.is_file():
        sys.exit(f"input file not found: {src_path}")

    text = src_path.read_text()
    names, edges = parse_sndlib_network(text)

    if not names:
        sys.exit("no nodes found in NODES section")
    if not edges:
        sys.exit("no links found in LINKS section")

    id_by_name, adjacency, undirected_edges, sorted_names = build_graph(
        names, edges
    )
    n = len(sorted_names)
    m = len(undirected_edges)

    # Eccentricity: try networkx first, fall back to built-in BFS.
    nx_result = try_networkx(adjacency, n, undirected_edges)
    if nx_result[0] is not None:
        ecc_by_node, diameter = nx_result
    else:
        ecc_by_node = {}
        for s in range(n):
            ecc_by_node[s] = compute_eccentricity(adjacency, n, s)
        diameter = compute_diameter(adjacency, n)

    # Create output directories.
    NED_DIR.mkdir(parents=True, exist_ok=True)
    EDGE_DIR.mkdir(parents=True, exist_ok=True)
    NODES_DIR.mkdir(parents=True, exist_ok=True)

    # Step 2 output: NED file.
    ned_path = NED_DIR / f"{args.name}.ned"
    write_ned(ned_path, args.name, n, undirected_edges)

    # Edge list (u v, u < v).
    edge_path = EDGE_DIR / f"{args.name}.edges"
    write_edges(edge_path, undirected_edges)

    # Step 3 output: per-node CSV.
    nodes_csv_path = NODES_DIR / f"{args.name}_nodes.csv"
    write_nodes_csv(
        nodes_csv_path, sorted_names, id_by_name, adjacency, n, ecc_by_node
    )

    # Manifest row.
    avg_degree = (2 * m / n) if n else 0.0
    row = {
        "name": args.name,
        "family": "real",
        "n": n,
        "m": m,
        "avg_degree": f"{avg_degree:.3f}",
        "diameter": diameter if diameter is not None else "",
        "seed": "",
        "source": args.source,
        "sha256": sha256_file(edge_path),
    }
    update_manifest(row)

    print(
        f"{args.name}: n={n} m={m} diameter={diameter} "
        f"avg_degree={avg_degree:.3f}"
    )
    print(f"  wrote {ned_path}")
    print(f"  wrote {edge_path}")
    print(f"  wrote {nodes_csv_path}")
    print(f"  updated {MANIFEST}")


if __name__ == "__main__":
    main()
