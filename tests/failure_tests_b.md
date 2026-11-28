# Failure tests, part B: timing, response and Byzantine

Line6, all links 1 ms, node 0 is the initiator. Expected values were written before running (checked with a small Python model of the algorithm). Counts are totals across all nodes. `T` is the last first-reception time among informed nodes.

| Test | Setting | Expected | Observed | Result |
| --- | --- | --- | --- | --- |
| F8_Late | every copy 10 ms late | 5 sent, 5 received, late=5, 6/6 informed, `T=55 ms` | sent=5, received=5, late=5, informed=6, `T=55 ms` | PASS |
| F8_Wrong_Middle | node 2 forgets one neighbour | 2 sent, 2 received, wrong=1, 3/6 informed, `T=2 ms` | sent=2, received=2, wrong=1, informed=3, `T=2 ms` | PASS |
| F8_Byz_Middle | node 2 is Byzantine | 3 sent, 3 received, byzantine=1, 4/6 informed, `T=3 ms` | sent=3, received=3, byzantine=1, informed=4, `T=3 ms` | PASS |

## Baseline check

With `lateProb`, `wrongProb` and `byzProb` all 0, no extra random number is drawn, so every old campaign must give exactly the same numbers as before. Rerun `C4_Crash` with `p=0` and compare it with the saved CSV.

## Failure definitions (for the methodology)

- **Timing failure.** A copy is delivered after an extra delay. It is not lost. Late copies can overtake each other, so FIFO order is not guaranteed in these runs.
- **Response failure.** A node computes a wrong result: it forgets one neighbour that should have received the message and does not add it to Z.
- **Byzantine failure.** A node behaves arbitrarily. Here it claims that every node is already covered, by adding all node IDs to Z before forwarding.
- In all three cases the initiator is never faulty.
