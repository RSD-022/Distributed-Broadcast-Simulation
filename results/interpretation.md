## Interpretation of Diffuse-v3 Results

Every number below comes from the final batch of **72,106 runs** defined in `simulations/campaigns.ini` and reported in `docs/Report.pdf` (Chapter IV). The batch regenerates with the commands of the README; `scripts/analyze_results.py --random-delay 1 200` then writes its `runs.csv`, `summary.csv` and figures F1–F8. The tables and figures committed in this folder are those of the first, 547-run reference batch.

### H1 — Connectivity Changes Message Count (**Supported, Non-Monotonic**)

At $n = 100$, message count $M$ ranges from **99** (line, tree, and complete) to **714** (random)—a **7.2×** spread—with clear differences at other network sizes as well (**Fig. F1**).

- **Edges vs. messages:** More edges do not automatically mean more messages. A complete graph has $m = 4,950$ edges yet still sends only $M = n - 1$ messages, matching a line and a tree.

- **Why $Z$ changes the count:** When a node receives the broadcast for the first time, it forwards only to neighbors not already in its known set $Z$, adding those neighbors to $Z$ first. Adding edges increases potential transmissions (bounded above by $2m - (n - 1)$), while also expanding $Z$, which suppresses redundant sends.

- **Role of cycles:**

    - **Trees and lines:** Every link is a tree edge with no cycles, so there are no redundant copies and $M = n - 1$.

    - **Rings:** Adding a single cycle causes the two wavefronts to meet on the opposite side, yielding $M = n + 1$ and **2 duplicate receptions** at every size.

    - **Grids and random graphs:** Overlapping cycles create extra paths and duplicate arrivals. At $n = 100$, the grid sends $M = 252$ messages (flooding bound **261**) with **153** duplicate arrivals, and the random graph sends $M = 714$ messages (bound **849**) with **615** duplicate arrivals.

    - **Complete graphs:** The initiator's first message already includes every node ID, so no other node forwards further; higher connectivity reduces $M$ and shifts overhead into message payload size (**H5**).

- **Real networks:** Sit between the extremes—Abilene has $M = 17$ (bound $19$), Geant has $M = 43$ (bound $51$), and Germany50 has $M = 104$ (bound $127$).

### H2 — Delay Increases Broadcast Time (**Supported**)

- **Constant delay (`C2_Delay`, Fig. F2a):** With constant link delays from **1 to 3,333 ms** in steps of 1 ms (9,999 runs), broadcast completion time $T$ is exactly proportional to the delay:

    - **Abilene:** $T = 5d$, from `5` to `16,665` ms

    - **Geant:** $T = 3d$, from `3` to `9,999` ms

    - **Germany50:** $T = 8d$, from `8` to `26,664` ms

    - This follows $T = \mathrm{ecc}(s) \cdot d$, verified in every constant-delay run and per node at $\mathrm{hops}(s, v) \cdot d$. Because the initiator is fixed, the broadcast moves as a wavefront where delay rescales time without changing which messages are sent.

- **Random delay (`C2_RandomDelay`, $\mathrm{Uniform}(1, 200)\text{ ms}$, $k = 3{,}333$ per network, Fig. F2b):** Mean broadcast times with 95% confidence intervals are:

    - **Abilene:** `441.09 ± 3.34` ms (std `98.3` ms; observed `124` to `858` ms; theoretical bounds `5` to `1,000` ms)

    - **Geant:** `313.51 ± 1.90` ms (std `55.8` ms; observed `155` to `531` ms; theoretical bounds `3` to `600` ms)

    - **Germany50:** `637.56 ± 2.97` ms (std `87.5` ms; observed `354` to `952` ms; theoretical bounds `8` to `1,600` ms)

    - Every run stays within $[\mathrm{ecc} \cdot 1\text{ ms},\ \mathrm{ecc} \cdot 200\text{ ms}]$, but $T = \mathrm{ecc} \cdot d$ no longer holds strictly because completion depends on the fastest path to the final informed node—not necessarily a hop-shortest path—and varies across random seeds.

### H3 — Initiator Position Matters (**Supported, Especially on Long Paths**)

Across all possible initiators on 1 ms links (**Fig. F3**), completion time $T$ matches initiator eccentricity with a correlation of **1.00**:

- **Abilene:** $T$ in `3–5` ms (2 ms spread between radius and diameter)

- **Geant:** $T$ in `3–5` ms

