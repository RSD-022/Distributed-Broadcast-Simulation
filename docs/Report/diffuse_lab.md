# Diffuse Lab

One app to build an OMNeT++ algorithm, simulate it on many topologies, and compare the results.

## Start (Windows)

1. Open the **OMNeT++ shell** (`mingwenv.cmd`). Starting from this shell is important:
   it gives the app `opp_makemake` and `make`.
2. Go to the app folder and install the chart library once:

       pip install matplotlib

3. Start the app:

       py app.py

## Where to put it

Put the `diffuse_lab` folder **inside your project folder**
(next to `src` and `simulations`). The app then finds Diffuse-v3 by itself.
Add these two lines to `.gitignore` so results are not pushed:

    diffuse_lab/
    app_results/
    app_generated/

## The five pages

| Page | What you do |
|---|---|
| **Algorithm** | Pick an algorithm, or press *Add algorithm* and choose its folder. Press *Run checks*. Every line must be green or orange. |
| **Build** | The *Build* button turns on when the checks pass. The terminal shows the compiler output and errors. |
| **Simulate** | Choose topology families, numbers of nodes, simulations per topology, delay, metrics. Press *Run simulations*. CSV files are saved. |
| **Draw** | Draw your own network, set the delay of each link, save it. It then appears on the Simulate page. |
| **Results** | Charts, statistics, best topology (overall and per size). *Export PDF* and *Export CSV*. |

## Files saved for each run (folder `app_results/<date>_<name>/`)

- `detailed_nodes.csv` : every number of every node
- `summary_runs.csv` : one line per simulation, with the metrics
- `stats.csv` : mean, standard deviation, 95% confidence interval
- `best_by_size.csv`, `best_overall.csv` : best topology
- `meta.json`, `run.ini` : settings used

## Adding another algorithm

*Algorithm -> Add algorithm* -> choose the project folder. The app guesses the names
of the node module and the link channel. Correct them in *Details* if needed, press
*Save changes*, then *Run checks*. For folders that hold extra NED files, use *Add folder*.
The algorithm must expose a node vector with a gate vector, and an `initiator` parameter
(names can be changed in Details).

## Tests (no OMNeT++ needed)

    py tests/test_engine.py
    py tests/smoke_ui.py
