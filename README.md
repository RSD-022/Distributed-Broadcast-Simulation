# Simulation Campaigns in OMNeT++: Evaluating the Diffuse-v3 Broadcast Algorithm

Distributed Algorithms mini-project, École Militaire Polytechnique, Networks and Distributed Systems, 2026/2027.

We implement the Diffuse-v3 broadcast algorithm in OMNeT++, validate it on hand-computed cases, and use it as the case study for reproducible simulation campaigns: **72,106 runs** on 27 topologies, with fault models, paired seeds, automatic checks and confidence intervals. A desktop application, **Diffuse Lab**, runs the same simulator from a GUI.

## Team

| Member | In the talk |
|:--|:--|
| EOC Metatla Oudai | Part 1: why campaigns, the node model, Diffuse-v3, the networks, the research question |
| EOC Bekihal Ali Mokhtar | Part 2: how the campaigns are built, seeds, the analysis pipeline |
| EOC Halitim Ahmed Abdessalam | Part 3: results, Diffuse Lab demo, conclusion |

Assigned by Col. Senouci.

## Research question and hypotheses

**How do we design, run and analyse a reproducible simulation campaign in OMNeT++, and what does it reveal about a distributed algorithm?**

- **H1** For a fixed number of nodes, changing the connectivity changes the number of messages.
- **H2** Increasing the link delay increases the broadcast time.
- **H3** The initiator's position influences the broadcast time, particularly on long paths.
- **H4** Crashes and message loss reduce the fraction of informed nodes, by different mechanisms.
- **H5** The set `Z` trades fewer transmissions against larger messages.
- **H6** (exploratory, GÉANT only) Timing faults increase the time without reducing coverage; response and Byzantine faults can leave reachable nodes uninformed.

## Repository layout

```text
Makefile                    builds the simulator src/diffuse
requirements.txt            Python packages for the analysis and for Diffuse Lab
src/                        Node3.cc (Diffuse-v3 process + 5 fault models), Node3.ned, DiffuseMessage.msg
simulations/
  omnetpp.ini               lab run, validation V1–V7, failure tests F7/F8
  campaigns.ini             the 11 campaign configurations (72,106 runs)
  Network3.ned, Link.ned    9-node lab network, delay channel
  validation/ synthetic/ real/   test networks, 24 synthetic graphs, 3 SNDlib backbones
data/topologies/            .edges, _nodes.csv and manifest.csv for every topology
scripts/
  generate_topologies.py    builds the 24 synthetic topologies
  generate_real_topology.py converts the SNDlib files (Abilene, GÉANT, Germany50)
  run_validation.sh         runs V1–V7
  run_campaign.sh           runs one campaign configuration in Cmdenv
  export_results.sh         .sca files -> CSV-S (opp_scavetool)
  analyze_results.py        checks, nodes/runs/summary tables, figures F1–F8
  summary.sh, sum_scalars.py  quick inspection helpers
tests/                      hand traces, validation and failure-test results, Diffuse Lab tests
results/                    analysed tables and figures of the reference batch
experiments/methodology.md  campaign design
docs/Report.pdf             the final report (LaTeX source in docs/Report/)
docs/diffuse_lab.md         Diffuse Lab user guide
presentation/               Simulation_Campaigns_Talk.html (the slides) and speaker notes
app.py engine.py widgets.py charts.py   Diffuse Lab
```

## Requirements

- OMNeT++ 6.4.0 or 6.5.0 (tested on both)
- Python 3.10 or later, with Tkinter for Diffuse Lab (`sudo apt install python3-tk` on Ubuntu)
- About 5 GB of free disk space for the full 72,106-run batch (the raw `.sca` files can be deleted after export)

Activate OMNeT++ in every new terminal:

```bash
source ~/omnetpp-6.4.0/setenv   # adjust to your installation
```

Create the Python environment once:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Build

```bash
make makefiles   # once per clone
make
```

This produces `src/diffuse`. Rebuild only after changing the C++ or `.msg` files; NED and INI files are read at run time.

## Quick checks

The lab network (9 nodes, 9 links, 100 ms per link):

```bash
cd simulations
../src/diffuse -u Cmdenv -n ../src:. -c RunDiffuse3
../scripts/summary.sh RunDiffuse3
cd ..
```

Expected: `sent=10 received=10 duplicates=2 informed=9 lastArrival=0.4s`. Use `-u Qtenv` for the graphical run. Cmdenv reports that the 100 s time limit was reached: OMNeT++ 6 ends every run at `sim-time-limit`, but the broadcast itself is over at 0.4 s.

The validation suite V1–V7 (expected values in `tests/validation_results.md`):

```bash
scripts/run_validation.sh
```

The failure tests (expected values in `tests/failure_tests.md` and `tests/failure_tests_b.md`): run the configurations `F7_NoFailures`, `F7_AllLost`, `F7_AllCrashed`, `F7_MiddleCrash`, `F8_Late`, `F8_Wrong_Middle` and `F8_Byz_Middle` of `omnetpp.ini` the same way as `RunDiffuse3`.