- **Germany50:** $T$ in `5–9` ms (4 ms spread—largest due to longer paths)

Because $T = \mathrm{ecc}(s) \cdot d$, initiator placement spans from graph radius (central node) to diameter (peripheral node), making the penalty $(\text{diameter} - \text{radius}) \times d$ largest on networks with longer paths. Initiator choice also slightly shifts total message counts—`16–17` on Abilene, `36–44` on Geant, and `96–104` on Germany50—as wavefront collision points shift.

### H4 — Failures Reduce Coverage (**Supported, With Distinct Mechanisms**)

Node crashes and message loss reduce coverage for two fundamentally different reasons (2,000 repetitions per level on Geant):

- **Node crashes (`C4_Crash`, $p$ from 0 to 0.5, Fig. F4a):** At $p = 0.3$, `coverageAll` drops to **0.657 ± 0.007** (std 0.163), largely because crashed nodes stay in the denominator and cannot be informed. Meanwhile, `coverageAlive` is **0.913 ± 0.007** and `coverageReachable` is **1.00** in all 12,000 crash runs. Uninformed surviving nodes are topologically disconnected from the initiator rather than missed by the protocol: because a crashed node neither forwards nor expands $Z$, every surviving neighbor recorded in $Z$ actually receives a message. At $p = 0.5$, `coverageAll` falls to **0.406** and `coverageAlive` to **0.748**. Because a crashed node is never informed, a run informs every node only if no node crashed: **10.5%** of runs at $p = 0.1$, **1.0%** at $p = 0.2$ and none from $p = 0.4$.

- **Message loss (`C4_Loss`, $q$ from 0 to 0.3, Fig. F4b):** All three coverage metrics match because no nodes crash. At $q = 0.2$, mean coverage falls to **0.881 ± 0.005** (std **0.123**), and only **14.6%** of runs reach full coverage compared to **69.4%** at $q = 0.05$; at $q = 0.3$, coverage is **0.757** and **3.4%** of runs are complete. Because senders add neighbors to $Z$ _before_ a packet can be dropped, a lost packet leaves a neighbor marked as covered in $Z$ with no retry and no backup forwarder—removing plain flooding's built-in loss resilience, especially when a drop occurs near the initiator and strands an entire branch.

### H5 — Transmission Count vs. Message Size Trade-Off (**Supported**)

Comparing the **complete graph** and **tree** at $n = 100$ (**Fig. F5**) illustrates the trade-off between message count and payload size ($\mathrm{controlBytes} = 4 \sum z$):

- **Same $M$, different $Z$:** Both send $M = n - 1 = 99$ messages, but the complete graph averages **100** IDs per message (**39,600** control bytes) versus **10.7** IDs per message on the tree (**4,232** control bytes).

- **Savings vs. overhead:** Relative to plain flooding's worst-case bound of $2m - (n - 1)$, $Z$ cuts transmissions by **99%** on the complete graph and **16%** on the random graph, at the cost of larger control payloads.

- **Where control bytes peak:** Complete graphs have the largest per-message $Z$ (full neighborhood), lines accumulate entries along paths (averaging **51** entries at $n = 100$), and balanced trees stay compact due to logarithmic depth. Total control bytes depend on $M \times (\text{average } Z\text{ size})$, peaking on the **random graph** at **83,140 bytes** due to both high message volume and large $Z$ sets.

- **Real networks:** Control overhead is **488 bytes** on Abilene (29 per message), **1,960 bytes** on Geant (46 per message), and **6,060 bytes** on Germany50 (58 per message), rising with edge count $m$ and per-message $Z$ size across the three networks. Because this simulation does not model link bandwidth or per-byte vs. per-packet cost, whether $Z$ is favorable depends on those relative costs.

### H6 — Timing Faults Cost Time, Response and Byzantine Faults Rarely Cost Coverage (**Supported on Geant**)

**The same information also has a robustness cost (Step 7b).** Every forwarding decision rests on $Z$, so a fault that delays, forgets or falsifies it changes the transmission count as well as the coverage. Step 7b adds three failure models, each with 2,500 repetitions per level on Geant, 1 ms links and initiator 0. In `C4_Late` every attempted copy is delayed by an extra `50 ms` with probability $l$; in `C4_Wrong` a forwarding node forgets one neighbour with probability $w$; in `C4_Byzantine` each non-initiator claims that every node is already covered with probability $b$. None of these campaigns crashes nodes or drops packets.

- **Timing (`C4_Late`, Fig. F6):** Coverage stays at **1.00 in all 10,000 runs**, because late copies still arrive, but completion time rises from `3.0` ms at $l = 0$ to **29.9 ± 0.9**, **46.0 ± 0.7** and **56.3 ± 0.7** ms at $l = 0.1, 0.2, 0.3$. Because `lateDelay = 50 ms`, each delayed copy adds a full 50 ms to that neighbour's arrival, so the slowest runs reach **57**, **103** and **153** ms at the three levels: roughly one, two and three times `lateDelay` above the baseline. Message count falls modestly from `43` to `38.9` (duplicates fall with it, from `22` to `17.9`), because late copies change which copy informs a node first, and a later copy can carry a larger $Z$ that suppresses some forwards.

- **Response (`C4_Wrong`, Fig. F7):** Forgetting one neighbour is largely repaired by the remaining paths. Coverage is **0.9994** at $w = 0.1$ and **0.9965** at $w = 0.2$, and drops only to **0.9923 ± 0.0008** at $w = 0.3$, where **15.1%** of the 2,500 runs are incomplete: 337 miss one node, 35 miss two and 5 miss three. Completion time stays near the baseline (`3.00 → 3.41` ms, maximum `5` ms), while $M$ falls from `43` to **37.01** and the `wrong` counter reaches **4.97** per run. A forgotten neighbour removes a send, so the fault reduces work instead of creating extra traffic; coverage suffers only when several forgotten edges line up and cut a node's last path.

- **Byzantine (`C4_Byzantine`, Fig. F8):** A Byzantine node tells its neighbours that the whole network is covered, pruning their forwarding. Coverage is **0.9967 ± 0.0006** at $b = 0.05$, **0.9917 ± 0.0010** at $b = 0.1$ and **0.9773 ± 0.0019** at $b = 0.2$; **6.3%**, **14.0%** and **29.5%** of the runs are incomplete. Completion time stays at `3.0–3.3` ms because the damage is coverage, not latency. $M$ falls from `43` to **37.57**, yet `controlBytes` stays essentially flat (`1,960 → 1,945` bytes): the Byzantine node also inflates $Z$ to all 22 IDs, so the surviving messages carry larger payloads.

- **Net trade-off:** A smaller $M$ is not by itself a gain. In `C4_Wrong` and `C4_Byzantine` the message count falls _because_ nodes forward less, and the saving comes with incomplete runs. On Geant's redundant topology this costs little coverage (at most 0.023 on average), but it shows that the saving from $Z$ depends on $Z$ being correct. As with message loss in H4, where $Z$ is updated before a copy can be dropped, a wrong entry cannot be repaired by the protocol.

### Notes

- **Sanity checks:** All **72,106 runs** pass $\sum \text{sent} = \sum \text{received} + \text{lost}$. In the 31,606 reliable runs ($p = q = l = w = b = 0$), $\text{informed} = n$, $\text{duplicates} = M - (n - 1)$, and $n - 1 \le M \le 2m - (n - 1)$; all $(n, m)$ values match `manifest.csv`. All 21,607 constant-delay reliable runs satisfy $T = \mathrm{ecc} \cdot d$, while the 9,999 `C2_RandomDelay` runs stay within $[\mathrm{ecc} \cdot 1\text{ ms},\ \mathrm{ecc} \cdot 200\text{ ms}]$. In the Step 7b campaigns no node crashes, so `coverageAll`, `coverageAlive` and `coverageReachable` coincide.

- **Sampling & repetitions:** Campaigns `C1`–`C3` and the constant delays of `C2` are deterministic ($k = 1$, one random graph at seed `1` per size); `C2_RandomDelay` uses $k = 3{,}333$ per network; `C4_Crash` and `C4_Loss` use $k = 2{,}000$ paired seeds per level and the three Step 7b campaigns $k = 2{,}500$, all on Geant. A probability of 0 draws no random number, so the 11,500 level-zero fault runs are identical copies of one reliable run.

- **Broadcast time in incomplete runs:** $T$ is defined only when every node is informed, so the `C4_Wrong` and `C4_Byzantine` time means are taken over the complete runs only (2,123 runs at $w = 0.3$; 2,343, 2,151 and 1,762 runs at $b = 0.05, 0.1, 0.2$). Coverage means use all 2,500 runs.

- **Byte accounting & intervals:** Control data assumes **4 bytes** per node identifier (including lost transmissions). Confidence intervals are **95% Student-$t$** intervals around the mean.