## The campaigns

`simulations/campaigns.ini` defines 11 configurations. Every campaign extends `CampaignBase` (initiator 0, no faults, 1 ms links, `seed-set = ${repetition}`) and changes only what it studies.

| Configuration | Hypothesis | What varies | Runs |
|:--|:--|:--|--:|
| `C1_Size` | H1, H5 | 6 families × 4 sizes (10, 20, 50, 100) | 24 |
| `C2_Delay` | H2 | 3 real networks × constant delay 1…3333 ms | 9,999 |
| `C2_RandomDelay` | H2 | 3 real networks, delay U(1, 200) ms, 3,333 repetitions | 9,999 |
| `C3_Initiator_*` (3 configs) | H3 | every node as initiator on the 3 real networks | 84 |
| `C4_Crash` | H4 | crash p ∈ {0, 0.1, …, 0.5}, 2,000 repetitions, GÉANT | 12,000 |
| `C4_Loss` | H4 | loss q ∈ {0, 0.05, 0.1, 0.2, 0.3}, 2,000 repetitions, GÉANT | 10,000 |
| `C4_Late`, `C4_Wrong`, `C4_Byzantine` | H6 | 4 levels each, 2,500 repetitions, GÉANT | 30,000 |
| **Total** | | | **72,106** |

### Run a campaign

```bash
scripts/run_campaign.sh C4_Crash mybatch      # simulations/results/campaigns/mybatch/C4_Crash/
scripts/export_results.sh C4_Crash mybatch    # results/processed/C4_Crash.csv
```

`run_campaign.sh` refuses to overwrite an existing batch and stores the git revision, the uncommitted changes and both INI files next to the `.sca` files. `export_results.sh` overwrites `results/processed/<config>.csv`.

### Run the whole batch

```bash
for c in C1_Size C2_Delay C2_RandomDelay C3_Initiator_Abilene C3_Initiator_Geant \
         C3_Initiator_Germany50 C4_Crash C4_Loss C4_Late C4_Wrong C4_Byzantine; do
  scripts/run_campaign.sh "$c" batch72k && scripts/export_results.sh "$c" batch72k
done
```

This takes about 25 minutes on a laptop and about 4 GB of disk under `simulations/results/campaigns/batch72k/` (ignored by Git).

## Analysis

`scripts/analyze_results.py` stops at the first failed check (message conservation, reliable-run bounds `n − 1 ≤ M ≤ 2m − (n − 1)`, `duplicates = M − (n − 1)`, `T = ecc × d`) and then writes three levels of results:

- `nodes.csv`: one row per node of each run
- `runs.csv`: one row per run (messages, coverage, broadcast time, control bytes)
- `summary.csv`: mean, standard deviation and 95 % confidence interval per setting

## Results in this repository

`results/processed/` and `results/figures/` hold the first, 547-run reference batch (`campaigns.ini` at revision `415b097`). They regenerate from the committed CSV-S files:

```bash
source .venv/bin/activate
python3 scripts/analyze_results.py
```

Expected: `11 campaigns, 547 runs, 14100 (run, node) rows` then `all sanity checks passed`. The figures are byte-identical to the committed ones.

To analyse the 72,106-run batch, run and export it first (see "Run the whole batch"), then pass the random-delay bounds of `C2_RandomDelay`:

```bash
python3 scripts/analyze_results.py --random-delay 1 200
```

Expected: `11 campaigns, 72106 runs, 1708152 (run, node) rows` then `all sanity checks passed`. It takes about 8 minutes and 2 GB of memory. The script writes into `results/processed/` and `results/figures/`, replacing the reference files there.

## The report and the slides

- `docs/Report.pdf` is the final report. To rebuild it: `cd docs/Report && latexmk -pdf main.tex` (needs a LaTeX distribution).
- `presentation/Simulation_Campaigns_Talk.html` is the talk. Open it in Chrome or Firefox: → or space for the next step, ← back, N speaker notes and timer, F full screen, P to jump to any slide.

## Diffuse Lab

A desktop application (Python, Tkinter) to check, build, simulate, draw networks and compare results without the command line. Start it from a terminal where OMNeT++ is active (full guide: `docs/diffuse_lab.md`):

```bash
source .venv/bin/activate
python3 app.py
```

(On Windows, start the OMNeT++ shell `mingwenv.cmd`, then `py app.py`.) The five pages are Algorithm, Build, Simulate, Draw and Results. Results are saved in `app_results/<date>_<name>/`. To simulate a failure, add for example `**.crashProb = 0.3` in *Algorithm → Details → Extra INI lines*. Its tests need no OMNeT++; run them in a terminal where OMNeT++ is **not** activated, because one test checks that the build is blocked without it:

```bash
python3 tests/test_engine.py
python3 tests/smoke_ui.py
```

## Limits

Links model propagation delay only (no bandwidth, queue or MAC layer); one broadcast per run; crashes happen before the broadcast starts; lost copies are not retried; the failure campaigns use GÉANT only; one random graph per size.
